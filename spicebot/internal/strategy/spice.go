// Package strategy: spice.go is our competition strategy ("spicebot").
//
// Ground rule: nothing about the map is hardcoded. Every number is computed at
// runtime from GET /game/state, GET /suppliers, the auction / market /
// contracts / zone-stats events, or a probe. Formulas follow sections 1-3 of
// the team's "Spice Rush – Strategy Brainstorm" doc.
//
// Styles (--strategy):
//
//	A  Blue chip:  bid hardest for stores with the most expected customers.
//	B  Monopolist: bid cautiously early, harder late and where few rivals sit.
//	C  Rating climber: balanced bids; undercut the profit price slightly in
//	   shared zones to climb the rating.
package strategy

import (
	"context"
	"log/slog"
	"math"
	"regexp"
	"sort"
	"strconv"
	"sync"
	"time"

	"github.com/hackathon/playbot/internal/client"
	"github.com/hackathon/playbot/internal/game"
	"github.com/hackathon/playbot/internal/learn"
	"github.com/hackathon/playbot/internal/params"
)

// SpiceConfig holds tuning knobs. They are ratios or game-rule defaults, never map facts.
type SpiceConfig struct {
	Style            string        // "A", "B" or "C"
	ElasticityK      float64       // demandElasticityK (server default 3); not exposed by the API
	DemandPerCust    float64       // DEMAND_PER_CUSTOMER (server default 1.5); not exposed by the API
	PlayingTicks     int64         // game length if known (organizers); 0 = estimate from the contract limit
	ExpectedTicks    int64         // assumption used during the auction when PlayingTicks is 0
	DurationFraction float64       // maxContractDurationFraction (server default 0.1), used to estimate T from D
	CancelPenalty    float64       // contract cancel penalty (server default 0.2)
	MemoryPath       string        // team profiles kept between games ("" = off)
	P                params.Params // every tunable decision constant
}

// SpiceStrategy implements the competition bot.
type SpiceStrategy struct {
	cfg    SpiceConfig
	client *client.Client
	state  *game.State

	mu         sync.Mutex
	world      *client.WorldState
	balance    int64
	category   string
	tier       string
	maxDur     int   // D, probed during PLAYING (0 = unknown)
	lastTick   int64 // last PLAYING tick processed
	lastPrice  map[int64]int64
	nextBidAt  time.Time
	myBid      map[int64]int64 // roundId -> our last accepted bid (snapshots can be ~250 ms stale)
	roundMs    int64           // auction round length, learned from the longest time-left seen
	prof       *learn.Profiler
	pending    []sub             // submitted contracts not yet in the snapshot
	mult       map[int64]float64 // zone price reader: price multiplier per store
	prevRating map[int64]float64
	est        *learn.DemandEstimator // learns the hidden demand constants live
	prevInv    map[int64]int
	prevDel1   map[int64]int
	prevTick   map[int64]int64
	priorD     float64 // demand constants we started with (flags)
	priorK     float64
	mem                map[string]learn.TeamProfile // profiles from earlier games
	memSaved           bool
	rivalVisChecked    bool
	rivalPricesVisible bool
}

// NewSpice creates the strategy.
func NewSpice(cfg SpiceConfig, c *client.Client, s *game.State, balance int64) *SpiceStrategy {
	prof := learn.NewProfiler(cfg.P.ProfileWindow)
	mem := map[string]learn.TeamProfile{}
	if cfg.MemoryPath != "" {
		var err error
		if mem, err = learn.LoadProfiles(cfg.MemoryPath); err != nil {
			slog.Warn("memory: load failed, starting fresh", "err", err)
			mem = map[string]learn.TeamProfile{}
		}
		slog.Info("memory: loaded", "teams", len(mem))
	}
	s.OnBid = prof.Bid
	s.OnSeen = prof.Seen
	s.OnClosed = func(round int64, winner string) {
		prof.Closed(round, winner)
		slog.Info("auction: closed", "round", round, "winner", winner, "winnerStyle", prof.Label(winner, 0))
	}
	return &SpiceStrategy{cfg: cfg, client: c, state: s, balance: balance, lastPrice: map[int64]int64{}, myBid: map[int64]int64{}, lastTick: -1, prof: prof, mult: map[int64]float64{}, prevRating: map[int64]float64{},
		est: learn.NewDemandEstimator(20), prevInv: map[int64]int{}, prevDel1: map[int64]int{}, prevTick: map[int64]int64{}, mem: mem,
		priorD: cfg.DemandPerCust, priorK: cfg.ElasticityK}
}

