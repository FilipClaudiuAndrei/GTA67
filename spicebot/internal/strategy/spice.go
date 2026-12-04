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
)

// SpiceConfig holds tuning knobs. They are ratios or game-rule defaults, never map facts.
type SpiceConfig struct {
	Style            string  // "A", "B" or "C"
	ElasticityK      float64 // demandElasticityK (server default 3); not exposed by the API
	DemandPerCust    float64 // DEMAND_PER_CUSTOMER (server default 1.5); not exposed by the API
	PlayingTicks     int64   // game length if known (organizers); 0 = estimate from the contract limit
	ExpectedTicks    int64   // assumption used during the auction when PlayingTicks is 0
	DurationFraction float64 // maxContractDurationFraction (server default 0.1), used to estimate T from D
	CancelPenalty    float64 // contract cancel penalty (server default 0.2)
	Undercut         float64 // style C: fraction under the profit price in shared zones
	ChunkQty         int     // max units per contract (orders are split into chunks)
	SnipeMs          int64   // start bidding this many ms before a round's deadline
	EndgameTicks     int64   // last N ticks use clear-out pricing
	InitDuration     int     // contract length used to size the cash reserve for stock
	CashForStock     float64 // max fraction of current cash one tick of ordering may prepay
	CancelAndRoll    bool    // cancel ACTIVE contracts right after their second-to-last delivery
}

// SpiceStrategy implements the competition bot.
type SpiceStrategy struct {
	cfg    SpiceConfig
	client *client.Client
	state  *game.State

	mu        sync.Mutex
	world     *client.WorldState
	balance   int64
	category  string
	tier      string
	maxDur    int   // D, probed during PLAYING (0 = unknown)
	lastTick  int64 // last PLAYING tick processed
	lastPrice map[int64]int64
	nextBidAt time.Time
	myBid     map[int64]int64 // roundId -> our last accepted bid (snapshots can be ~250 ms stale)
}

