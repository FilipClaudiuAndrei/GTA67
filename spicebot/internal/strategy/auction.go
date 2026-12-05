package strategy

// Auction: Claude owns this file (see AGENTS.md).

import (
	"context"
	"log/slog"
	"math"
	"time"

	"github.com/hackathon/playbot/internal/client"
	"github.com/hackathon/playbot/internal/game"
	"github.com/hackathon/playbot/internal/params"
)

func (s *SpiceStrategy) auctionLoop(ctx context.Context) {
	tk := time.NewTicker(100 * time.Millisecond)
	defer tk.Stop()
	var lastWorld time.Time
	for {
		select {
		case <-ctx.Done():
			return
		case <-tk.C:
		}
		snap := s.state.Snapshot()
		if snap.Phase == "PLAYING" || snap.Phase == "FINISHED" {
			return // the auction is over; OnTick takes it from here
		}
		if time.Since(lastWorld) > 2*time.Second {
			lastWorld = time.Now()
			s.refreshWorld(ctx)
			s.setOpeningPrices(ctx)
		}
		if len(snap.ActiveAuctions) == 0 || s.getWorld() == nil {
			continue
		}
		for _, a := range snap.ActiveAuctions {
			if a != nil && a.Status != "CLOSED" {
				s.maybeBid(ctx, snap, a)
			}
		}
	}
}

func (s *SpiceStrategy) maybeBid(ctx context.Context, snap game.Snapshot, a *client.AuctionEvent) {
	if a.CurrentLeader == snap.TeamName || s.myBid[a.RoundId] > a.CurrentHighBid {
		return // we lead (or our newer bid has not reached the snapshot yet)
	}
	w := s.getWorld()
	if w == nil {
		return
	}
	now := time.Now()
	left := a.EndsAtEpochMs - now.UnixMilli()
	if left > s.roundMs {
		s.roundMs = left // the longest time-left we have seen is the round length
	}
	set := w.AuctionSettings
	cooldown := set.BidCooldownMs
	if cooldown <= 0 {
		cooldown = 500
	}
	if left > snipeWindow(s.roundMs, cooldown, s.cfg.P) || left <= 0 || now.Before(s.nextBidAt) {
		return
	}
	maxBid := s.maxBid(snap, a)
	if maxBid <= a.CurrentHighBid {
		return
	}
	step := int64(float64(a.CurrentHighBid) * s.cfg.P.BidStep)
	if step < 1 {
		step = 1
	}
	amount := a.CurrentHighBid + step
	if left <= cooldown+s.cfg.P.LastShotMarginMs { // last realistic shot: a big jump, still capped by our ceiling
		jump := a.CurrentHighBid + int64(float64(a.CurrentHighBid)*s.cfg.P.LastShotJump) + step
		if jump > amount {
			amount = jump
		}
	}
	if amount < set.MinBid {
		amount = set.MinBid
	}
	if amount > maxBid {
		amount = maxBid
	}
	if amount <= a.CurrentHighBid {
		return
	}
	s.nextBidAt = now.Add(time.Duration(cooldown+50) * time.Millisecond)
	slog.Info("auction: bid", "store", a.StoreName, "amount", amount, "high", a.CurrentHighBid, "max", maxBid, "msLeft", left)
	if err := s.client.PlaceBid(ctx, a.RoundId, amount); err != nil {
		slog.Warn("auction: bid failed", "err", err)
		return
	}
	s.myBid[a.RoundId] = amount
}

// maxBid computes our ceiling for this round (doc 2.3-2.6).
func (s *SpiceStrategy) maxBid(snap game.Snapshot, a *client.AuctionEvent) int64 {
	bid, set := s.maxBidFloat(snap, a)
	if math.IsNaN(bid) || math.IsInf(bid, 0) || bid <= 0 {
		return 0
	}
	out := int64(bid)
	if set.MaxBid > 0 && out > set.MaxBid {
		out = set.MaxBid
	}
	if out < set.MinBid {
		return 0
	}
	return out
}