// Start launches the auction loop. It needs sub-tick timing to bid late in each round.
func (s *SpiceStrategy) Start(ctx context.Context) {
	go s.auctionLoop(ctx)
}

// ---------------------------------------------------------------- economics

type econ struct {
	W, R    float64 // average listed price, reservation price
	cMin    float64 // cheapest listed price (score value of inventory)
	cEff    float64 // effective unit cost per delivered unit
	pStar   float64 // profit-maximizing price
	unitsPC float64 // units bought per customer per tick at pStar
	T       int64   // game length estimate
	D       int     // max contract duration
}

func (s *SpiceStrategy) computeEcon(sups []client.Supplier, D int, T int64) econ {
	var e econ
	if len(sups) == 0 {
		return e
	}
	sum := 0.0
	e.cMin = math.MaxFloat64
	for _, sp := range sups {
		sum += float64(sp.PricePerUnit)
		e.cMin = math.Min(e.cMin, float64(sp.PricePerUnit))
	}
	e.W = sum / float64(len(sups))
	e.R = s.cfg.ElasticityK * e.W
	e.D, e.T = D, T
	e.cEff = e.cMin * costFactor(D, s.cfg.CancelPenalty, s.cfg.P.CancelAndRoll)
	e.pStar = (e.R + e.cEff) / 2
	if e.R > 0 {
		e.unitsPC = s.cfg.DemandPerCust * math.Max(0, 1-e.pStar/e.R)
	}
	return e
}

// costFactor: paid ticks per delivered tick (doc 2.1).
func costFactor(D int, penalty float64, roll bool) float64 {
	d := float64(D)
	switch {
	case D >= 3 && roll:
		return (d - 2*(1-penalty)) / (d - 2)
	case D >= 2:
		return d / (d - 1)
	default:
		return 1e9 // a 1-tick contract never delivers
	}
}

func (s *SpiceStrategy) gameLength(D int) int64 {
	if s.cfg.PlayingTicks > 0 {
		return s.cfg.PlayingTicks
	}
	if D > 0 && s.cfg.DurationFraction > 0 {
		return int64(math.Round(float64(D) / s.cfg.DurationFraction))
	}
	return s.cfg.ExpectedTicks
}

// ---------------------------------------------------------------- auction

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

func (s *SpiceStrategy) refreshWorld(ctx context.Context) {
	w, err := s.client.GetWorld(ctx)
	if err != nil {
		slog.Debug("world refresh failed", "err", err)
		return
	}
	me, err := s.client.GetMe(ctx)
	s.mu.Lock()
	s.world = w
	if err == nil {
		s.balance = me.Balance
	}
	s.mu.Unlock()
}

func (s *SpiceStrategy) getWorld() *client.WorldState {
	s.mu.Lock()
	w := s.world
	s.mu.Unlock()
	return w
}