// NewSpice creates the strategy.
func NewSpice(cfg SpiceConfig, c *client.Client, s *game.State, balance int64) *SpiceStrategy {
	return &SpiceStrategy{cfg: cfg, client: c, state: s, balance: balance, lastPrice: map[int64]int64{}, myBid: map[int64]int64{}, lastTick: -1}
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
	e.cEff = e.cMin * costFactor(D, s.cfg.CancelPenalty, s.cfg.CancelAndRoll)
	e.pStar = (e.R + e.cEff) / 2
	e.unitsPC = s.cfg.DemandPerCust * math.Max(0, 1-e.pStar/e.R)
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
		if len(snap.ActiveAuctions) == 0 || s.world == nil {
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

// setOpeningPrices prices every owned store at the API maximum until stock arrives (doc 2.7).
func (s *SpiceStrategy) setOpeningPrices(ctx context.Context) {
	snap := s.state.Snapshot()
	if s.world == nil || len(snap.Suppliers) == 0 {
		return
	}
	for _, st := range s.world.Stores {
		if st.Owner == snap.TeamName {
			s.setPrice(ctx, st.Id, 1_000_000, snap.Suppliers[0])
		}
	}
}

func (s *SpiceStrategy) maybeBid(ctx context.Context, snap game.Snapshot, a *client.AuctionEvent) {
	if a.CurrentLeader == snap.TeamName || s.myBid[a.RoundId] > a.CurrentHighBid {
		return // we lead (or our newer bid has not reached the snapshot yet)
	}
	now := time.Now()
	left := a.EndsAtEpochMs - now.UnixMilli()
	if left > s.cfg.SnipeMs || left <= 0 || now.Before(s.nextBidAt) {
		return
	}
	maxBid := s.maxBid(snap, a)
	if maxBid <= a.CurrentHighBid {
		return
	}
	set := s.world.AuctionSettings
	cooldown := set.BidCooldownMs
	if cooldown <= 0 {
		cooldown = 500
	}
	step := a.CurrentHighBid / 10
	if step < 1 {
		step = 1
	}
	amount := a.CurrentHighBid + step
	if left <= cooldown+400 { // last realistic shot: a big jump, still capped by our ceiling
		jump := a.CurrentHighBid + a.CurrentHighBid*3/10 + step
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
	s.mu.Lock()
	w, bal := s.world, s.balance
	s.mu.Unlock()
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
		return 0
	}

	nTeams := 0
	for name := range w.TeamDisplayNames {
		if name != "Spectator" {
			nTeams++
		}
	}
	nStores := len(w.Stores)
	if nTeams == 0 || nStores == 0 {
		return 0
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

	cust := 0.0
	soloZones := 0
	for _, z := range a.ZoneNames {
		unseen := math.Max(0, avgMembers-1-float64(membersSeen[z]))
		rivals := float64(ownedSeen[z]) + unseen*fOwn
		if s.cfg.Style != "B" && seenStores < nStores/3 {
			rivals = float64(ownedSeen[z]) + unseen // winner's curse: pessimistic early
		}
		if rivals < 0.5 {
			soloZones++
		}
		cust += pop[z] / (1 + rivals)
	}
	avgCust := totalPop / ownable

	T := s.gameLength(0)
	D := int(math.Max(2, math.Floor(float64(T)*s.cfg.DurationFraction)))
	e := s.computeEcon(snap.Suppliers, D, T)
	units := func(c float64) float64 { return c * e.unitsPC }
	wc := func(c float64) float64 {
		return units(c) * e.cMin * float64(s.cfg.InitDuration) * 1.2
	}
	reserve := wc(cust) + float64(slotsLeft-1)*wc(avgCust)
	budget := float64(bal) - reserve
	if budget <= 0 {
		return 0
	}
	perSlot := budget / float64(slotsLeft)
	rel := cust / avgCust

	var q float64
	switch s.cfg.Style {
	case "A":
		switch {
		case rel >= 1.2:
			q = 1.6
		case rel >= 0.9:
			q = 0.8
		default:
			q = 0.3
		}
	case "B":
		q = 0.4 * rel
		if seenStores >= nStores/2 {
			q = rel
		}
		if len(a.ZoneNames) > 0 && soloZones == len(a.ZoneNames) {
			q *= 1.3
		}
	default: // C
		q = math.Max(0.4, math.Min(1.3, rel))
	}

	// Never finish the auction without a store.
	closed := len(snap.RoundWinners)
	remaining := nStores - closed
	full := 0
	for _, n := range wins {
		if n >= capStores {
			full++
		}
	}
	if wins[snap.TeamName] == 0 && remaining <= (nTeams-full)+1 {
		q = math.Max(q, 1.0)
	}

	bid := perSlot * q
	if slotsLeft > 1 {
		bid = math.Min(bid, budget*0.7)
	} else {
		bid = math.Min(bid, budget)
	}
	value := units(cust) * (e.pStar - e.cEff) * float64(T-2)
	bid = math.Min(bid, 0.5*value)
	out := int64(bid)
	if set.MaxBid > 0 && out > set.MaxBid {
		out = set.MaxBid
	}
	if out < set.MinBid {
		return 0
	}
	return out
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
	T := s.gameLength(s.maxDur)
	e := s.computeEcon(sups, s.maxDur, T)
	t := snap.Tick
	if snap.Balance > 0 {
		s.balance = snap.Balance
	}

	// Cancel first, so the order logic sees the real pipeline.
	cancelled := map[int64]bool{}
	for _, c := range snap.Contracts {
		submitted := c.EndTick - int64(c.DurationTicks)
		switch {
		case c.Status == "ACTIVE" && s.cfg.CancelAndRoll && c.DurationTicks >= 3 && t == c.EndTick-1 && c.EndTick <= T:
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

	ordered := map[int64]int{} // supplierId -> units ordered this tick
	cash := float64(s.balance)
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
			if s.cfg.CancelAndRoll && c.DurationTicks >= 3 && c.EndTick <= T {
				lastDelivery = c.EndTick - 1
			}
			if c.Status == "ACTIVE" && lastDelivery >= t+1 {
				del1 += c.QuantityPerTick
			}
			if (c.Status == "ACTIVE" || c.Status == "QUEUED") && lastDelivery >= t+2 {
				del2 += c.QuantityPerTick
			}
		}
		avail := inv + int(math.Min(float64(del1), float64(st.ShelfCapacity-inv)))

		// ---- price (doc 2.2, 2.7, 2.10, 2.11)
		p := e.pStar
		if s.cfg.Style == "C" && shared {
			p = e.pStar * (1 - s.cfg.Undercut)
		}
		forecast := maxDemand * math.Max(0, 1-p/e.R)
		var price int64
		switch {
		case avail == 0:
			price = 1_000_000 // nothing to sell: zero willing demand, no stockout penalty
		case t >= T-s.cfg.EndgameTicks:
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
		target := forecast + (0.5*forecast-invEnd)/3
		target = math.Max(0, math.Min(target, float64(st.ShelfCapacity)-invEnd))
		need := int(math.Round(target)) - del2
		if need < int(math.Max(3, 0.05*forecast)) {
			continue
		}
		dur := e.D
		if rem := int(T - t); dur > rem {
			dur = rem // near the end, end exactly at T
		}
		if dur < 3 {
			continue
		}
		for need > 0 {
			sp := cheapestFree(sups, ordered, minInt(need, s.cfg.ChunkQty))
			if sp == nil {
				break
			}
			qty := minInt(need, s.cfg.ChunkQty)
			free := sp.CapacityPerTick - sp.UsedCapacity - ordered[sp.Id]
			qty = minInt(qty, free)
			d := dur
			budget := cash * s.cfg.CashForStock
			if cost := float64(sp.PricePerUnit) * float64(qty) * float64(d); cost > budget {
				d = int(budget / (float64(sp.PricePerUnit) * float64(qty)))
				if d < 3 {
					qty = int(budget / (float64(sp.PricePerUnit) * 3))
					d = 3
				}
			}
			if qty <= 0 || d < 3 {
				break
			}
			req := client.ContractRequest{SupplierId: sp.Id, StoreId: st.StoreId, QuantityPerTick: qty, OfferedPrice: sp.PricePerUnit, DurationTicks: d}
			if err := s.client.SubmitContract(ctx, req); err != nil {
				slog.Warn("contracts: submit failed", "supplier", sp.Name, "qty", qty, "dur", d, "err", err)
				if m := durRe.FindStringSubmatch(err.Error()); m != nil {
					s.maxDur, _ = strconv.Atoi(m[1])
				}
				break
			}
			slog.Info("contracts: submitted", "store", st.StoreName, "supplier", sp.Name, "qty", qty, "dur", d, "price", sp.PricePerUnit)
			ordered[sp.Id] += qty
			cash -= float64(sp.PricePerUnit) * float64(qty) * float64(d)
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
		s.mu.Lock()
		w := s.world
		s.mu.Unlock()
		if w != nil {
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

func minInt(a, b int) int {
	if a < b {
		return a
	}
	return b
}
