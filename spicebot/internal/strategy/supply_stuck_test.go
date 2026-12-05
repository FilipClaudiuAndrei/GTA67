package strategy

import (
	"testing"

	"github.com/hackathon/playbot/internal/client"
)

func TestCheapestEffectiveSkipsContested(t *testing.T) {
	sups := []client.Supplier{
		{Id: 1, PricePerUnit: 16, CapacityPerTick: 100},
		{Id: 2, PricePerUnit: 17, CapacityPerTick: 100},
		{Id: 3, PricePerUnit: 29, CapacityPerTick: 100},
	}
	// 16 contested -> 16*1.1 = 18 > 17: take the free 17.
	if sp := cheapestEffective(sups, nil, 1, map[int64]bool{1: true}, 0.1); sp == nil || sp.Id != 2 {
		t.Fatalf("want supplier 2, got %+v", sp)
	}
	// both cheap ones contested: 18 and 19 still beat 29.
	if sp := cheapestEffective(sups, nil, 1, map[int64]bool{1: true, 2: true}, 0.1); sp == nil || sp.Id != 1 {
		t.Fatalf("want supplier 1, got %+v", sp)
	}
	// nothing contested: plain cheapest.
	if sp := cheapestEffective(sups, nil, 1, nil, 0.1); sp == nil || sp.Id != 1 {
		t.Fatalf("want supplier 1, got %+v", sp)
	}
	// full supplier skipped.
	full := []client.Supplier{{Id: 1, PricePerUnit: 16, CapacityPerTick: 10, UsedCapacity: 10}, {Id: 3, PricePerUnit: 29, CapacityPerTick: 10}}
	if sp := cheapestEffective(full, nil, 1, nil, 0.1); sp == nil || sp.Id != 3 {
		t.Fatalf("want supplier 3, got %+v", sp)
	}
}

func TestRecentlyStuck(t *testing.T) {
	at := map[int64]int64{1: 10, 2: 3}
	got := recentlyStuck(at, 12, 5)
	if !got[1] || got[2] {
		t.Fatalf("got %v", got)
	}
	if len(recentlyStuck(at, 12, 0)) != 0 {
		t.Fatal("mem 0 must be off")
	}
}

func TestWithQueued(t *testing.T) {
	sups := []client.Supplier{{Id: 1, CapacityPerTick: 100, UsedCapacity: 60, QueuedQuantity: 30}, {Id: 2, CapacityPerTick: 100, UsedCapacity: 90, QueuedQuantity: 50}}
	out := withQueued(sups)
	if out[0].UsedCapacity != 90 || out[1].UsedCapacity != 100 || sups[0].UsedCapacity != 60 {
		t.Fatalf("got %+v (input %+v)", out, sups)
	}
}

func TestAdaptPremium(t *testing.T) {
	// starts at base, rises while stuck, capped at max
	p := adaptPremium(0, 3, 10, 0.1, 0.5)
	if p <= 0.1 || p > 0.13 {
		t.Fatalf("rise: got %v", p)
	}
	for i := 0; i < 50; i++ {
		p = adaptPremium(p, 3, 10, 0.1, 0.5)
	}
	if p != 0.5 {
		t.Fatalf("cap: got %v", p)
	}
	// falls when nothing gets stuck, floored at base/4
	for i := 0; i < 100; i++ {
		p = adaptPremium(p, 0, 10, 0.1, 0.5)
	}
	if p != 0.025 {
		t.Fatalf("floor: got %v", p)
	}
	// in the band: unchanged
	if got := adaptPremium(0.2, 1, 10, 0.1, 0.5); got != 0.2 {
		t.Fatalf("band: got %v", got)
	}
	// no submissions: no signal, drifts down
	if got := adaptPremium(0.2, 0, 0, 0.1, 0.5); got >= 0.2 {
		t.Fatalf("idle: got %v", got)
	}
}

func TestShareOfFree(t *testing.T) {
	if shareOfFree(100, 0) != 100 || shareOfFree(100, 0.5) != 50 || shareOfFree(1, 0.5) != 1 {
		t.Fatal("shareOfFree")
	}
}

func TestReserveDur(t *testing.T) {
	if reserveDur(5, 50, 0) != 5 || reserveDur(5, 50, 0.4) != 20 || reserveDur(5, 6, 0.4) != 5 {
		t.Fatal("reserveDur")
	}
}

func TestAdaptBufMult(t *testing.T) {
	if m := adaptBufMult(0, 0, 100, 10); m != 1.15 {
		t.Fatalf("stockout: %v", m)
	}
	if m := adaptBufMult(1, 90, 100, 10); m != 0.85 {
		t.Fatalf("full: %v", m)
	}
	if m := adaptBufMult(1, 50, 100, 10); m != 1 {
		t.Fatalf("band: %v", m)
	}
	if m := adaptBufMult(1, 0, 100, 2); m != 1 {
		t.Fatalf("start of game: %v", m)
	}
	m := 1.0
	for i := 0; i < 50; i++ {
		m = adaptBufMult(m, 0, 100, 10)
	}
	if m != 2.5 {
		t.Fatalf("cap: %v", m)
	}
}

func TestAdaptCashShare(t *testing.T) {
	c := adaptCashShare(0, 0.6, true)
	if c < 0.659 || c > 0.661 {
		t.Fatalf("rise: %v", c)
	}
	for i := 0; i < 50; i++ {
		c = adaptCashShare(c, 0.6, true)
	}
	if c < 0.8999 || c > 0.9001 {
		t.Fatalf("cap: %v", c)
	}
	for i := 0; i < 100; i++ {
		c = adaptCashShare(c, 0.6, false)
	}
	if c != 0.6 {
		t.Fatalf("back to base: %v", c)
	}
}

func TestStandingMode(t *testing.T) {
	lb := []client.LeaderboardEntry{{TeamName: "a", Score: 1000}, {TeamName: "b", Score: 900}, {TeamName: "c", Score: 800}, {TeamName: "d", Score: 680}, {TeamName: "me", Score: 500}}
	if m := standingMode(lb, "me", 300, 500); m != 1 {
		t.Fatalf("chase: %d", m)
	}
	if m := standingMode(lb, "me", 100, 500); m != 0 {
		t.Fatalf("too early: %d", m)
	}
	if m := standingMode(lb, "c", 300, 500); m != -1 {
		t.Fatalf("safe: %d", m)
	}
	if m := standingMode(lb, "d", 300, 500); m != 0 {
		t.Fatalf("close behind: %d", m)
	}
	if m := standingMode(lb, "x", 300, 500); m != 0 {
		t.Fatalf("unknown: %d", m)
	}
}

func TestReactiveFactor(t *testing.T) {
	cases := []struct{ heat, rel, want float64 }{
		{0.5, 1.5, 0.7}, {0.5, 0.8, 1.2}, {0.5, 1.1, 1}, {0.05, 1.5, 1.3}, {0.05, 0.8, 1}, {0.2, 1.5, 1}, {0, 1.5, 1},
	}
	for _, c := range cases {
		if got := reactiveFactor(c.heat, c.rel); got != c.want {
			t.Fatalf("heat %v rel %v: got %v want %v", c.heat, c.rel, got, c.want)
		}
	}
}
