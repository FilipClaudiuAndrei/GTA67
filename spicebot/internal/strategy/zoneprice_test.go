package strategy

import (
	"testing"

	"github.com/hackathon/playbot/internal/params"
)

func TestPriceMultDropsWhenRatingFallsInStock(t *testing.T) {
	p := params.Default()
	if got := priceMult(1, 3.0, 2.9, true, true, p); got != 1-p.PriceStep {
		t.Errorf("rating fell while in stock: got %v, want %v", got, 1-p.PriceStep)
	}
}

func TestPriceMultRecoversWhenRatingRises(t *testing.T) {
	p := params.Default()
	if got := priceMult(0.9, 3.0, 3.1, true, true, p); got != 0.9*(1+p.PriceStep) {
		t.Errorf("rating rose: got %v", got)
	}
	if got := priceMult(1, 3.0, 3.1, true, true, p); got != 1 {
		t.Errorf("never above 1: got %v", got)
	}
}

func TestPriceMultIgnoresStockoutsAndSoloZones(t *testing.T) {
	p := params.Default()
	if got := priceMult(1, 3.0, 2.5, false, true, p); got != 1 {
		t.Errorf("stockout explains the drop: got %v, want 1", got)
	}
	if got := priceMult(0.8, 3.0, 2.5, true, false, p); got != 1 {
		t.Errorf("alone in zone: got %v, want 1 (monopoly price)", got)
	}
}

func TestPriceMultFloor(t *testing.T) {
	p := params.Default()
	m := 1.0
	for i := 0; i < 200; i++ {
		m = priceMult(m, 3, 2, true, true, p)
	}
	if m < p.MinPriceMult {
		t.Errorf("multiplier %v went below floor %v", m, p.MinPriceMult)
	}
}
