package strategy

import (
	"math"
	"path/filepath"
	"testing"

	"github.com/hackathon/playbot/internal/client"
	"github.com/hackathon/playbot/internal/game"
	"github.com/hackathon/playbot/internal/learn"
	"github.com/hackathon/playbot/internal/params"
)

func TestStoreRanks(t *testing.T) {
	w, _ := v2World() // Z1 (800) holds S1,S2; Z2 (400) holds S3,S4
	r := storeRanks(w)
	if r["S1"] != 0 || r["S2"] != 0 || r["S3"] != 0.5 || r["S4"] != 0.5 {
		t.Fatalf("ranks %v", r)
	}
	w.Zones[0].StoreIds, w.Zones[1].StoreIds = nil, nil
	if len(storeRanks(w)) != 0 {
		t.Fatal("no storeIds: want empty ranks")
	}
}

func TestRelRank(t *testing.T) {
	rels := map[string]float64{"A": 2, "B": 1, "C": 0.5}
	if got := relRank(rels, "X", 1.5); math.Abs(got-1.0/3) > 1e-9 {
		t.Errorf("got %v", got)
	}
	if relRank(nil, "X", 1) != 0 {
		t.Error("nothing seen: rank 0")
	}
}

func TestPhaseFactor(t *testing.T) {
	p := params.Default()
	if f := phaseFactor(0, 2, 0, 40, 0.1, p); f != 1 {
		t.Errorf("phase 1 top store: %v", f)
	}
	if f := phaseFactor(0, 2, 0, 40, 0.5, p); f != p.AucOffTop {
		t.Errorf("phase 1 other store: %v", f)
	}
	if f := phaseFactor(1, 1, 10, 40, 0, p); f != p.AucSecondMult {
		t.Errorf("phase 2 early: %v", f)
	}
	if f := phaseFactor(1, 1, 30, 40, 0, p); f != 1 {
		t.Errorf("phase 2 late: %v", f)
	}
}

func TestMaxBidTwoPhase(t *testing.T) {
	w, sups := v2World()
	for i := int64(5); i <= 12; i++ {
		w.Stores = append(w.Stores, client.WorldStore{Id: i, Name: "X"})
	}
	snap := game.Snapshot{TeamName: "Team Alpha", Balance: 100_000, Suppliers: sups,
		StoreZones: map[string][]string{}, RoundWinners: map[string]string{}, RoundPrices: map[string]int64{}}
	top := &client.AuctionEvent{RoundId: 1, StoreName: "S1", ZoneNames: []string{"Z1"}, ShelfCapacity: 500}
	low := &client.AuctionEvent{RoundId: 3, StoreName: "S3", ZoneNames: []string{"Z2"}, ShelfCapacity: 500}

	base := newTestSpice("C", 100_000, w, sups)
	two := newTestSpice("C", 100_000, w, sups)
	two.cfg.P.AucTwoPhase = true
	two.cfg.P.AucOffTop = 0.5
	two.cfg.P.AucTopFrac = 0.1 // S1,S2 rank 0; S3 rank 2/12
	if a, b := base.maxBid(snap, top), two.maxBid(snap, top); a != b {
		t.Errorf("top store must be unchanged: %d vs %d", a, b)
	}
	a, b := base.maxBid(snap, low), two.maxBid(snap, low)
	if a <= 0 || b >= a {
		t.Errorf("non-top store must be bid lower: base %d, two-phase %d", a, b)
	}
}

func TestWithMarketPrior(t *testing.T) {
	m := learn.MarketMemory{Games: 1, RateFrac: 0.1}
	rate, n := withMarketPrior(0, 0, m, 100_000, 3)
	if rate != 10_000 || n != 3 {
		t.Errorf("prior only: %v %d", rate, n)
	}
	rate, n = withMarketPrior(2_000, 1, m, 100_000, 3)
	if rate != (10_000*3+2_000)/4.0 || n != 4 {
		t.Errorf("blend: %v %d", rate, n)
	}
	if r, k := withMarketPrior(5, 2, learn.MarketMemory{}, 100_000, 3); r != 5 || k != 2 {
		t.Error("no memory: unchanged")
	}
}

func TestMarketMemoryRoundTrip(t *testing.T) {
	path := learn.MarketPath(filepath.Join(t.TempDir(), "memory.json"))
	m, err := learn.LoadMarket(path)
	if err != nil || m.Games != 0 {
		t.Fatalf("missing file: %v %v", m, err)
	}
	m = learn.MergeMarket(m, 0.2, 5)
	m = learn.MergeMarket(m, 0.1, 5)
	if err := learn.SaveMarket(path, m); err != nil {
		t.Fatal(err)
	}
	got, err := learn.LoadMarket(path)
	if err != nil || got.Games != 2 || got.Rounds != 10 || math.Abs(got.RateFrac-0.15) > 1e-9 {
		t.Fatalf("got %+v %v", got, err)
	}
}

func TestSawAuction(t *testing.T) {
	if !sawAuction(20, 40) || sawAuction(19, 40) || sawAuction(0, 0) {
		t.Error("half of the rounds needed")
	}
}
