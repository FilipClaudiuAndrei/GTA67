package strategy

// Pricing: Codex 2 owns this file (see AGENTS.md).

import (
	"context"
	"log/slog"
	"math"

	"github.com/hackathon/playbot/internal/client"
	"github.com/hackathon/playbot/internal/game"
	"github.com/hackathon/playbot/internal/learn"
	"github.com/hackathon/playbot/internal/params"
)

// storeTick is one store's view for one PLAYING tick, shared by pricing and supply.
type storeTick struct {
	snap      game.Snapshot
	st        client.StoreState
	e         econ
	T, t      int64
	inv       int
	del1      int // units arriving next tick
	del2      int // units arriving in two ticks
	avail     int // units we can sell this tick
	maxDemand float64
	shared    bool // a rival sells in one of our zones
}

// priceStore sets this tick's shelf price and returns the forecast demand at that price.
func (s *SpiceStrategy) priceStore(ctx context.Context, k storeTick, sups []client.Supplier) float64 {
	p := s.competitivePrice(k)
	if s.cfg.P.PriceAtCost {
		p = k.e.cEff * 1.02 // sparring warrior
	}
	forecast := 0.0
	if k.e.R > 0 {
		forecast = k.maxDemand * math.Max(0, 1-p/k.e.R)
	}
	var price int64
	switch {
	case k.avail == 0:
		price = 1_000_000 // nothing to sell: zero willing demand, no stockout penalty
	case k.t >= k.T-s.cfg.P.EndgameTicks:
		pEnd := math.Max((k.e.R+k.e.cMin)/2, k.e.R*(1-float64(k.avail)/math.Max(1, k.maxDemand)))
		price = int64(math.Ceil(pEnd))
	case float64(k.avail) < forecast:
		price = int64(math.Ceil(k.e.R * (1 - float64(k.avail)/math.Max(1, k.maxDemand)))) // rationing
	default:
		if s.posMode == 1 {
			cut := s.cfg.P.PosChaseCut
			if cut <= 0 {
				cut = 0.04
			}
			p = math.Max(k.e.cEff*1.05, p*(1-cut)) // chase volume and rating, never near cost
		}
		price = int64(math.Round(p))
	}
	if price < 1 {
		price = 1
	}
	s.setPrice(ctx, k.st.StoreId, price, sups[0])
	return forecast
}

func (s *SpiceStrategy) competitivePrice(k storeTick) float64 {
	p := k.e.pStar
	if s.cfg.Style == "C" && k.shared {
		p = k.e.pStar * (1 - s.cfg.P.Undercut)
	}
	options := s.cfg.P
	remaining := 1.0
	if k.T > 1 {
		remaining = math.Max(0, math.Min(1, float64(k.T-k.t)/float64(k.T-1)))
	}
	var waiting map[string]bool
	if options.PrcRivalSheet {
		waiting = map[string]bool{}
		for team, r := range s.rivals.Teams {
			if r.PriceAggressive && r.StockoutLikely {
				waiting[team] = true
			}
		}
	}
	weight := 1.0
	if options.PrcScaleUndercut || options.PrcSolo || len(waiting) > 0 {
		share, known := sharedDemandShare(k.snap, k.st.StoreId, waiting)
		if known && share == 0 {
			weight = 0
		}
		if options.PrcScaleUndercut && s.cfg.Style == "C" {
			if known {
				weight = share
			}
			weight *= remaining
		}
	}
	if weight == 0 {
		p = k.e.pStar
		s.mult[k.st.StoreId] = 1
		s.prevRating[k.st.StoreId] = k.st.Rating
	} else {
		priceSignal := k.inv > 0
		if options.PrcDamped && remaining <= options.PrcLateFraction && k.st.Rating < s.prevRating[k.st.StoreId] {
			priceSignal = false
		}
		p = s.readZonePrice(k.snap, k.st, p, k.e.cEff, k.e.R, priceSignal, k.shared)
		if weight < 1 {
			p = k.e.pStar + (p-k.e.pStar)*weight
		}
	}
	return p
}

func (s *SpiceStrategy) setPrice(ctx context.Context, storeId, price int64, sp client.Supplier) {
	s.mu.Lock()
	same := s.lastPrice[storeId] == price
	s.mu.Unlock()
	if same {
		return
	}
	req := client.PricingRequest{ProductCategory: sp.ProductCategory, QualityTier: sp.QualityTier, Price: price}
	if err := s.client.SetPricing(ctx, storeId, req); err != nil {
		slog.Warn("pricing: set failed", "store", storeId, "err", err)
		return
	}
	s.mu.Lock()
	s.lastPrice[storeId] = price
	s.mu.Unlock()
	slog.Info("pricing: set", "store", storeId, "price", price)
}

