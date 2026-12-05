package strategy

// Auction: Claude owns this file (see AGENTS.md).

import (
	"context"
	"log/slog"
	"math"
	"sort"
	"sync"
	"time"

	"github.com/hackathon/playbot/internal/client"
	"github.com/hackathon/playbot/internal/game"
	"github.com/hackathon/playbot/internal/learn"
	"github.com/hackathon/playbot/internal/params"
)

func (s *SpiceStrategy) auctionLoop(ctx context.Context) {
	period := 100 * time.Millisecond
	if s.cfg.P.AucPollMs > 0 {
		period = time.Duration(s.cfg.P.AucPollMs) * time.Millisecond
	}
	tk := time.NewTicker(period)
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
			if s.cfg.P.AucRivalBudget {
				s.refreshRivalCash(ctx)
			}
		}
		if len(snap.ActiveAuctions) == 0 || s.getWorld() == nil {
			continue
		}
		for _, a := range snap.ActiveAuctions {
			if a != nil && a.Status != "CLOSED" {
				if s.cfg.P.AucMarket && !s.auc.valued(a.StoreName) {
					s.maxBid(snap, a) // records the store's relative score for the market rate
				}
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
	finalShot := left <= cooldown+s.cfg.P.LastShotMarginMs
	if s.cfg.P.AucTiming {
		var skip bool
		finalShot, skip = shotPlan(left, cooldown, s.auc.rtt(), s.cfg.P.AucFinalMs)
		if skip {
			return // a bid now would put us in cooldown over our final shot
		}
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
	if finalShot { // last realistic shot: a big jump, still capped by our ceiling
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
	pad := int64(50)
	if s.cfg.P.AucTiming {
		pad = 10
	}
	s.nextBidAt = now.Add(time.Duration(cooldown+pad) * time.Millisecond)
	slog.Info("auction: bid", "store", a.StoreName, "amount", amount, "high", a.CurrentHighBid, "max", maxBid, "msLeft", left, "final", finalShot)
	sent := time.Now()
	err := s.client.PlaceBid(ctx, a.RoundId, amount)
	s.auc.observeRTT(time.Since(sent))
	if err != nil {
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
	resDur := reserveDur(s.cfg.P.InitDuration, D, s.cfg.P.AucReserveDurFrac)
	wc := func(u float64) float64 {
		return u * e.cMin * float64(resDur) * s.cfg.P.ReserveSafety
	}
	reserve := wc(uStore) + float64(slotsLeft-1)*wc(uAvg)
	if s.cfg.P.AucKeepWon {
		reserve += float64(wins[snap.TeamName]) * wc(uAvg) // first stock of stores already won
	}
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

	rel = shrinkRel(rel, s.cfg.P.AucShrink)
	s.auc.setRel(a.StoreName, rel)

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
	ramp := dnqRamp(wins[snap.TeamName], closed, nStores, s.cfg.P.AucDNQFrac, s.cfg.P.AucDNQRamp)
	q *= ramp
	if s.cfg.P.AucTwoPhase && !panicDNQ && !(wins[snap.TeamName] == 0 && ramp > 1) {
		rank, ok := storeRanks(w)[a.StoreName]
		if !ok {
			rank = relRank(s.auc.rels(), a.StoreName, rel)
		}
		q *= phaseFactor(wins[snap.TeamName], slotsLeft, closed, nStores, rank, s.cfg.P)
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

	// Contrarian: don't pay more than rivals have been paying for similar stores,
	// unless we risk finishing without a store.
	if s.cfg.P.AucMarket && !panicDNQ && ramp <= 1 {
		rate, n := marketRate(snap.RoundPrices, snap.RoundWinners, s.auc.rels(), snap.TeamName)
		if s.cfg.P.AucMarketMemory {
			rate, n = withMarketPrior(rate, n, s.market, s.auc.startBalance(bal), s.cfg.P.AucMarketMin-1)
		}
		if n >= s.cfg.P.AucMarketMin {
			bid = math.Min(bid, math.Max(float64(set.MinBid), s.cfg.P.AucMarketMult*rate*rel))
		}
	}
	// React to the rivals' bidding style, seen in the prices of closed rounds.
	if s.cfg.P.AucReactive && !panicDNQ && ramp <= 1 {
		rate, n := marketRate(snap.RoundPrices, snap.RoundWinners, s.auc.rels(), snap.TeamName)
		if n >= max(2, s.cfg.P.AucMarketMin) {
			f := reactiveFactor(rate/math.Max(1, float64(s.auc.startBalance(bal))), rel)
			if f != 1 {
				slog.Info("auction: reactive", "store", a.StoreName, "heat", rate/math.Max(1, float64(s.auc.startBalance(bal))), "rel", rel, "factor", f)
			}
			bid *= f
		}
	}
	// Nobody can outbid the richest rival that still has a free slot.
	if s.cfg.P.AucRivalBudget {
		if c, ok := rivalBudgetCap(s.auc.rivalCash(), wins, capStores, snap.TeamName); ok {
			bid = math.Min(bid, math.Max(float64(set.MinBid), float64(c+1)))
		}
	}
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

// aucState is the auction v2 state: bid round-trip time, the relative score of every
// store we valued, and rival cash from the leaderboard.
type aucState struct {
	mu       sync.Mutex
	rttMs    float64
	relBy    map[string]float64
	cashBy   map[string]int64
	startBal int64 // our balance when we first valued a store (= starting cash)
}

// startBalance remembers the first balance it is given and returns it from then on.
func (a *aucState) startBalance(bal int64) int64 {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.startBal == 0 && bal > 0 {
		a.startBal = bal
	}
	return a.startBal
}

func (a *aucState) observeRTT(d time.Duration) {
	a.mu.Lock()
	defer a.mu.Unlock()
	ms := float64(d.Milliseconds())
	if a.rttMs == 0 {
		a.rttMs = ms
	} else {
		a.rttMs = 0.7*a.rttMs + 0.3*ms
	}
}

func (a *aucState) rtt() float64 {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.rttMs
}

func (a *aucState) setRel(store string, rel float64) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.relBy == nil {
		a.relBy = map[string]float64{}
	}
	if _, ok := a.relBy[store]; !ok { // first valuation, before the round's own events skew it
		a.relBy[store] = rel
	}
}

func (a *aucState) valued(store string) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	_, ok := a.relBy[store]
	return ok
}

func (a *aucState) rels() map[string]float64 {
	a.mu.Lock()
	defer a.mu.Unlock()
	out := make(map[string]float64, len(a.relBy))
	for k, v := range a.relBy {
		out[k] = v
	}
	return out
}

func (a *aucState) rivalCash() map[string]int64 {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.cashBy == nil {
		return nil
	}
	out := make(map[string]int64, len(a.cashBy))
	for k, v := range a.cashBy {
		out[k] = v
	}
	return out
}

func (s *SpiceStrategy) refreshRivalCash(ctx context.Context) {
	if s.client == nil {
		return
	}
	lb, err := s.client.GetLeaderboard(ctx)
	if err != nil || len(lb) == 0 {
		return
	}
	m := make(map[string]int64, len(lb))
	for _, e := range lb {
		m[e.TeamName] = e.Balance
	}
	s.auc.mu.Lock()
	s.auc.cashBy = m
	s.auc.mu.Unlock()
}

// shotPlan decides whether this bid is the final shot, and whether to skip it because the
// cooldown it starts would still be running when the final shot is due.
func shotPlan(left, cooldown int64, rttMs float64, finalMs int64) (final, skip bool) {
	f := float64(finalMs)
	if 2*rttMs > f {
		f = 2 * rttMs
	}
	if float64(left) <= f {
		return true, false
	}
	return false, float64(left-cooldown) < f
}

// shrinkRel pulls an extreme relative score toward the map average (1).
func shrinkRel(rel, k float64) float64 {
	if k >= 1 || rel <= 0 {
		return rel
	}
	return 1 + k*(rel-1)
}

// dnqRamp raises the bid cap once frac of the rounds closed and we still own no store:
// linearly from 1 to 1+ramp when every round is gone.
func dnqRamp(myWins, closed, nStores int, frac, ramp float64) float64 {
	if frac <= 0 || myWins > 0 || nStores <= 0 {
		return 1
	}
	start := frac * float64(nStores)
	if float64(closed) < start {
		return 1
	}
	span := math.Max(1, float64(nStores)-start)
	return 1 + ramp*math.Min(1, (float64(closed)-start)/span)
}

// marketRate is the median price rivals paid per unit of relative score, over closed
// rounds won by someone else whose store we valued.
func marketRate(prices map[string]int64, winners map[string]string, rel map[string]float64, me string) (float64, int) {
	var r []float64
	for store, who := range winners {
		if who == "" || who == me {
			continue
		}
		p, okP := prices[store]
		v, okV := rel[store]
		if !okP || !okV || v <= 0 || p <= 0 {
			continue
		}
		r = append(r, float64(p)/v)
	}
	if len(r) == 0 {
		return 0, 0
	}
	sort.Float64s(r)
	m := r[len(r)/2]
	if len(r)%2 == 0 {
		m = (r[len(r)/2-1] + r[len(r)/2]) / 2
	}
	return m, len(r)
}

// rivalBudgetCap is the most any rival that can still win a store could bid: the cash of the
// richest team other than us below the store cap. ok is false without leaderboard data.
func rivalBudgetCap(cash map[string]int64, wins map[string]int, capStores int, me string) (int64, bool) {
	if len(cash) == 0 {
		return 0, false
	}
	var best int64
	for team, c := range cash {
		if team == me || wins[team] >= capStores {
			continue
		}
		if c > best {
			best = c
		}
	}
	return best, true
}

// storeRanks gives every store its rank on the map, as the fraction of stores with a
// strictly higher static score (0 = best). Static score = sum over the store's zones of
// population / stores in the zone, from zones[].storeIds; empty on older servers.
func storeRanks(w *client.WorldState) map[string]float64 {
	score := map[int64]float64{}
	for _, z := range w.Zones {
		if len(z.StoreIds) == 0 {
			continue
		}
		for _, id := range z.StoreIds {
			score[id] += float64(z.Population) / float64(len(z.StoreIds))
		}
	}
	out := map[string]float64{}
	if len(score) == 0 || len(w.Stores) == 0 {
		return out
	}
	for _, st := range w.Stores {
		higher := 0
		for _, o := range w.Stores {
			if score[o.Id] > score[st.Id] {
				higher++
			}
		}
		out[st.Name] = float64(higher) / float64(len(w.Stores))
	}
	return out
}

// relRank is the fallback rank: fraction of the stores valued so far with a higher score.
func relRank(rels map[string]float64, store string, rel float64) float64 {
	n, higher := 0, 0
	for name, r := range rels {
		if name == store {
			continue
		}
		n++
		if r > rel {
			higher++
		}
	}
	if n == 0 {
		return 0
	}
	return float64(higher) / float64(n)
}

// phaseFactor is the two-phase rule. Phase 1 (no store yet): full bids only on the top
// AucTopFrac of the map, AucOffTop on the rest. Phase 2 (one store, a slot left): bid
// AucSecondMult until AucSecondLate of the rounds closed, when the leftovers go cheap.
func phaseFactor(myWins, slotsLeft, closed, nStores int, rank float64, p params.Params) float64 {
	if myWins == 0 {
		if rank < p.AucTopFrac {
			return 1
		}
		return p.AucOffTop
	}
	if slotsLeft > 0 && nStores > 0 && float64(closed) < p.AucSecondLate*float64(nStores) {
		return p.AucSecondMult
	}
	return 1
}

// withMarketPrior blends the live market rate with earlier games' rate (scaled by our
// starting cash), counting the memory as weight closed rounds. n is the evidence count.
// The caller passes AucMarketMin-1, so at least one live round is needed before the cap applies.
func withMarketPrior(rate float64, n int, m learn.MarketMemory, startBal int64, weight int) (float64, int) {
	if m.Games == 0 || m.RateFrac <= 0 || startBal <= 0 || weight <= 0 {
		return rate, n
	}
	prior := m.RateFrac * float64(startBal)
	return (prior*float64(weight) + rate*float64(n)) / float64(weight+n), n + weight
}

// reserveDur: ticks of first stock the auction keeps cash for. Our first contracts are
// prepaid for much longer than InitDuration, so optionally size it from D.
func reserveDur(initDur, D int, frac float64) int {
	if frac <= 0 {
		return initDur
	}
	return max(initDur, int(math.Ceil(frac*float64(D))))
}

// reactiveFactor: heat = what rivals pay for an average store, as a share of starting
// cash. Hot (> 35%): rivals overpay, so leave them the top stores and bid more for the
// cheaper ones. Cold (< 10%): rivals are passive, so grab the top stores early.
func reactiveFactor(heat, rel float64) float64 {
	switch {
	case heat > 0.35 && rel >= 1.2:
		return 0.7
	case heat > 0.35 && rel < 1:
		return 1.2
	case heat > 0 && heat < 0.10 && rel >= 1.2:
		return 1.3
	}
	return 1
}
