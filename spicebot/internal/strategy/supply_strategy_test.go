package strategy

import (
	"context"
	"testing"

	"github.com/hackathon/playbot/internal/client"
	"github.com/hackathon/playbot/internal/params"
)

func TestReleasedCapacity(t *testing.T) {
	sups := []client.Supplier{{Id: 1, UsedCapacity: 30}}
	contracts := []client.ContractState{
		{ContractId: 1, SupplierId: 1, Status: "ACTIVE", QuantityPerTick: 10},
		{ContractId: 2, SupplierId: 1, Status: "QUEUED", QuantityPerTick: 20},
		{ContractId: 3, SupplierId: 1, Status: "ACTIVE", QuantityPerTick: 20},
	}
	got := releasedCapacity(sups, contracts, map[int64]bool{1: true, 2: true})
	if got[0].UsedCapacity != 20 || sups[0].UsedCapacity != 30 {
		t.Fatalf("used capacity: adjusted = %d, original = %d", got[0].UsedCapacity, sups[0].UsedCapacity)
	}
}

func TestSupplierRush(t *testing.T) {
	sups := []client.Supplier{{Id: 1, CapacityPerTick: 100, UsedCapacity: 50}}
	rush, observed := supplierRush(sups, nil, .25)
	if !rush[1] || observed[1] != 50 {
		t.Fatalf("rush = %v, observed = %v", rush, observed)
	}
	rush, _ = supplierRush(sups, observed, .25)
	if rush[1] {
		t.Fatal("steady utilization should not trigger a new rush")
	}
}

func TestRushOffer(t *testing.T) {
	if got := rushOffer(20, 35, true, .5); got != 22 {
		t.Fatalf("offer = %d, want 22 with margin cap", got)
	}
	if got := rushOffer(20, 100, false, .5); got != 20 {
		t.Fatalf("offer = %d, want the list price in a quiet market", got)
	}
}

func TestContractSlots(t *testing.T) {
	for _, tt := range []struct {
		submitted, live int
		ticks           int64
		want            int
	}{
		{0, 0, 500, 5},
		{2499, 0, 500, 1},
		{2500, 0, 1, 0},
		{0, 127, 100, 1},
		{0, 128, 100, 0},
	} {
		if got := contractSlots(.5, tt.submitted, tt.live, tt.ticks); got != tt.want {
			t.Errorf("contractSlots(.5, %d, %d, %d) = %d, want %d", tt.submitted, tt.live, tt.ticks, got, tt.want)
		}
	}
}

func TestDeliveryHeadroom(t *testing.T) {
	k := storeTick{st: client.StoreState{StoreId: 1, ShelfCapacity: 100}, t: 10, T: 30, inv: 20}
	k.snap.Contracts = []client.ContractState{
		{ContractId: 1, StoreId: 1, Status: "ACTIVE", QuantityPerTick: 10, EndTick: 12},
		{ContractId: 2, StoreId: 1, Status: "QUEUED", QuantityPerTick: 10, EndTick: 12},
		{ContractId: 3, StoreId: 1, Status: "ACTIVE", QuantityPerTick: 100, EndTick: 20},
	}
	pending := []sub{{store: 1, qty: 5, dur: 3, tick: 10}}
	if got := deliveryHeadroom(k, pending, map[int64]bool{3: true}); got != 40 {
		t.Fatalf("headroom = %d, want 40", got)
	}
}

func TestStockReserve(t *testing.T) {
	sups := []client.Supplier{
		{Id: 1, PricePerUnit: 10, CapacityPerTick: 50, UsedCapacity: 50},
		{Id: 2, PricePerUnit: 25, CapacityPerTick: 50, UsedCapacity: 30},
	}
	if got := stockReserve(40, 4, sups, 1.25); got != 2500 {
		t.Fatalf("stock reserve = %v, want 2500", got)
	}
	if got := stockReserve(40, 4, sups[:1], 1.25); got != 0 {
		t.Fatalf("stock reserve with no available supplier = %v, want 0", got)
	}
}

func TestOrderStockSplitsAndProtectsShelf(t *testing.T) {
	var requests []client.ContractRequest
	submit := func(_ context.Context, req client.ContractRequest) error {
		requests = append(requests, req)
		return nil
	}

	p := params.Default()
	p.SupSplitOrders, p.SupProtectShelf = true, true
	p.SupContractBudget = .5
	s := SpiceStrategy{cfg: SpiceConfig{P: p}}
	sups := []client.Supplier{
		{Id: 1, PricePerUnit: 20, CapacityPerTick: 20, UsedCapacity: 17},
		{Id: 2, PricePerUnit: 25, CapacityPerTick: 100},
	}
	k := storeTick{st: client.StoreState{StoreId: 1, ShelfCapacity: 40}, e: econ{D: 8}, T: 50, t: 1}
	supply := supplyTick{cash: 100000, ordered: map[int64]int{}, slots: 2}
	s.orderStock(context.Background(), k, 30, sups, &supply, submit)

	if len(requests) != 2 {
		t.Fatalf("got %d requests, want a contract from each supplier", len(requests))
	}
	first, second := requests[0], requests[1]
	if first.SupplierId != 1 || first.QuantityPerTick != 3 || second.SupplierId != 2 {
		t.Fatalf("wrong split: first = %+v, second = %+v", first, second)
	}
	total := first.QuantityPerTick*(first.DurationTicks-1) + second.QuantityPerTick*(second.DurationTicks-1)
	if total > k.st.ShelfCapacity || supply.slots != 0 {
		t.Fatalf("planned deliveries = %d, shelf = %d, slots left = %d", total, k.st.ShelfCapacity, supply.slots)
	}
}

func TestOrderStockShortensContestedContracts(t *testing.T) {
	tests := []struct {
		name      string
		fraction  float64
		contested bool
		want      int
	}{
		{"default unchanged", 0, true, 20},
		{"quiet unchanged", 0.5, false, 20},
		{"contested halved", 0.5, true, 10},
		{"contested at 75 percent", 0.75, true, 15},
		{"minimum duration", 0.01, true, 3},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			p := params.Default()
			p.SupContestedDuration = tt.fraction
			s := SpiceStrategy{cfg: SpiceConfig{P: p}}
			sups := []client.Supplier{{Id: 1, PricePerUnit: 20, CapacityPerTick: 100}}
			k := storeTick{st: client.StoreState{StoreId: 1, ShelfCapacity: 50}, e: econ{D: 20}, T: 100, t: 1}
			supply := supplyTick{cash: 100000, rushing: map[int64]bool{1: tt.contested}, ordered: map[int64]int{}, slots: 1}
			var duration int
			s.orderStock(context.Background(), k, 30, sups, &supply, func(_ context.Context, req client.ContractRequest) error {
				duration = req.DurationTicks
				return nil
			})
			if duration != tt.want {
				t.Fatalf("contract duration = %d, want %d", duration, tt.want)
			}
		})
	}
}