// priceMult is the zone price reader. Rival prices are hidden, but the server raises
// our rating when we're under the zone's average price and lowers it when we're over.
// So while we're in stock in a shared zone, a falling rating means a rival undercuts
// us: step our price down; a rising one lets us step back up (never above 1).
func priceMult(m, prevRating, rating float64, inStock, shared bool, p params.Params) float64 {
	if !shared {
		return 1
	}
	if !inStock {
		return m // a stockout explains a drop
	}
	if p.PrcDamped {
		if math.Abs(rating-prevRating) <= prevRating*p.PrcNoiseRatio || (rating < prevRating && rating >= 5*p.PrcHighRatingRatio) {
			return m
		}
		p.PriceStep *= p.PrcStepScale
	}
	if rating == prevRating { // clamped at max (or no price signal): drift back towards 1
		return math.Min(1, m*(1+p.PriceStep/2))
	}
	if rating < prevRating {
		m *= 1 - p.PriceStep
	} else {
		m *= 1 + p.PriceStep
	}
	return math.Max(p.MinPriceMult, math.Min(1, m))
}

// readZonePrice adjusts baseP using real rival shelf prices when publicStoreVisibility
// is ON, falling back identically to the rating-inferred priceMult reader when absent.
func (s *SpiceStrategy) readZonePrice(snap game.Snapshot, st client.StoreState, baseP, cEff, maxValid float64, inStock, shared bool) float64 {
	if shared {
		if rivalAvg, ok := rivalZoneAvgPrice(s.getWorld(), snap, st.StoreId, s.category, s.tier, maxValid, s.rivals.Teams); ok {
			s.prevRating[st.StoreId] = st.Rating
			target := rivalAvg * (1 - s.cfg.P.Undercut)
			if target < baseP {
				return math.Max(target, cEff*(1+s.cfg.P.MinMargin))
			}
			return baseP
		}
	}
	if prev, ok := s.prevRating[st.StoreId]; ok {
		m, seen := s.mult[st.StoreId]
		if !seen {
			m = 1
		}
		s.mult[st.StoreId] = priceMult(m, prev, st.Rating, inStock, shared, s.cfg.P)
	}
	s.prevRating[st.StoreId] = st.Rating
	if m, ok := s.mult[st.StoreId]; ok {
		return math.Max(baseP*m, cEff*(1+s.cfg.P.MinMargin))
	}
	return baseP
}

// sharedDemandShare weights each zone by the customers this store attracts.
func sharedDemandShare(snap game.Snapshot, id int64, waiting map[string]bool) (float64, bool) {
	var total, competitive float64
	for _, zone := range snap.Zones {
		var own, sum float64
		rival := false
		for _, store := range zone.Stores {
			if store.OwnerTeam == "" {
				continue
			}
			sum += store.Rating
			if store.StoreId == id {
				own = store.Rating
			}
			if store.OwnerTeam != snap.TeamName && !waiting[store.OwnerTeam] {
				rival = true
			}
		}
		if sum <= 0 || own <= 0 {
			continue
		}
		customers := float64(zone.Population) * own / sum
		total += customers
		if rival {
			competitive += customers
		}
	}
	if total == 0 {
		return 0, false
	}
	return competitive / total, true
}

// hasRivalPricing reports whether GET /game/state returned non-null pricing for any rival store.
func hasRivalPricing(w *client.WorldState, myTeam string) bool {
	if w == nil {
		return false
	}
	for _, st := range w.Stores {
		if st.Owner != "" && st.Owner != myTeam && st.Pricing != nil {
			return true
		}
	}
	return false
}

// rivalZoneAvgPrice returns the mean valid rival shelf price across zones shared with storeID.
// Returns (0, false) when rival prices are hidden (null) or no valid rival price (< maxValid) exists.
func rivalZoneAvgPrice(w *client.WorldState, snap game.Snapshot, storeID int64, category, tier string, maxValid float64, sheets ...map[string]learn.RivalSignals) (float64, bool) {
	if w == nil {
		return 0, false
	}
	rivalIDs := map[int64]bool{}
	for _, z := range snap.Zones {
		inZone := false
		for _, zs := range z.Stores {
			if zs.StoreId == storeID {
				inZone = true
				break
			}
		}
		if !inZone {
			continue
		}
		for _, zs := range z.Stores {
			if zs.OwnerTeam != "" && zs.OwnerTeam != snap.TeamName && zs.StoreId != storeID {
				if len(sheets) > 0 {
					r := sheets[0][zs.OwnerTeam]
					if r.PriceAggressive && r.StockoutLikely {
						continue
					}
				}
				rivalIDs[zs.StoreId] = true
			}
		}
	}
	if len(rivalIDs) == 0 {
		return 0, false
	}
	sum, count := 0.0, 0
	for _, st := range w.Stores {
		if !rivalIDs[st.Id] || st.Pricing == nil {
			continue
		}
		for _, pr := range st.Pricing {
			if pr.ProductCategory == category && pr.QualityTier == tier && pr.Price > 0 && (maxValid <= 0 || float64(pr.Price) < maxValid) {
				sum += float64(pr.Price)
				count++
			}
		}
	}
	if count == 0 {
		return 0, false
	}
	return sum / float64(count), true
}
