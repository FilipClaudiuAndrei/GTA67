package strategy

import (
	"github.com/hackathon/playbot/internal/client"
	"github.com/hackathon/playbot/internal/game"
	"github.com/hackathon/playbot/internal/learn"
	"github.com/hackathon/playbot/internal/params"
	"math"
	"testing"
)

func TestAdaptivePriceReaction(t *testing.T) {
	p := params.Default()
	p.PrcDamped = true
	for _, rating := range []float64{2.999, 4.6} {
		prev := 3.0
		if rating > 4 {
			prev = 4.8
		}
		if got := priceMult(0.9, prev, rating, true, true, p); got != 0.9 {
			t.Fatalf("rating %v: got %v", rating, got)
		}
	}
	if got := priceMult(1, 3, 2.9, true, true, p); !(got > 1-p.PriceStep && got < 1) {
		t.Fatalf("expected smaller cut, got %v", got)
	}
}

func TestSharedDemandWeight(t *testing.T) {
	me := client.StoreStat{StoreId: 1, Rating: 3, OwnerTeam: "us"}
	other := client.StoreStat{StoreId: 2, Rating: 3, OwnerTeam: "them"}
	snap := game.Snapshot{TeamName: "us", Zones: []client.ZoneStat{
		{Population: 150, Stores: []client.StoreStat{me}},
		{Population: 100, Stores: []client.StoreStat{me, other}},
	}}
	share, known := sharedDemandShare(snap, 1, nil)
	if !known || math.Abs(share-.25) > 1e-9 {
		t.Fatal(share, known)
	}
	if share, _ := sharedDemandShare(snap, 1, map[string]bool{"them": true}); share != 0 {
		t.Fatal(share)
	}
	if _, known := sharedDemandShare(snap, 3, nil); known {
		t.Fatal("missing zone reported as solo")
	}
}

func TestCompetitivePriceFadesAndWaitsForRival(t *testing.T) {
	s := newTestSpice("C", 100000, nil, nil)
	s.cfg.P.Undercut = .2
	s.cfg.P.PrcScaleUndercut = true
	me := client.StoreStat{StoreId: 1, OwnerTeam: "us", Rating: 3}
	rival := client.StoreStat{StoreId: 2, OwnerTeam: "them", Rating: 3}
	k := storeTick{snap: game.Snapshot{TeamName: "us", Zones: []client.ZoneStat{
		{Population: 50, Stores: []client.StoreStat{me}},
		{Population: 100, Stores: []client.StoreStat{me, rival}},
	}}, st: client.StoreState{StoreId: 1, Rating: 3}, e: econ{pStar: 100}, shared: true, inv: 10, T: 101, t: 1}
	for _, tc := range []struct {
		tick int64
		want float64
	}{{1, 90}, {51, 95}, {101, 100}} {
		k.t = tc.tick
		if got := s.competitivePrice(k); math.Abs(got-tc.want) > 1e-9 {
			t.Fatalf("tick %d: got %v want %v", tc.tick, got, tc.want)
		}
	}
	k.t = 1
	s.cfg.P.PrcRivalSheet = true
	s.rivals.Teams = map[string]learn.RivalSignals{"them": {PriceAggressive: true, StockoutLikely: true}}
	if got := s.competitivePrice(k); got != 100 {
		t.Fatalf("stockout: got %v", got)
	}
}
