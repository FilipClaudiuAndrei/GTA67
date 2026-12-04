// Package learn holds what spicebot learns live: opponent profiles, demand constants, memory.
package learn

import "sync"

type roundBids struct {
	round     int64
	firstFrac float64 // time left (as a fraction of the round) at the team's first bid
	bids      int
	lateBids  int     // bids in the last quarter of the round
	jumpSum   float64 // sum of raises as a fraction of the previous high
}

// Profiler labels each team from its auction bids in its last `window` rounds,
// so a team that changes style mid-auction is relabelled.
type Profiler struct {
	mu      sync.Mutex
	window  int
	roundMs int64
	closed  []int64
	byTeam  map[string][]*roundBids
	won     map[string]int
}

func NewProfiler(window int) *Profiler {
	return &Profiler{window: window, byTeam: map[string][]*roundBids{}, won: map[string]int{}}
}

// Bid records one accepted bid (a leader change seen on the event stream).
func (p *Profiler) Bid(team string, round, amount, prevHigh, msLeft int64) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if msLeft > p.roundMs {
		p.roundMs = msLeft // the longest time-left seen is the round length
	}
	frac := 0.0
	if p.roundMs > 0 {
		frac = float64(msLeft) / float64(p.roundMs)
	}
	rs := p.byTeam[team]
	if len(rs) == 0 || rs[len(rs)-1].round != round {
		rs = append(rs, &roundBids{round: round, firstFrac: frac})
		p.byTeam[team] = rs
	}
	r := rs[len(rs)-1]
	r.bids++
	if frac < 0.25 {
		r.lateBids++
	}
	r.jumpSum += float64(amount-prevHigh) / float64(max(prevHigh, 1))
}

// Closed records a finished round and its winner ("" = no bids).
func (p *Profiler) Closed(round int64, winner string) {
	p.mu.Lock()
	defer p.mu.Unlock()
	for _, r := range p.closed {
		if r == round {
			return
		}
	}
	p.closed = append(p.closed, round)
	if winner != "" {
		p.won[winner]++
	}
}

// Label is "full", "shark", "sniper", "passive", "normal" or "unknown".
func (p *Profiler) Label(team string, maxStores int) string {
	p.mu.Lock()
	defer p.mu.Unlock()
	if maxStores > 0 && p.won[team] >= maxStores {
		return "full"
	}
	rs := p.recent(team)
	recentClosed := p.closed[max(0, len(p.closed)-p.window):]
	active := 0
	for _, r := range rs {
		for _, c := range recentClosed {
			if r.round == c {
				active++
				break
			}
		}
	}
	// A team that has won stores and stopped bidding is done, not passive.
	if p.won[team] == 0 && len(recentClosed) >= p.window && float64(active) < 0.3*float64(len(recentClosed)) {
		return "passive"
	}
	if len(rs) == 0 {
		return "unknown"
	}
	early, bids, late := 0, 0, 0
	for _, r := range rs {
		if r.firstFrac > 0.5 {
			early++
		}
		bids += r.bids
		late += r.lateBids
	}
	earlyFrac := float64(early) / float64(len(rs))
	lateFrac := 0.0
	if bids > 0 {
		lateFrac = float64(late) / float64(bids)
	}
	return classifyStats(earlyFrac, lateFrac)
}

// classifyStats maps aggregate early/late bid fractions to a style label.
// Shared by Profiler.Label and MergeProfiles so live and merged labels stay consistent.
func classifyStats(earlyFrac, lateFrac float64) string {
	switch {
	case earlyFrac >= 0.5:
		return "shark"
	case lateFrac >= 0.7:
		return "sniper"
	default:
		return "normal"
	}
}

// Stats summarises the team's recent rounds (for memory between games).
func (p *Profiler) Stats(team string) (meanJump, earlyFrac, lateFrac float64, won int) {
	p.mu.Lock()
	defer p.mu.Unlock()
	rs := p.recent(team)
	bids, late, early := 0, 0, 0
	for _, r := range rs {
		meanJump += r.jumpSum
		bids += r.bids
		late += r.lateBids
		if r.firstFrac > 0.5 {
			early++
		}
	}
	if bids > 0 {
		meanJump /= float64(bids)
		lateFrac = float64(late) / float64(bids)
	}
	if len(rs) > 0 {
		earlyFrac = float64(early) / float64(len(rs))
	}
	return meanJump, earlyFrac, lateFrac, p.won[team]
}

func (p *Profiler) recent(team string) []*roundBids {
	rs := p.byTeam[team]
	return rs[max(0, len(rs)-p.window):]
}

// Seen records the time left on any auction event (round-open events have no
// leader), so the round length is known before anyone bids.
func (p *Profiler) Seen(msLeft int64) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if msLeft > p.roundMs {
		p.roundMs = msLeft
	}
}
