// Package game holds the bot's current understanding of the game world.
// It is shared between two goroutines (SSE reader and strategy), so all
// access is protected by a sync.RWMutex.
//
// sync.RWMutex allows multiple concurrent readers (RLock) or one exclusive
// writer (Lock). The SSE goroutine writes; the strategy goroutine reads.
package game

import (
	"sync"
	"time"

	"github.com/hackathon/playbot/internal/client"
)

// State holds everything the bot knows about the current game.
type State struct {
	// mu protects all fields below. Unexported fields are package-private in Go.
	mu sync.RWMutex

	Phase          string
	Tick           int64
	Balance        int64                  // from leaderboard in TickEvent, matched by team name
	MyStores       []client.StoreState    // from MarketEvent — only this team's stores
	Contracts      []client.ContractState // from ContractsEvent — only this team's contracts
	Leaderboard    []client.LeaderboardEntry
	ActiveAuctions map[int64]*client.AuctionEvent // keyed by roundId; nil entry = round closed
	Suppliers      []client.Supplier              // set once at startup, never changes
	TeamName       string                         // set once at startup from the api key lookup
	WonStores      int                            // rounds that closed with us as the leader (auction wins)

	// Added for spicebot.
	Zones        []client.ZoneStat   // latest zone-stats (PLAYING only)
	StoreZones   map[string][]string // store name -> zone names, learned from auction events
	RoundWinners map[string]string   // store name -> leader when its round closed ("" = no bids)
	RoundPrices  map[string]int64    // store name -> winning bid when its round closed
	OpenSeen     map[string]bool     // store names whose round has been seen

	// Optional hooks for the opponent profiler; called on the SSE goroutine.
	OnBid    func(team string, round, amount, prevHigh, msLeft int64)
	OnClosed func(round int64, winner string)
	OnSeen   func(msLeft int64)
}

// New creates a State pre-populated with the static supplier list and team name.
func New(teamName string, balance int64, suppliers []client.Supplier) *State {
	return &State{
		TeamName:       teamName,
		Balance:        balance,
		Suppliers:      suppliers,
		ActiveAuctions: make(map[int64]*client.AuctionEvent),
		StoreZones:     make(map[string][]string),
		RoundWinners:   make(map[string]string),
		RoundPrices:    make(map[string]int64),
		OpenSeen:       make(map[string]bool),
	}
}

// Apply updates the state based on a received SSE event.
// This is called by the SSE goroutine under a write lock.
func (s *State) Apply(ev client.Event) {
	// Lock() acquires an exclusive write lock. Unlock() releases it.
	// 'defer' ensures Unlock() runs even if the function panics.
	s.mu.Lock()
	defer s.mu.Unlock()

	switch {
	case ev.Tick != nil:
		s.Phase = ev.Tick.Phase
		s.Tick = ev.Tick.Tick
		s.Leaderboard = ev.Tick.Leaderboard
		// Update our balance from the leaderboard entry matching our team name
		for _, e := range ev.Tick.Leaderboard {
			if e.TeamName == s.TeamName {
				s.Balance = e.Balance
				break
			}
		}
	case ev.Market != nil:
		s.MyStores = ev.Market.Stores
	case ev.Contracts != nil:
		s.Contracts = ev.Contracts.Contracts
	case ev.Auction != nil:
		a := ev.Auction
		if len(a.ZoneNames) > 0 {
			s.StoreZones[a.StoreName] = a.ZoneNames
		}
		s.OpenSeen[a.StoreName] = true
		if s.OnSeen != nil && a.Status != "CLOSED" {
			s.OnSeen(a.EndsAtEpochMs - time.Now().UnixMilli())
		}
		if old := s.ActiveAuctions[a.RoundId]; s.OnBid != nil && a.CurrentLeader != "" &&
			(old == nil || a.CurrentHighBid > old.CurrentHighBid) {
			prev := int64(0)
			if old != nil {
				prev = old.CurrentHighBid
			}
			s.OnBid(a.CurrentLeader, a.RoundId, a.CurrentHighBid, prev, a.EndsAtEpochMs-time.Now().UnixMilli())
		}
		if a.Status == "CLOSED" && s.OnClosed != nil {
			s.OnClosed(a.RoundId, a.CurrentLeader)
		}
		if a.Status == "CLOSED" {
			s.RoundWinners[a.StoreName] = a.CurrentLeader
			s.RoundPrices[a.StoreName] = a.CurrentHighBid
			// FIX: count a store as won only when its round closes with us as
			// the leader. The original counted every round where we were ever
			// the leader, even if we were outbid later.
			if a.CurrentLeader == s.TeamName {
				s.WonStores++
			}
			delete(s.ActiveAuctions, a.RoundId)
		} else {
			s.ActiveAuctions[a.RoundId] = a
		}
		s.Phase = "AUCTION"
	case ev.ZoneStats != nil:
		s.Zones = ev.ZoneStats.Zones
		// Zone stats are public info; the bot doesn't currently use them.
		// They're received and ignored — a smarter bot could use zone
		// population data to decide which stores are most valuable.
	}
}

// Snapshot returns a consistent copy of the state for the strategy to read.
// Copying avoids holding the read lock during slow strategy logic.
func (s *State) Snapshot() Snapshot {
	// RLock() acquires a shared read lock — multiple goroutines can hold it simultaneously.
	s.mu.RLock()
	defer s.mu.RUnlock()

	auctions := make(map[int64]*client.AuctionEvent, len(s.ActiveAuctions))
	for k, v := range s.ActiveAuctions {
		auctions[k] = v
	}

	return Snapshot{
		Phase:          s.Phase,
		Tick:           s.Tick,
		Balance:        s.Balance,
		TeamName:       s.TeamName,
		WonStores:      s.WonStores,
		MyStores:       append([]client.StoreState{}, s.MyStores...),
		Contracts:      append([]client.ContractState{}, s.Contracts...),
		Leaderboard:    append([]client.LeaderboardEntry{}, s.Leaderboard...),
		ActiveAuctions: auctions,
		Suppliers:      s.Suppliers, // never mutated after startup
		Zones:          append([]client.ZoneStat{}, s.Zones...),
		StoreZones:     copyMapS(s.StoreZones),
		RoundWinners:   copyMap(s.RoundWinners),
		RoundPrices:    copyMapI(s.RoundPrices),
		RoundsSeen:     len(s.OpenSeen),
	}
}

func copyMap(m map[string]string) map[string]string {
	out := make(map[string]string, len(m))
	for k, v := range m {
		out[k] = v
	}
	return out
}

func copyMapS(m map[string][]string) map[string][]string {
	out := make(map[string][]string, len(m))
	for k, v := range m {
		out[k] = v
	}
	return out
}

// Snapshot is an immutable point-in-time copy of the game state.
// The strategy works from a Snapshot so it never needs to hold a lock.
type Snapshot struct {
	Phase          string
	Tick           int64
	Balance        int64
	TeamName       string
	WonStores      int
	MyStores       []client.StoreState
	Contracts      []client.ContractState
	Leaderboard    []client.LeaderboardEntry
	ActiveAuctions map[int64]*client.AuctionEvent
	Suppliers      []client.Supplier
	Zones          []client.ZoneStat
	StoreZones     map[string][]string
	RoundWinners   map[string]string
	RoundPrices    map[string]int64
	RoundsSeen     int
}

func copyMapI(m map[string]int64) map[string]int64 {
	out := make(map[string]int64, len(m))
	for k, v := range m {
		out[k] = v
	}
	return out
}
