package strategy

import (
	"testing"

	"github.com/hackathon/playbot/internal/client"
)

func TestTickAllowance(t *testing.T) {
	if got := tickAllowance(900, 3); got != 300 {
		t.Errorf("even split: %v", got)
	}
	if got := tickAllowance(900, 1); got != 900 {
		t.Errorf("last store gets the rest: %v", got)
	}
	if got := tickAllowance(-5, 2); got != 0 {
		t.Errorf("spent: %v", got)
	}
}

func TestOverflowVictim(t *testing.T) {
	cs := []client.ContractState{
		{ContractId: 1, StoreId: 7, Status: "ACTIVE", EndTick: 120},
		{ContractId: 2, StoreId: 7, Status: "ACTIVE", EndTick: 140},
		{ContractId: 3, StoreId: 8, Status: "ACTIVE", EndTick: 200},
		{ContractId: 4, StoreId: 7, Status: "QUEUED", EndTick: 300},
		{ContractId: 5, StoreId: 7, Status: "ACTIVE", EndTick: 102},
	}
	if _, ok := overflowVictim(cs, 7, 80, 100, 0.9, 100, nil); ok {
		t.Error("shelf 80% full: no cancel at 0.9")
	}
	if id, ok := overflowVictim(cs, 7, 95, 100, 0.9, 100, nil); !ok || id != 2 {
		t.Errorf("want longest ACTIVE of store 7 (2), got %d %v", id, ok)
	}
	if id, ok := overflowVictim(cs, 7, 95, 100, 0.9, 100, map[int64]bool{2: true}); !ok || id != 1 {
		t.Errorf("2 already cancelled: want 1, got %d %v", id, ok)
	}
	if _, ok := overflowVictim(cs, 7, 95, 100, 0, 100, nil); ok {
		t.Error("flag off")
	}
	only := []client.ContractState{{ContractId: 5, StoreId: 7, Status: "ACTIVE", EndTick: 102}}
	if _, ok := overflowVictim(only, 7, 100, 100, 0.9, 100, nil); ok {
		t.Error("a contract ending in 2 ticks is left alone")
	}
}