func (s *SpiceStrategy) maxBidFloat(snap game.Snapshot, a *client.AuctionEvent) (float64, client.AuctionSettings) {
	s.mu.Lock()
	w, bal := s.world, s.balance
	s.mu.Unlock()
	if w == nil {
		return 0, client.AuctionSettings{}
	}
	set := w.AuctionSettings
	capStores := set.MaxStoresPerTeam
	if capStores <= 0 {
		capStores = 1
	}

	// Wins so far, per team.
	wins := map[string]int{}
	for _, winner := range snap.RoundWinners {
		if winner != "" {
			wins[winner]++
		}
	}
	leadingElsewhere := 0
	for _, o := range snap.ActiveAuctions {
		if o != nil && o.RoundId != a.RoundId && o.CurrentLeader == snap.TeamName {
			leadingElsewhere++
		}
	}
	slotsLeft := capStores - wins[snap.TeamName] - leadingElsewhere
	if slotsLeft <= 0 {
		return 0, set
	}

	nTeams := 0
	for name := range w.TeamDisplayNames {
		if name != "Spectator" {
			nTeams++
		}
	}
	nStores := len(w.Stores)
	if nTeams == 0 || nStores == 0 {
		return 0, set
	}
	ownable := math.Min(float64(nStores), float64(nTeams*capStores))
	fOwn := ownable / float64(nStores)

	pop := map[string]float64{}
	totalPop := 0.0
	for _, z := range w.Zones {
		pop[z.Name] = float64(z.Population)
		totalPop += float64(z.Population)
	}

	// Expected memberships per zone, learned from the stores seen so far.
	memberships, seenStores := 0, 0
	membersSeen := map[string]int{}
	ownedSeen := map[string]int{}
	for name, zs := range snap.StoreZones {
		seenStores++
		memberships += len(zs)
		if name == a.StoreName {
			continue
		}
		for _, z := range zs {
			membersSeen[z]++
			if snap.RoundWinners[name] != "" {
				ownedSeen[z]++
			}
		}
	}
	avgMembers := 0.0
	if seenStores > 0 && len(w.Zones) > 0 {
		avgMembers = float64(nStores) * float64(memberships) / float64(seenStores) / float64(len(w.Zones))
	}

	known := zoneStoreCounts(w.Zones)
	cust := 0.0
	soloZones := 0
	for _, z := range a.ZoneNames {
		unseen := math.Max(0, avgMembers-1-float64(membersSeen[z]))
		if n, ok := known[z]; ok {
			unseen = math.Max(0, float64(n-1-membersSeen[z])) // exact, from zones[].storeIds
		}
		rivals := float64(ownedSeen[z]) + unseen*fOwn
		if s.cfg.Style != "B" && float64(seenStores) < float64(nStores)*s.cfg.P.EarlyPessimismFrac {
			rivals = float64(ownedSeen[z]) + unseen // winner's curse: pessimistic early
		}
		if rivals < 0.5 {
			soloZones++
		}
		cust += pop[z] / (1 + rivals)
	}
	avgCust := totalPop / ownable

	closed := len(snap.RoundWinners)
	remaining := nStores - closed
	full := 0
	for _, n := range wins {
		if n >= capStores {
			full++
		}
	}
	panicDNQ := wins[snap.TeamName] == 0 && remaining <= (nTeams-full)+1

	T := s.gameLength(0)
	D := int(math.Max(2, math.Floor(float64(T)*s.cfg.DurationFraction)))
	e := s.computeEcon(snap.Suppliers, D, T)
	units := func(c float64, shelf int) float64 {
		u := c * e.unitsPC
		if shelf > 0 && u > float64(shelf) {
			u = float64(shelf)
		}
		return u
	}
	uStore := units(cust, a.ShelfCapacity)
	uAvg := units(avgCust, 0)
	wc := func(u float64) float64 {
		return u * e.cMin * float64(s.cfg.P.InitDuration) * s.cfg.P.ReserveSafety
	}
	reserve := wc(uStore) + float64(slotsLeft-1)*wc(uAvg)
	budget := float64(bal) - reserve
	if panicDNQ && bal > 0 {
		// Never let working-capital reserve force a 0 bid when we have no store yet
		// and rounds are running out: keep a survival bid budget.
		survival := math.Min(float64(bal), math.Max(float64(set.MinBid), float64(bal)*0.25))
		if budget < survival {
			budget = survival
		}
	}
	if budget <= 0 {
		return 0, set
	}
	perSlot := budget / float64(slotsLeft)
	rel := 0.0
	if uAvg > 0 {
		rel = uStore / uAvg
	} else if avgCust > 0 {
		rel = cust / avgCust
	}

	var q float64
	switch s.cfg.Style {
	case "A":
		switch {
		case rel >= s.cfg.P.AHighRel:
			q = s.cfg.P.AHigh
		case rel >= s.cfg.P.AMidRel:
			q = s.cfg.P.AMid
		default:
			q = s.cfg.P.ALow
		}
	case "B":
		q = s.cfg.P.BEarly * rel
		if float64(seenStores) >= float64(nStores)*s.cfg.P.BLateFrac {
			q = rel
		}
		if len(a.ZoneNames) > 0 && soloZones == len(a.ZoneNames) {
			q *= s.cfg.P.BSolo
		}
	default: // C
		q = math.Max(s.cfg.P.CMin, math.Min(s.cfg.P.CMax, rel))
	}

	// Never finish the auction without a store.
	sharks := 0
	for team := range w.TeamDisplayNames {
		label := s.prof.Label(team, capStores)
		if label == "unknown" {
			label = s.mem[team].Label // nothing seen yet this game: trust earlier games
		}
		if team != snap.TeamName && label == "shark" {
			sharks++
		}
	}
	q *= storeFactor(rel, sharks, slotsLeft, remaining, s.cfg.P)
	if panicDNQ {
		q = math.Max(q, 1.0)
	}

	bid := perSlot * q * s.cfg.P.BidAggression
	if slotsLeft > 1 {
		bid = math.Min(bid, budget*s.cfg.P.BudgetCap)
	} else {
		bid = math.Min(bid, budget)
	}
	if panicDNQ && float64(set.MinBid) <= budget {
		bid = math.Max(bid, float64(set.MinBid))
	}
	value := uStore * (e.pStar - e.cEff) * math.Max(0, float64(T-2))
	bid = math.Min(bid, s.cfg.P.ValueCap*value)
	return bid, set
}

