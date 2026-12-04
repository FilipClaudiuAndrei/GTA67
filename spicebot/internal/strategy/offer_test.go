package strategy

import (
	"testing"

	"github.com/hackathon/playbot/internal/params"
)

func TestOfferPriceFreeSupplierPaysList(t *testing.T) {
	p := params.Default()
	p.QueueOverbid = 0.05
	if got := offerPrice(20, false, false, p); got != 20 {
		t.Errorf("free supplier: got %d, want 20", got)
	}
}

func TestOfferPriceFullSupplierOverbids(t *testing.T) {
	p := params.Default()
	p.QueueOverbid = 0.05
	if got := offerPrice(20, true, false, p); got != 21 {
		t.Errorf("full supplier: got %d, want 21", got)
	}
	if got := offerPrice(18, false, true, p); got != 19 { // ceil(18.9)
		t.Errorf("queued before: got %d, want 19", got)
	}
}

func TestOfferPriceZeroOverbidPaysList(t *testing.T) {
	if got := offerPrice(20, true, true, params.Default()); got != 20 {
		t.Errorf("QueueOverbid 0: got %d, want 20", got)
	}
}

func TestOfferPriceNeverBelowList(t *testing.T) {
	p := params.Default()
	p.QueueOverbid = -0.5
	if got := offerPrice(20, true, false, p); got != 20 {
		t.Errorf("negative overbid: got %d, want 20", got)
	}
}
