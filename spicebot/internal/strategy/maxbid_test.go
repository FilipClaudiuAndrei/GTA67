package strategy

import (
	"context"
	"math"
	"path/filepath"
	"sync"
	"testing"

	"github.com/hackathon/playbot/internal/client"
	"github.com/hackathon/playbot/internal/game"
	"github.com/hackathon/playbot/internal/params"
)

func newTestSpice(style string, balance int64, world *client.WorldState, sups []client.Supplier) *SpiceStrategy {
	cfg := SpiceConfig{
		Style:            style,
		ElasticityK:      3,
		DemandPerCust:    1.5,
		PlayingTicks:     60,
		ExpectedTicks:    60,
		DurationFraction: 0.1,
		CancelPenalty:    0.2,
		P:                params.Default(),
	}
	st := game.New("Team Alpha", balance, sups)
	s := NewSpice(cfg, nil, st, balance)
	s.mu.Lock()
	s.world = world
	s.mu.Unlock()
	return s
}

// Fix 1: DNQ trap — when we have 0 wins and remaining rounds are running out,
// working-capital reserve must not push our bid budget to 0 on a high-price, low-cash map.
func TestMaxBidDNQTrapSurvivalBudget(t *testing.T) {
	sups := []client.Supplier{
		{Id: 1, Name: "Costly Spice", PricePerUnit: 500, CapacityPerTick: 1000},
	}
	world := &client.WorldState{
		Phase: "AUCTION",
		AuctionSettings: client.AuctionSettings{
			StartingBalance:  20_000,
			MaxStoresPerTeam: 2,
			MinBid:           100,
			MaxBid:           100_000,
		},
		TeamDisplayNames: map[string]string{
			"Team Alpha": "Team Alpha",
			"Team Beta":  "Team Beta",
			"Team Gamma": "Team Gamma",
		},
		Stores: []client.WorldStore{
			{Id: 1, Name: "S1"},
			{Id: 2, Name: "S2"},
			{Id: 3, Name: "S3"},
			{Id: 4, Name: "S4"},
			{Id: 5, Name: "S5"},
			{Id: 6, Name: "S6"},
		},
		Zones: []client.WorldZone{
			{Id: 1, Name: "Z1", Population: 600},
		},
	}

	// Panic case: 4 of 6 stores closed (2 remaining <= (3-1)+1 = 3), Team Alpha has 0 wins,
	// balance=20_000 is far below working-capital reserve (~340k). Must still bid > 0.
	s := newTestSpice("C", 20_000, world, sups)
	snap := game.Snapshot{
		TeamName:  "Team Alpha",
		Balance:   20_000,
		Suppliers: sups,
		StoreZones: map[string][]string{
			"S1": {"Z1"}, "S2": {"Z1"}, "S3": {"Z1"}, "S4": {"Z1"}, "S5": {"Z1"},
		},
		RoundWinners: map[string]string{
			"S1": "Team Beta",
			"S2": "Team Beta",
			"S3": "Team Gamma",
			"S4": "",
		},
	}
	ev := &client.AuctionEvent{
		RoundId:       5,
		StoreName:     "S5",
		ShelfCapacity: 500,
		Status:        "OPEN",
		ZoneNames:     []string{"Z1"},
	}

	got := s.maxBid(snap, ev)
	if got <= 0 {
		t.Fatalf("DNQ panic with reserve >= balance: got bid %d, want > 0", got)
	}
	if got < world.AuctionSettings.MinBid || got > 20_000 {
		t.Errorf("DNQ survival bid %d outside [%d, %d]", got, world.AuctionSettings.MinBid, 20_000)
	}

	// Non-panic case: plenty of rounds left (0 closed, 6 remaining > 4), reserve >= balance -> still 0.
	snapEarly := snap
	snapEarly.RoundWinners = map[string]string{}
	if early := s.maxBid(snapEarly, ev); early != 0 {
		t.Errorf("non-panic with reserve >= balance: got %d, want 0", early)
	}
}

