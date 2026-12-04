package strategy

import (
	"testing"

	"github.com/hackathon/playbot/internal/client"
)

// Regression: the contracts stream lags a tick, so the bot re-ordered the same
// stock every tick (278 contracts in a 40-tick game).
func TestUnseenKeepsSubmissionsMissingFromSnapshot(t *testing.T) {
	pend := []sub{{store: 1, qty: 50, dur: 4, tick: 10}}
	if got := unseen(pend, nil, 11); len(got) != 1 {
		t.Errorf("not yet in snapshot: got %d pending, want 1", len(got))
	}
}

func TestUnseenDropsSubmissionsInSnapshot(t *testing.T) {
	pend := []sub{{store: 1, qty: 50, dur: 4, tick: 10}}
	cs := []client.ContractState{{StoreId: 1, QuantityPerTick: 50, DurationTicks: 4, EndTick: 14, Status: "ACTIVE"}}
	if got := unseen(pend, cs, 11); len(got) != 0 {
		t.Errorf("in snapshot: got %d pending, want 0", len(got))
	}
}

func TestUnseenExpiresOldSubmissions(t *testing.T) {
	pend := []sub{{store: 1, qty: 50, dur: 4, tick: 10}}
	if got := unseen(pend, nil, 13); len(got) != 0 {
		t.Errorf("3 ticks old: got %d pending, want 0", len(got))
	}
}

func TestUnseenMatchesEachContractOnce(t *testing.T) {
	pend := []sub{{store: 1, qty: 50, dur: 4, tick: 10}, {store: 1, qty: 50, dur: 4, tick: 10}}
	cs := []client.ContractState{{StoreId: 1, QuantityPerTick: 50, DurationTicks: 4, EndTick: 14}}
	if got := unseen(pend, cs, 11); len(got) != 1 {
		t.Errorf("two identical submissions, one visible: got %d pending, want 1", len(got))
	}
}
