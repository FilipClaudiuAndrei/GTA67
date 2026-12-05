package strategy

import (
	"math"
	"testing"

	"github.com/hackathon/playbot/internal/params"
)

func TestShotPlan(t *testing.T) {
	// final shot inside max(finalMs, 2*rtt)
	if f, s := shotPlan(200, 500, 30, 250); !f || s {
		t.Errorf("200ms left: want final, got final=%v skip=%v", f, s)
	}
	if f, _ := shotPlan(350, 500, 150, 250); f {
		t.Error("slow link: 2*rtt=300 < 350 should not be final")
	}
	// a bid at 600ms left would cool down until 100ms left, past the 250ms final shot: skip
	if f, s := shotPlan(600, 500, 0, 250); f || !s {
		t.Errorf("600ms left: want skip, got final=%v skip=%v", f, s)
	}
	// plenty of time: normal bid
	if f, s := shotPlan(2000, 500, 0, 250); f || s {
		t.Errorf("2000ms left: want normal bid, got final=%v skip=%v", f, s)
	}
}

func TestShrinkRel(t *testing.T) {
	if got := shrinkRel(3, 0.5); got != 2 {
		t.Errorf("got %v, want 2", got)
	}
	if got := shrinkRel(3, 1); got != 3 {
		t.Errorf("off: got %v", got)
	}
}

func TestDNQRamp(t *testing.T) {
	if got := dnqRamp(0, 10, 40, 1.0/3, 1); got != 1 {
		t.Errorf("before 1/3: got %v", got)
	}
	if got := dnqRamp(0, 40, 40, 1.0/3, 1); math.Abs(got-2) > 1e-9 {
		t.Errorf("all rounds gone: got %v, want 2", got)
	}
	if got := dnqRamp(1, 40, 40, 1.0/3, 1); got != 1 {
		t.Errorf("already own a store: got %v", got)
	}
	if got := dnqRamp(0, 40, 40, 0, 1); got != 1 {
		t.Errorf("off: got %v", got)
	}
}

func TestMarketRate(t *testing.T) {
	prices := map[string]int64{"a": 100, "b": 300, "c": 50, "mine": 999, "none": 0}
	winners := map[string]string{"a": "X", "b": "Y", "c": "Z", "mine": "Me", "none": ""}
	rel := map[string]float64{"a": 1, "b": 2, "c": 0.5, "mine": 1}
	rate, n := marketRate(prices, winners, rel, "Me")
	if n != 3 || rate != 100 {
		t.Errorf("got rate=%v n=%d, want 100 over 3", rate, n)
	}
}

func TestRivalBudgetCap(t *testing.T) {
	cash := map[string]int64{"Me": 90000, "X": 50000, "Y": 80000, "Full": 99000}
	wins := map[string]int{"Full": 2}
	if c, ok := rivalBudgetCap(cash, wins, 2, "Me"); !ok || c != 80000 {
		t.Errorf("got %d %v, want 80000", c, ok)
	}
	if _, ok := rivalBudgetCap(nil, wins, 2, "Me"); ok {
		t.Error("no data: ok must be false")
	}
	if c, ok := rivalBudgetCap(map[string]int64{"Me": 1, "Full": 5}, wins, 2, "Me"); !ok || c != 0 {
		t.Errorf("no rival can win: got %d %v, want 0 true", c, ok)
	}
}

func TestAuctionV2DefaultsOff(t *testing.T) {
	p := params.Default()
	if p.AucTiming || p.AucMarket || p.AucRivalBudget || p.AucDNQFrac != 0 || p.AucShrink != 1 || p.AucPollMs != 0 {
		t.Error("auction v2 must be off by default so best.json keeps its behaviour")
	}
}

func TestShotPlanSlowLinkFinal(t *testing.T) {
	if f, _ := shotPlan(280, 500, 150, 250); !f {
		t.Error("2*rtt=300 >= 280: final shot")
	}
}
