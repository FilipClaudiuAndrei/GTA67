package strategy

import (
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
