package strategy

import (
	"testing"

	"github.com/hackathon/playbot/internal/client"
	"github.com/hackathon/playbot/internal/game"
)

func v2World() (*client.WorldState, []client.Supplier) {
	sups := []client.Supplier{{Id: 1, Name: "Sup", PricePerUnit: 18, CapacityPerTick: 5000}}
	w := &client.WorldState{
		Phase:           "AUCTION",
		AuctionSettings: client.AuctionSettings{MaxStoresPerTeam: 2, MinBid: 1, MaxBid: 1_000_000},
		TeamDisplayNames: map[string]string{
			"Team Alpha": "Team Alpha", "Team Beta": "Team Beta", "Team Gamma": "Team Gamma",
		},
		Stores: []client.WorldStore{{Id: 1, Name: "S1"}, {Id: 2, Name: "S2"}, {Id: 3, Name: "S3"}, {Id: 4, Name: "S4"}},
		Zones: []client.WorldZone{
			{Id: 1, Name: "Z1", Population: 800, StoreIds: []int64{1, 2}},
			{Id: 2, Name: "Z2", Population: 400, StoreIds: []int64{3, 4}},
		},
	}
	return w, sups
}

func TestMaxBidRivalBudgetCaps(t *testing.T) {
	w, sups := v2World()
	snap := game.Snapshot{TeamName: "Team Alpha", Balance: 100_000, Suppliers: sups,
		StoreZones: map[string][]string{}, RoundWinners: map[string]string{}, RoundPrices: map[string]int64{}}
	a := &client.AuctionEvent{RoundId: 1, StoreName: "S1", ZoneNames: []string{"Z1"}, ShelfCapacity: 500}

	s := newTestSpice("C", 100_000, w, sups)
	free := s.maxBid(snap, a)
	if free <= 50 {
		t.Fatalf("baseline bid too small to test the cap: %d", free)
	}
	s2 := newTestSpice("C", 100_000, w, sups)
	s2.cfg.P.AucRivalBudget = true
	s2.auc.cashBy = map[string]int64{"Team Alpha": 100_000, "Team Beta": 40, "Team Gamma": 20}
	if got := s2.maxBid(snap, a); got != 41 {
		t.Errorf("rivals have at most 40: want bid 41, got %d (uncapped %d)", got, free)
	}
}

func TestMaxBidMarketCap(t *testing.T) {
	w, sups := v2World()
	snap := game.Snapshot{TeamName: "Team Alpha", Balance: 100_000, Suppliers: sups,
		StoreZones:   map[string][]string{"S3": {"Z2"}, "S4": {"Z2"}, "S2": {"Z1"}},
		RoundWinners: map[string]string{"S3": "Team Beta", "S4": "Team Gamma", "S2": "Team Beta"},
		RoundPrices:  map[string]int64{"S3": 10, "S4": 10, "S2": 10}}
	a := &client.AuctionEvent{RoundId: 1, StoreName: "S1", ZoneNames: []string{"Z1"}, ShelfCapacity: 500}
	for i := int64(5); i <= 12; i++ { // plenty of rounds left: no DNQ panic
		w.Stores = append(w.Stores, client.WorldStore{Id: i, Name: "X"})
	}
	s := newTestSpice("C", 100_000, w, sups)
	s.cfg.P.AucMarket = true
	s.cfg.P.AucMarketMin = 3
	s.auc.relBy = map[string]float64{"S2": 1, "S3": 1, "S4": 1}
	got := s.maxBid(snap, a)
	rel := s.auc.rels()["S1"]
	want := int64(s.cfg.P.AucMarketMult * 10 * rel)
	if got > want+1 || got <= 0 {
		t.Errorf("market paid ~10 per rel: want <= %d, got %d", want+1, got)
	}
}
