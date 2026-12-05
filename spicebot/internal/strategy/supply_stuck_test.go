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