// Fix 2: Shelf capacity must cap per-tick units and store value so a tiny-shelf
// store in a big zone is valued strictly below a big-shelf store in the same zone.
func TestMaxBidShelfCapacityCap(t *testing.T) {
	sups := []client.Supplier{
		{Id: 1, Name: "Base Spice", PricePerUnit: 22, CapacityPerTick: 2000},
	}
	world := &client.WorldState{
		Phase: "AUCTION",
		AuctionSettings: client.AuctionSettings{
			StartingBalance:  100_000,
			MaxStoresPerTeam: 2,
			MinBid:           1,
			MaxBid:           100_000,
		},
		TeamDisplayNames: map[string]string{
			"Team Alpha": "Team Alpha",
			"Team Beta":  "Team Beta",
			"Team Gamma": "Team Gamma",
			"Team Delta": "Team Delta",
		},
		Stores: []client.WorldStore{
			{Id: 1, Name: "Tiny"},
			{Id: 2, Name: "Big"},
			{Id: 3, Name: "Other1"},
			{Id: 4, Name: "Other2"},
			{Id: 5, Name: "Other3"},
			{Id: 6, Name: "Other4"},
			{Id: 7, Name: "Other5"},
			{Id: 8, Name: "Other6"},
		},
		Zones: []client.WorldZone{
			{Id: 1, Name: "BigZone", Population: 1000},
			{Id: 2, Name: "SmallZone", Population: 200},
		},
	}

	s := newTestSpice("C", 100_000, world, sups)
	snap := game.Snapshot{
		TeamName:  "Team Alpha",
		Balance:   100_000,
		Suppliers: sups,
		StoreZones: map[string][]string{
			"Tiny": {"BigZone"},
			"Big":  {"BigZone"},
		},
		RoundWinners: map[string]string{},
	}
	tinyEv := &client.AuctionEvent{
		RoundId:       1,
		StoreName:     "Tiny",
		ShelfCapacity: 20,
		Status:        "OPEN",
		ZoneNames:     []string{"BigZone"},
	}
	bigEv := &client.AuctionEvent{
		RoundId:       2,
		StoreName:     "Big",
		ShelfCapacity: 600,
		Status:        "OPEN",
		ZoneNames:     []string{"BigZone"},
	}

	tinyBid := s.maxBid(snap, tinyEv)
	bigBid := s.maxBid(snap, bigEv)

	if tinyBid >= bigBid {
		t.Fatalf("tiny-shelf store bid (%d) should be strictly less than big-shelf store bid (%d) in same zone", tinyBid, bigBid)
	}
	if tinyBid <= 0 || bigBid <= 0 {
		t.Fatalf("expected positive bids, got tiny=%d big=%d", tinyBid, bigBid)
	}

	// Verify tinyBid respects ValueCap using ShelfCapacity as the per-tick sales ceiling.
	D := int(float64(s.cfg.PlayingTicks) * s.cfg.DurationFraction)
	e := s.computeEcon(sups, D, s.cfg.PlayingTicks)
	maxTinyVal := int64(s.cfg.P.ValueCap * float64(tinyEv.ShelfCapacity) * (e.pStar - e.cEff) * float64(s.cfg.PlayingTicks-2))
	if tinyBid > maxTinyVal {
		t.Errorf("tinyBid=%d exceeds shelf-capped ValueCap*value=%d", tinyBid, maxTinyVal)
	}
}