// snipeWindow is how long before a round closes we start bidding: a fraction of the
// round, but never less than one cooldown plus the last-shot margin (room for one bid).
func snipeWindow(roundMs, cooldown int64, p params.Params) int64 {
	floor := cooldown + p.LastShotMarginMs + 100
	if w := int64(float64(roundMs) * p.SnipeFrac); w > floor {
		return w
	}
	return floor
}

// storeFactor scales our bid by what the opponent profiles say: don't fight sharks
// for the top stores, and wait for better stores while plenty of rounds remain.
func storeFactor(rel float64, sharks, slotsLeft, roundsLeft int, p params.Params) float64 {
	f := 1.0
	if sharks > 0 && rel >= p.AHighRel {
		f *= p.SharkAvoid
	}
	if rel < 1 && roundsLeft > 2*slotsLeft {
		f *= p.Picky
	}
	return f
}

// zoneStoreCounts maps zone name -> number of stores in it, from zones[].storeIds.
// Zones without storeIds (older servers) are left out, so callers fall back to the estimate.
func zoneStoreCounts(zones []client.WorldZone) map[string]int {
	m := map[string]int{}
	for _, z := range zones {
		if z.StoreIds != nil {
			m[z.Name] = len(z.StoreIds)
		}
	}
	return m
}
