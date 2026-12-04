package strategy

import (
	"encoding/json"
	"math"
	"testing"

	"github.com/hackathon/playbot/internal/client"
	"github.com/hackathon/playbot/internal/game"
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

func TestRivalPriceVisibilityOffMatchesExistingBehavior(t *testing.T) {
	// Server returns "pricing": null for rival stores when publicStoreVisibility is OFF.
	raw := `{
		"phase": "PLAYING",
		"stores": [
			{"id": 1, "name": "MyStore", "rating": 3.0, "owner": "Team Alpha", "pricing": [{"productCategory": "SPICE", "qualityTier": "STANDARD", "price": 45}]},
			{"id": 2, "name": "Rival1", "rating": 3.0, "owner": "Team Beta", "pricing": null}
		]
	}`
	var w client.WorldState
	if err := json.Unmarshal([]byte(raw), &w); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	if hasRivalPricing(&w, "Team Alpha") {
		t.Fatal("hasRivalPricing = true when rival pricing is null, want false")
	}
	snap := game.Snapshot{
		TeamName: "Team Alpha",
		Zones: []client.ZoneStat{
			{
				ZoneId: 1, ZoneName: "Z1", Population: 500,
				Stores: []client.StoreStat{
					{StoreId: 1, StoreName: "MyStore", Rating: 3.0, OwnerTeam: "Team Alpha"},
					{StoreId: 2, StoreName: "Rival1", Rating: 3.0, OwnerTeam: "Team Beta"},
				},
			},
		},
	}
	if avg, ok := rivalZoneAvgPrice(&w, snap, 1, "SPICE", "STANDARD", 66.0); ok || avg != 0 {
		t.Fatalf("rivalZoneAvgPrice when visibility OFF: got (%v, %v), want (0, false)", avg, ok)
	}

	// Verify SpiceStrategy falls back identically to priceMult when rival prices are absent.
	s := newTestSpice("C", 100_000, &w, nil)
	s.category, s.tier = "SPICE", "STANDARD"
	s.prevRating[1] = 3.0
	baseP, cEff, R := 46.0, 26.0, 66.0
	got := s.readZonePrice(snap, client.StoreState{StoreId: 1, Rating: 2.8}, baseP, cEff, R, true, true)
	wantMult := priceMult(1, 3.0, 2.8, true, true, s.cfg.P)
	want := math.Max(baseP*wantMult, cEff*(1+s.cfg.P.MinMargin))
	if math.Abs(got-want) > 1e-9 {
		t.Errorf("visibility OFF price = %.4f, want exact legacy priceMult %.4f", got, want)
	}
}

func TestRivalPriceVisibilityOnUsesRealRivalZoneAverage(t *testing.T) {
	// Server returns non-null pricing arrays for rivals when publicStoreVisibility is ON.
	// Store 3 is out-of-stock sentinel (1_000_000 >= R), Store 4 is in another zone.
	raw := `{
		"phase": "PLAYING",
		"stores": [
			{"id": 1, "name": "MyStore", "rating": 3.0, "owner": "Team Alpha", "pricing": [{"productCategory": "SPICE", "qualityTier": "STANDARD", "price": 46}]},
			{"id": 2, "name": "RivalA", "rating": 3.0, "owner": "Team Beta", "pricing": [{"productCategory": "SPICE", "qualityTier": "STANDARD", "price": 38}]},
			{"id": 3, "name": "RivalOOS", "rating": 3.0, "owner": "Team Gamma", "pricing": [{"productCategory": "SPICE", "qualityTier": "STANDARD", "price": 1000000}]},
			{"id": 4, "name": "OtherZone", "rating": 3.0, "owner": "Team Delta", "pricing": [{"productCategory": "SPICE", "qualityTier": "STANDARD", "price": 20}]},
			{"id": 5, "name": "RivalB", "rating": 3.0, "owner": "Team Epsilon", "pricing": [{"productCategory": "SPICE", "qualityTier": "STANDARD", "price": 42}]}
		]
	}`
	var w client.WorldState
	if err := json.Unmarshal([]byte(raw), &w); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	if !hasRivalPricing(&w, "Team Alpha") {
		t.Fatal("hasRivalPricing = false when rival pricing is populated, want true")
	}
	snap := game.Snapshot{
		TeamName: "Team Alpha",
		Zones: []client.ZoneStat{
			{
				ZoneId: 1, ZoneName: "Z1", Population: 500,
				Stores: []client.StoreStat{
					{StoreId: 1, StoreName: "MyStore", Rating: 3.0, OwnerTeam: "Team Alpha"},
					{StoreId: 2, StoreName: "RivalA", Rating: 3.0, OwnerTeam: "Team Beta"},
					{StoreId: 3, StoreName: "RivalOOS", Rating: 3.0, OwnerTeam: "Team Gamma"},
					{StoreId: 5, StoreName: "RivalB", Rating: 3.0, OwnerTeam: "Team Epsilon"},
				},
			},
			{
				ZoneId: 2, ZoneName: "Z2", Population: 500,
				Stores: []client.StoreStat{
					{StoreId: 4, StoreName: "OtherZone", Rating: 3.0, OwnerTeam: "Team Delta"},
				},
			},
		},
	}

	avg, ok := rivalZoneAvgPrice(&w, snap, 1, "SPICE", "STANDARD", 66.0)
	if !ok {
		t.Fatal("rivalZoneAvgPrice = (_, false), want true")
	}
	if math.Abs(avg-40.0) > 1e-9 {
		t.Fatalf("rivalZoneAvgPrice = %.4f, want 40.0 (mean of 38 and 42, ignoring OOS 1e6 and OtherZone 20)", avg)
	}

	s := newTestSpice("C", 100_000, &w, nil)
	s.category, s.tier = "SPICE", "STANDARD"
	baseP, cEff, R := 46.0, 26.0, 66.0
	got := s.readZonePrice(snap, client.StoreState{StoreId: 1, Rating: 3.0}, baseP, cEff, R, true, true)
	want := 40.0 * (1 - s.cfg.P.Undercut)
	if math.Abs(got-want) > 1e-9 {
		t.Errorf("visibility ON price = %.4f, want %.4f (rivalAvg*(1-Undercut))", got, want)
	}

	// Never drop below MinMargin even if rivals wage a below-cost price war.
	w.Stores[1].Pricing[0].Price = 10
	w.Stores[4].Pricing[0].Price = 10
	gotFloor := s.readZonePrice(snap, client.StoreState{StoreId: 1, Rating: 3.0}, baseP, cEff, R, true, true)
	wantFloor := cEff * (1 + s.cfg.P.MinMargin)
	if math.Abs(gotFloor-wantFloor) > 1e-9 {
		t.Errorf("price-war floor = %.4f, want %.4f", gotFloor, wantFloor)
	}

	// Never price above baseP if rivals price higher than our profit price.
	w.Stores[1].Pricing[0].Price = 60
	w.Stores[4].Pricing[0].Price = 60
	gotCap := s.readZonePrice(snap, client.StoreState{StoreId: 1, Rating: 3.0}, baseP, cEff, R, true, true)
	if math.Abs(gotCap-baseP) > 1e-9 {
		t.Errorf("high-rival cap = %.4f, want baseP %.4f", gotCap, baseP)
	}
}