// Fix 3: Zero population (and zero reservation price) must never produce NaN or Inf.
func TestZeroPopulationNoNaNOrInf(t *testing.T) {
	sups := []client.Supplier{
		{Id: 1, Name: "Base Spice", PricePerUnit: 22, CapacityPerTick: 1000},
	}
	world := &client.WorldState{
		Phase: "AUCTION",
		AuctionSettings: client.AuctionSettings{
			StartingBalance:  100_000,
			MaxStoresPerTeam: 2,
			MinBid:           1,
			MaxBid:           100_000,
		},
		TeamDisplayNames: map[string]string{
			"Team Alpha": "Team Alpha",
			"Team Beta":  "Team Beta",
		},
		Stores: []client.WorldStore{
			{Id: 1, Name: "Ghost1"},
			{Id: 2, Name: "Ghost2"},
			{Id: 3, Name: "Ghost3"},
		},
		Zones: []client.WorldZone{
			{Id: 1, Name: "Empty1", Population: 0},
			{Id: 2, Name: "Empty2", Population: 0},
		},
	}
	snap := game.Snapshot{
		TeamName:  "Team Alpha",
		Balance:   100_000,
		Suppliers: sups,
		StoreZones: map[string][]string{
			"Ghost1": {"Empty1"},
			"Ghost2": {"Empty2"},
		},
		RoundWinners: map[string]string{},
		Zones: []client.ZoneStat{
			{ZoneId: 1, ZoneName: "Empty1", Population: 0, Stores: []client.StoreStat{{StoreId: 1, StoreName: "Ghost1", Rating: 1.0, OwnerTeam: "Team Alpha"}}},
		},
	}
	ev := &client.AuctionEvent{
		RoundId:       1,
		StoreName:     "Ghost1",
		ShelfCapacity: 200,
		Status:        "OPEN",
		ZoneNames:     []string{"Empty1"},
	}

	for _, style := range []string{"A", "B", "C"} {
		s := newTestSpice(style, 100_000, world, sups)
		bf, _ := s.maxBidFloat(snap, ev)
		if math.IsNaN(bf) || math.IsInf(bf, 0) {
			t.Errorf("style %s: zero-pop maxBidFloat = %v, want finite", style, bf)
		}
		bid := s.maxBid(snap, ev)
		if bid < 0 {
			t.Errorf("style %s: zero-pop maxBid returned negative %d", style, bid)
		}
		cust, _ := s.customers(snap, client.StoreState{StoreId: 1, StoreName: "Ghost1"})
		if math.IsNaN(cust) || math.IsInf(cust, 0) {
			t.Errorf("style %s: zero-pop customers returned %v", style, cust)
		}
		// Zero-price supplier guard in computeEcon (avoids 0/0 in pStar/R).
		eZero := s.computeEcon([]client.Supplier{{Id: 1, PricePerUnit: 0}}, 6, 60)
		if math.IsNaN(eZero.unitsPC) || math.IsInf(eZero.unitsPC, 0) {
			t.Errorf("style %s: zero-price computeEcon.unitsPC = %v, want finite", style, eZero.unitsPC)
		}
	}
}

// Fix 4: Concurrent s.world updates under s.mu must not race with setOpeningPrices,
// maybeBid, saveMemory, or auctionLoop reads.
func TestWorldAccessNoDataRace(t *testing.T) {
	sups := []client.Supplier{
		{Id: 1, Name: "Base Spice", PricePerUnit: 22, CapacityPerTick: 1000},
	}
	mkWorld := func(tick int64) *client.WorldState {
		return &client.WorldState{
			Phase: "AUCTION",
			Tick:  tick,
			AuctionSettings: client.AuctionSettings{
				BidCooldownMs:    500,
				MaxStoresPerTeam: 2,
				MinBid:           1,
			},
			TeamDisplayNames: map[string]string{
				"Team Alpha": "Team Alpha",
				"Team Beta":  "Team Beta",
			},
			Stores: []client.WorldStore{
				{Id: 1, Name: "S1", Owner: "Team Beta"}, // owned by rival so setOpeningPrices makes no HTTP call
			},
			Zones: []client.WorldZone{
				{Id: 1, Name: "Z1", Population: 500},
			},
		}
	}

	s := newTestSpice("C", 100_000, mkWorld(0), sups)
	s.cfg.MemoryPath = filepath.Join(t.TempDir(), "mem.json")
	snap := game.Snapshot{
		TeamName:  "Team Alpha",
		Balance:   100_000,
		Suppliers: sups,
	}
	// Expired auction event: maybeBid reads s.world.AuctionSettings then returns early (left <= 0).
	expiredEv := &client.AuctionEvent{
		RoundId:       1,
		StoreName:     "S1",
		Status:        "OPEN",
		EndsAtEpochMs: 1,
	}

	var wg sync.WaitGroup
	wg.Add(4)
	go func() {
		defer wg.Done()
		for i := int64(1); i <= 200; i++ {
			w := mkWorld(i)
			s.mu.Lock()
			s.world = w
			s.balance = 100_000 - i
			s.mu.Unlock()
		}
	}()
	go func() {
		defer wg.Done()
		ctx := context.Background()
		for i := 0; i < 200; i++ {
			s.setOpeningPrices(ctx)
		}
	}()
	go func() {
		defer wg.Done()
		ctx := context.Background()
		for i := 0; i < 200; i++ {
			s.maybeBid(ctx, snap, expiredEv)
		}
	}()
	go func() {
		defer wg.Done()
		for i := 0; i < 50; i++ {
			s.saveMemory(snap)
		}
	}()
	wg.Wait()
}