// setOpeningPrices prices every owned store at the API maximum until stock arrives (doc 2.7).
func (s *SpiceStrategy) setOpeningPrices(ctx context.Context) {
	snap := s.state.Snapshot()
	w := s.getWorld()
	if w == nil || len(snap.Suppliers) == 0 {
		return
	}
	for _, st := range w.Stores {
		if st.Owner == snap.TeamName {
			s.setPrice(ctx, st.Id, 1_000_000, snap.Suppliers[0])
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

// ---------------------------------------------------------------- playing

// OnTick runs the PLAYING logic once per tick.
func (s *SpiceStrategy) OnTick(ctx context.Context) {
	snap := s.state.Snapshot()
	switch snap.Phase {
	case "PLAYING":
	case "FINISHED":
		for i, e := range snap.Leaderboard {
			if e.TeamName == snap.TeamName {
				slog.Info("game finished", "position", i+1, "score", e.Score, "balance", e.Balance)
			}
		}
		return
	default:
		return
	}
	if snap.Tick == s.lastTick && snap.Tick != 0 {
		return
	}
	s.lastTick = snap.Tick
	if len(snap.MyStores) == 0 {
		return
	}
	sups, err := s.client.GetSuppliers(ctx) // live usedCapacity
	if err != nil || len(sups) == 0 {
		sups = snap.Suppliers
	}
	s.category, s.tier = sups[0].ProductCategory, sups[0].QualityTier
	if s.maxDur == 0 {
		s.probeDuration(ctx, snap, sups)
	}
	s.saveMemory(snap)
	if !s.rivalVisChecked {
		s.rivalVisChecked = true
		if s.client != nil {
			s.refreshWorld(ctx)
		}
		s.rivalPricesVisible = hasRivalPricing(s.getWorld(), snap.TeamName)
	} else if s.rivalPricesVisible && snap.Tick%2 == 0 && s.client != nil {
		s.refreshWorld(ctx)
	}
	if d, k, ok := s.est.Estimate(); ok {
		s.cfg.DemandPerCust = adoptDemand(s.priorD, s.cfg.DemandPerCust, d, ok, s.cfg.P)
		s.cfg.ElasticityK = adoptDemand(s.priorK, s.cfg.ElasticityK, k, ok, s.cfg.P)
		if snap.Tick%20 == 0 {
			slog.Info("demand: estimate", "d", d, "k", k)
		}
	}
	T := s.gameLength(s.maxDur)
	e := s.computeEcon(sups, s.maxDur, T)
	t := snap.Tick
	s.mu.Lock()
	if snap.Balance > 0 {
		s.balance = snap.Balance
	}
	bal := s.balance
	s.mu.Unlock()

	// Cancel first, so the order logic sees the real pipeline.
	cancelled := map[int64]bool{}
	for _, c := range snap.Contracts {
		submitted := c.EndTick - int64(c.DurationTicks)
		switch {
		case c.Status == "ACTIVE" && s.cfg.P.CancelAndRoll && c.DurationTicks >= 3 && t == c.EndTick-1 && c.EndTick <= T:
			cancelled[c.ContractId] = true // doc 2.1 cancel-and-roll
		case c.Status == "QUEUED" && t >= submitted+2 && c.EndTick-t > 2:
			cancelled[c.ContractId] = true // stuck in the queue: take 80% back
		}
	}
	for id := range cancelled {
		if err := s.client.CancelContract(ctx, id); err != nil {
			slog.Warn("contracts: cancel failed", "id", id, "err", err)
			delete(cancelled, id)
		}
	}

	s.pending = unseen(s.pending, snap.Contracts, t)
	ordered := map[int64]int{}   // supplierId -> units ordered this tick
	queuedAt := map[int64]bool{} // suppliers where one of our contracts is stuck QUEUED (a hoarder or a rush)
	for _, c := range snap.Contracts {
		if c.Status == "QUEUED" && !cancelled[c.ContractId] {
			queuedAt[c.SupplierId] = true
		}
	}
	cash := float64(bal)
	for _, st := range snap.MyStores {
		cust, shared := s.customers(snap, st)
		maxDemand := cust * s.cfg.DemandPerCust
		inv := 0
		for _, it := range st.Inventory {
			inv += it.Quantity
		}

		// Pipeline for this store.
		del1, del2 := 0, 0 // units arriving next tick, and in two ticks
		for _, c := range snap.Contracts {
			if c.StoreId != st.StoreId || cancelled[c.ContractId] {
				continue
			}
			lastDelivery := c.EndTick
			if s.cfg.P.CancelAndRoll && c.DurationTicks >= 3 && c.EndTick <= T {
				lastDelivery = c.EndTick - 1
			}
			if c.Status == "ACTIVE" && lastDelivery >= t+1 {
				del1 += c.QuantityPerTick
			}
			if (c.Status == "ACTIVE" || c.Status == "QUEUED") && lastDelivery >= t+2 {
				del2 += c.QuantityPerTick
			}
		}
		pd1, pd2 := pendingDeliveries(s.pending, st.StoreId) // not in the snapshot yet; count so we don't order twice
		del1, del2 = del1+pd1, del2+pd2
		if pi, ok := s.prevInv[st.StoreId]; ok {
			if lp := float64(s.lastPrice[st.StoreId]); lp > 0 && lp < e.R {
				if sold, ok := soldLastTick(pi, s.prevDel1[st.StoreId], inv, s.prevTick[st.StoreId], t); ok {
					s.est.Observe(lp, e.W, int(cust), sold, inv == 0)
				}
			}
		}
		s.prevInv[st.StoreId], s.prevDel1[st.StoreId], s.prevTick[st.StoreId] = inv, del1, t
		avail := inv + int(math.Min(float64(del1), float64(st.ShelfCapacity-inv)))

		// ---- price (doc 2.2, 2.7, 2.10, 2.11)
		p := e.pStar
		if s.cfg.Style == "C" && shared {
			p = e.pStar * (1 - s.cfg.P.Undercut)
		}
		p = s.readZonePrice(snap, st, p, e.cEff, e.R, inv > 0, shared)
		if s.cfg.P.PriceAtCost {
			p = e.cEff * 1.02 // sparring warrior
		}
		forecast := 0.0
		if e.R > 0 {
			forecast = maxDemand * math.Max(0, 1-p/e.R)
		}
		var price int64
		switch {
		case avail == 0:
			price = 1_000_000 // nothing to sell: zero willing demand, no stockout penalty
		case t >= T-s.cfg.P.EndgameTicks:
			pEnd := math.Max((e.R+e.cMin)/2, e.R*(1-float64(avail)/math.Max(1, maxDemand)))
			price = int64(math.Ceil(pEnd))
		case float64(avail) < forecast:
			price = int64(math.Ceil(e.R * (1 - float64(avail)/math.Max(1, maxDemand)))) // rationing
		default:
			price = int64(math.Round(p))
		}
		if price < 1 {
			price = 1
		}
		s.setPrice(ctx, st.StoreId, price, sups[0])

		// ---- supply (doc 2.8, 2.9, 2.1)
		if t >= T-2 {
			continue // a new contract could not deliver enough before the end
		}
		invEnd := math.Max(0, float64(inv+del1)-forecast)
		target := forecast + (taperBuffer(s.cfg.P.TargetBuffer, T, t, e.D)*forecast-invEnd)/s.cfg.P.TargetSmoothing
		target = math.Max(0, math.Min(target, float64(st.ShelfCapacity)-invEnd))
		need := int(math.Round(target)) - del2
		if need < int(math.Max(3, s.cfg.P.MinOrderFrac*forecast)) {
			continue
		}
		dur := endgameDur(e.D, T, t)
		if dur < 3 {
			continue
		}
		for need > 0 {
			qty := minInt(need, s.cfg.P.ChunkQty)
			sp := cheapestFree(sups, ordered, qty)
			full := sp == nil
			chunkDur := dur
			if full {
				if s.cfg.P.QueueOverbid <= 0 {
					break
				}
				sp = cheapest(sups) // every supplier is full: queue at the cheapest and outbid the queue
				qty = minInt(qty, sp.CapacityPerTick)
				qd, ok := queueChunk(true, queuedAt[sp.Id], dur)
				if !ok {
					break
				}
				chunkDur = qd
			} else {
				qty = minInt(qty, sp.CapacityPerTick-sp.UsedCapacity-ordered[sp.Id])
			}
			price := offerPrice(sp.PricePerUnit, full, queuedAt[sp.Id], s.cfg.P)
			d := chunkDur
			budget := cash * s.cfg.P.CashForStock
			if cost := float64(price) * float64(qty) * float64(d); cost > budget {
				d = int(budget / (float64(price) * float64(qty)))
				if d < 3 {
					qty = int(budget / (float64(price) * 3))
					d = 3
				}
			}
			if qty <= 0 || d < 3 {
				break
			}
			req := client.ContractRequest{SupplierId: sp.Id, StoreId: st.StoreId, QuantityPerTick: qty, OfferedPrice: price, DurationTicks: d}
			if err := s.client.SubmitContract(ctx, req); err != nil {
				slog.Warn("contracts: submit failed", "supplier", sp.Name, "qty", qty, "dur", d, "err", err)
				if m := durRe.FindStringSubmatch(err.Error()); m != nil {
					s.maxDur, _ = strconv.Atoi(m[1])
				}
				break
			}
			slog.Info("contracts: submitted", "store", st.StoreName, "supplier", sp.Name, "qty", qty, "dur", d, "price", price, "queued", full)
			ordered[sp.Id] += qty
			if full {
				queuedAt[sp.Id] = true // one deliberately queued contract per supplier
			}
			s.pending = append(s.pending, sub{store: st.StoreId, qty: qty, dur: d, tick: t})
			cash -= float64(price) * float64(qty) * float64(d)
			need -= qty
		}
	}
}

var durRe = regexp.MustCompile(`limit of (\d+) ticks`)

// probeDuration finds the max contract duration D for free: an over-long request is
// rejected (400) before any charge, and the message names the limit.
func (s *SpiceStrategy) probeDuration(ctx context.Context, snap game.Snapshot, sups []client.Supplier) {
	sp := sups[0]
	req := client.ContractRequest{SupplierId: sp.Id, StoreId: snap.MyStores[0].StoreId, QuantityPerTick: 1, OfferedPrice: sp.PricePerUnit, DurationTicks: 100001}
	err := s.client.SubmitContract(ctx, req)
	if err != nil {
		if m := durRe.FindStringSubmatch(err.Error()); m != nil {
			s.maxDur, _ = strconv.Atoi(m[1])
		}
	}
	if s.maxDur == 0 {
		s.maxDur = int(math.Max(2, math.Floor(float64(s.cfg.ExpectedTicks)*s.cfg.DurationFraction)))
		slog.Warn("could not probe contract limit, using estimate", "D", s.maxDur, "err", err)
	}
	slog.Info("contract duration limit", "D", s.maxDur, "estimatedGameTicks", s.gameLength(s.maxDur))
}

// customers estimates this store's customers per tick from zone-stats, and whether
// it shares any zone with another owned store.
func (s *SpiceStrategy) customers(snap game.Snapshot, st client.StoreState) (float64, bool) {
	cust, shared := 0.0, false
	for _, z := range snap.Zones {
		var mine, sum float64
		owners := 0
		for _, zs := range z.Stores {
			if zs.OwnerTeam == "" {
				continue
			}
			owners++
			sum += zs.Rating
			if zs.StoreId == st.StoreId {
				mine = zs.Rating
			}
		}
		if mine == 0 || sum == 0 {
			continue
		}
		if owners > 1 {
			shared = true
		}
		cust += float64(z.Population) * mine / sum
	}
	if cust == 0 { // zone-stats not received yet: fall back to auction-time knowledge
		if w := s.getWorld(); w != nil {
			for _, zn := range snap.StoreZones[st.StoreName] {
				for _, z := range w.Zones {
					if z.Name == zn {
						cust += float64(z.Population) / 2
					}
				}
			}
		}
	}
	return cust, shared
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

func cheapestFree(sups []client.Supplier, ordered map[int64]int, want int) *client.Supplier {
	sorted := append([]client.Supplier{}, sups...)
	sort.Slice(sorted, func(i, j int) bool { return sorted[i].PricePerUnit < sorted[j].PricePerUnit })
	for i := range sorted {
		free := sorted[i].CapacityPerTick - sorted[i].UsedCapacity - ordered[sorted[i].Id]
		if free >= want {
			return &sorted[i]
		}
	}
	return nil
}

func cheapest(sups []client.Supplier) *client.Supplier {
	best := &sups[0]
	for i := range sups {
		if sups[i].PricePerUnit < best.PricePerUnit {
			best = &sups[i]
		}
	}
	return best
}

func minInt(a, b int) int {
	if a < b {
		return a
	}
	return b
}

// offerPrice is the per-unit price we offer a supplier. Queued contracts activate
// highest offer first, so when the supplier is full (or our last order there queued)
// we pay QueueOverbid over list to jump the queue. Never below list.
func offerPrice(list int64, supplierFull, queuedBefore bool, p params.Params) int64 {
	if (!supplierFull && !queuedBefore) || p.QueueOverbid <= 0 {
		return list
	}
	return int64(math.Ceil(float64(list) * (1 + p.QueueOverbid)))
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

// sub is a contract we submitted that the contracts stream may not show yet.
type sub struct {
	store    int64
	qty, dur int
	tick     int64
}

// unseen keeps the submissions not yet visible in the snapshot (each snapshot
// contract matches at most one), dropping any older than 2 ticks.
func unseen(pend []sub, cs []client.ContractState, now int64) []sub {
	used := make([]bool, len(cs))
	var out []sub
	for _, p := range pend {
		if now-p.tick > 2 {
			continue
		}
		found := false
		for i, c := range cs {
			start := c.EndTick - int64(c.DurationTicks)
			if !used[i] && c.StoreId == p.store && c.QuantityPerTick == p.qty && c.DurationTicks == p.dur &&
				start >= p.tick && start <= p.tick+2 {
				used[i], found = true, true
				break
			}
		}
		if !found {
			out = append(out, p)
		}
	}
	return out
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
		if rivalAvg, ok := rivalZoneAvgPrice(s.getWorld(), snap, st.StoreId, s.category, s.tier, maxValid); ok {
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
func rivalZoneAvgPrice(w *client.WorldState, snap game.Snapshot, storeID int64, category, tier string, maxValid float64) (float64, bool) {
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

// saveMemory stores this game's auction profiles once, when trading starts
// (the auction is over, so they are final), merged with earlier games.
func (s *SpiceStrategy) saveMemory(snap game.Snapshot) {
	w := s.getWorld()
	if s.memSaved || s.cfg.MemoryPath == "" || w == nil {
		return
	}
	s.memSaved = true
	cur := map[string]learn.TeamProfile{}
	for team := range w.TeamDisplayNames {
		if team == snap.TeamName || team == "Spectator" {
			continue
		}
		jump, early, late, won := s.prof.Stats(team)
		cur[team] = learn.TeamProfile{Label: s.prof.Label(team, 0), Games: 1, MeanJump: jump, EarlyFrac: early, LateFrac: late, StoresWon: won}
	}
	if err := learn.SaveProfiles(s.cfg.MemoryPath, learn.MergeProfiles(s.mem, cur)); err != nil {
		slog.Warn("memory: save failed", "err", err)
		return
	}
	slog.Info("memory: saved", "teams", len(cur), "path", s.cfg.MemoryPath)
}

// pendingDeliveries: submitted contracts start QUEUED and first deliver at t+2,
// so they count towards del2 only.
func pendingDeliveries(pend []sub, store int64) (del1, del2 int) {
	for _, p := range pend {
		if p.store == store && p.dur >= 2 {
			del2 += p.qty
		}
	}
	return 0, del2
}

// soldLastTick infers last tick's sales; only valid across consecutive ticks.
func soldLastTick(prevInv, prevDel1, inv int, prevTick, tick int64) (int, bool) {
	if tick != prevTick+1 {
		return 0, false
	}
	return max(0, prevInv+prevDel1-inv), true // shortcut: assumes last tick's expected delivery arrived
}

// adoptDemand moves a demand constant towards a live estimate, gradually, and only
// when learning is on and the estimate is within 2x of the starting value.
func adoptDemand(prior, cur, est float64, ok bool, p params.Params) float64 {
	if !ok || !p.LearnDemand || est < prior/2 || est > prior*2 {
		return cur
	}
	return cur + p.LearnRate*(est-cur)
}

// queueChunk: when every supplier is full we may queue one short contract per
// supplier (a stuck one is cancelled after 2 ticks at a penalty, so keep it small).
func queueChunk(full, queuedAlready bool, dur int) (int, bool) {
	if !full {
		return dur, true
	}
	if queuedAlready {
		return 0, false
	}
	return min(dur, 3), true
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

// endgameDur: near the end, end at T+1 so the contract still delivers on tick T and is
// refunded for the undelivered tick (gap 2), instead of expiring at T.
func endgameDur(D int, T, t int64) int {
	if rem := int(T - t + 1); D > rem {
		return rem
	}
	return D
}

// taperBuffer shrinks the stock buffer linearly to 0 over the last D ticks: leftover stock
// is scored at the cheapest supplier price, below what we paid (gap 2).
func taperBuffer(buf float64, T, t int64, D int) float64 {
	if D <= 0 {
		return buf
	}
	return buf * math.Max(0, math.Min(1, float64(T-t-2)/float64(D)))
}
