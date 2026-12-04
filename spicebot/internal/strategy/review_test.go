package strategy

import (
	"testing"

	"github.com/hackathon/playbot/internal/params"
)

// Review finding 2: a just-submitted contract starts QUEUED and first delivers at t+2.
func TestPendingCountsOnlyInTwoTicks(t *testing.T) {
	d1, d2 := pendingDeliveries([]sub{{store: 1, qty: 50, dur: 4, tick: 10}, {store: 2, qty: 9, dur: 4, tick: 10}}, 1)
	if d1 != 0 || d2 != 50 {
		t.Errorf("got del1=%d del2=%d, want 0 and 50", d1, d2)
	}
}

// Review finding 3: readings across skipped ticks mixed several ticks of sales.
func TestSoldOnlyForConsecutiveTicks(t *testing.T) {
	if sold, ok := soldLastTick(100, 20, 70, 9, 10); !ok || sold != 50 {
		t.Errorf("consecutive: got %d %v, want 50 true", sold, ok)
	}
	if _, ok := soldLastTick(100, 20, 70, 7, 10); ok {
		t.Error("gap of 3 ticks should be skipped")
	}
}

// Review finding 4: adopt the demand estimate only near the prior, gradually, and only when enabled.
func TestAdoptDemand(t *testing.T) {
	p := params.Default()
	if got := adoptDemand(3, 3, 3.5, true, p); got != 3+p.LearnRate*0.5 {
		t.Errorf("blend: got %v", got)
	}
	if got := adoptDemand(3, 3, 10, true, p); got != 3 {
		t.Errorf("far from prior: got %v, want 3", got)
	}
	p.LearnDemand = false
	if got := adoptDemand(3, 3, 3.5, true, p); got != 3 {
		t.Errorf("disabled: got %v, want 3", got)
	}
}

// Review finding 5: deliberate queueing must be short and one per supplier.
func TestQueueChunk(t *testing.T) {
	if d, ok := queueChunk(false, false, 10); !ok || d != 10 {
		t.Errorf("free supplier: got %d %v", d, ok)
	}
	if d, ok := queueChunk(true, false, 10); !ok || d != 3 {
		t.Errorf("full supplier: got %d %v, want 3 true", d, ok)
	}
	if _, ok := queueChunk(true, true, 10); ok {
		t.Error("already queued there: should not queue again")
	}
}

// Review finding 10: at max rating the multiplier must drift back up.
func TestPriceMultRecoversWhenRatingFlat(t *testing.T) {
	p := params.Default()
	if got := priceMult(0.8, 5, 5, true, true, p); got <= 0.8 {
		t.Errorf("flat rating in stock: got %v, want > 0.8", got)
	}
}
