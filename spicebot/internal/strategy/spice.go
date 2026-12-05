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

	mu                 sync.Mutex
	world              *client.WorldState
	balance            int64
	category           string
	tier               string
	maxDur             int   // D, probed during PLAYING (0 = unknown)
	lastTick           int64 // last PLAYING tick processed
	lastPrice          map[int64]int64
	nextBidAt          time.Time
	myBid              map[int64]int64 // roundId -> our last accepted bid (snapshots can be ~250 ms stale)
	roundMs            int64           // auction round length, learned from the longest time-left seen
	auc                aucState        // auction v2 state (auction.go)
	prof               *learn.Profiler
	pending            []sub             // submitted contracts not yet in the snapshot
	mult               map[int64]float64 // zone price reader: price multiplier per store
	prevRating         map[int64]float64
	est                *learn.DemandEstimator // learns the hidden demand constants live
	prevInv            map[int64]int
	prevDel1           map[int64]int
	prevTick           map[int64]int64
	priorD             float64 // demand constants we started with (flags)
	priorK             float64
	mem                map[string]learn.TeamProfile // profiles from earlier games
	market             learn.MarketMemory           // prices rivals paid in earlier games
	memSaved           bool
	rivals             learn.RivalSheet
	rivalVisChecked    bool
	rivalPricesVisible bool
	supplyPrevious     map[int64]int
	supplySubmitted    int
	premium            float64 // SupPremiumAdapt: current supplier premium (0 = not started)
	stuckEMA, subEMA   float64 // SupPremiumAdapt: smoothed stuck contracts and submissions per tick
	lastSubmitted      int
	posMode            int               // PosAdapt: -1 safe, 0 normal, +1 chase
	bufMult            map[int64]float64 // SupBufferAdapt: per store multiplier on TargetBuffer
	cashFrac           float64           // SupCashAdapt: current stock cash share (0 = not started)
	stuckAt            map[int64]int64   // SupStuckMemory: supplier -> last tick one of our contracts was stuck QUEUED there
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
	var market learn.MarketMemory
	if cfg.MemoryPath != "" {
		var err error
		if market, err = learn.LoadMarket(learn.MarketPath(cfg.MemoryPath)); err != nil {
			slog.Warn("memory: market load failed, starting fresh", "err", err)
			market = learn.MarketMemory{}
		}
	}
	s.OnBid = prof.Bid
	s.OnSeen = prof.Seen
	s.OnClosed = func(round int64, winner string) {
		prof.Closed(round, winner)
		slog.Info("auction: closed", "round", round, "winner", winner, "winnerStyle", prof.Label(winner, 0))
	}
	return &SpiceStrategy{cfg: cfg, client: c, state: s, balance: balance, lastPrice: map[int64]int64{}, myBid: map[int64]int64{}, lastTick: -1, prof: prof, mult: map[int64]float64{}, prevRating: map[int64]float64{},
		est: learn.NewDemandEstimator(20), prevInv: map[int64]int{}, prevDel1: map[int64]int{}, prevTick: map[int64]int64{}, mem: mem, market: market,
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
	freshSuppliers := err == nil && len(sups) != 0
	observedSuppliers := sups
	if err != nil {
		observedSuppliers = nil
	}
	if !freshSuppliers {
		sups = snap.Suppliers
	}
	if len(sups) == 0 {
		return
	}
	if s.cfg.P.SupQueueAware {
		sups = withQueued(sups)
	}
	rushing, observed := supplierRush(sups, s.supplyPrevious, s.cfg.P.SupRushThreshold)
	if freshSuppliers {
		s.supplyPrevious = observed
	}
	if s.cfg.P.SupRushThreshold > 0 {
		for _, c := range snap.Contracts {
			if c.Status == "QUEUED" {
				rushing[c.SupplierId] = true
			}
		}
	}
	if s.cfg.P.PrcRivalSheet {
		s.rivals.Observe(snap.Tick, snap.TeamName, snap.Zones, snap.Leaderboard, observedSuppliers)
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
	if t%10 == 0 {
		logStatus(snap, t, bal)
	}

	// Cancel first, so the order logic sees the real pipeline.
	cancelled := map[int64]bool{}
	stuckAfter, stuckLeft := int64(2), int64(2)
	if s.cfg.P.SupStuckAfter > 0 {
		// An unstarted contract that expires refunds nothing; a cancel refunds 80%.
		stuckAfter, stuckLeft = int64(s.cfg.P.SupStuckAfter), 1
	}
	for _, c := range snap.Contracts {
		submitted := c.EndTick - int64(c.DurationTicks)
		switch {
		case c.Status == "ACTIVE" && !rushing[c.SupplierId] && s.cfg.P.CancelAndRoll && c.DurationTicks >= 3 && t == c.EndTick-1 && c.EndTick <= T:
			cancelled[c.ContractId] = true // doc 2.1 cancel-and-roll
		case c.Status == "QUEUED" && t >= submitted+stuckAfter && c.EndTick-t > stuckLeft:
			cancelled[c.ContractId] = true // stuck in the queue: take 80% back
			if s.cfg.P.SupStuckMemory > 0 {
				if s.stuckAt == nil {
					s.stuckAt = map[int64]int64{}
				}
				s.stuckAt[c.SupplierId] = t
				slog.Info("contracts: stuck in queue", "supplier", c.SupplierId, "contract", c.ContractId, "qty", c.QuantityPerTick, "price", c.OfferedPrice)
			}
		}
	}
	if s.cfg.P.SupPremiumAdapt && s.cfg.P.SupRushPremium > 0 {
		stuck := 0
		for _, c := range snap.Contracts {
			if cancelled[c.ContractId] && c.Status == "QUEUED" {
				stuck++
			}
		}
		s.stuckEMA = 0.8*s.stuckEMA + 0.2*float64(stuck)
		s.subEMA = 0.8*s.subEMA + 0.2*float64(s.supplySubmitted-s.lastSubmitted)
		s.lastSubmitted = s.supplySubmitted
		old := s.premium
		s.premium = adaptPremium(s.premium, s.stuckEMA, s.subEMA, s.cfg.P.SupRushPremium, s.cfg.P.SupPremiumMax)
		if t%10 == 0 || math.Abs(s.premium-old) > 0.05 {
			slog.Info("contracts: premium", "premium", s.premium, "stuckRate", stuckRate(s.stuckEMA, s.subEMA))
		}
	}
	for sid := range recentlyStuck(s.stuckAt, t, s.cfg.P.SupStuckMemory) {
		rushing[sid] = true
	}
	if s.cfg.P.SupOverflowCancel > 0 {
		for _, st := range snap.MyStores {
			inv := 0
			for _, it := range st.Inventory {
				inv += it.Quantity
			}
			if id, ok := overflowVictim(snap.Contracts, st.StoreId, inv, st.ShelfCapacity, s.cfg.P.SupOverflowCancel, t, cancelled); ok {
				cancelled[id] = true
				slog.Info("contracts: overflow cancel", "store", st.StoreName, "contract", id, "inv", inv, "shelf", st.ShelfCapacity)
			}
		}
	}
	for id := range cancelled {
		if err := s.client.CancelContract(ctx, id); err != nil {
			slog.Warn("contracts: cancel failed", "id", id, "err", err)
			delete(cancelled, id)
		}
	}
	if freshSuppliers && s.cfg.P.SupCreditCancelled {
		sups = releasedCapacity(sups, snap.Contracts, cancelled)
	}

	s.pending = unseen(s.pending, snap.Contracts, t)
	queuedAt := map[int64]bool{} // suppliers where one of our contracts is stuck QUEUED (a hoarder or a rush)
	live := len(s.pending)
	for _, c := range snap.Contracts {
		if !cancelled[c.ContractId] && (c.Status == "ACTIVE" || c.Status == "QUEUED") {
			live++
		}
		if c.Status == "QUEUED" && !cancelled[c.ContractId] {
			queuedAt[c.SupplierId] = true
		}
	}
	if s.cfg.P.PosAdapt {
		m := standingMode(snap.Leaderboard, snap.TeamName, t, T)
		if m != s.posMode {
			slog.Info("standing: mode", "mode", m, "tick", t)
		}
		s.posMode = m
	}
	premium := s.cfg.P.SupRushPremium
	if s.cfg.P.SupPremiumAdapt && s.premium > 0 {
		premium = s.premium
	}
	supply := supplyTick{
		cash: float64(bal), budget: float64(bal) * s.stockShare(), storesLeft: len(snap.MyStores),
		ordered: map[int64]int{}, queuedAt: queuedAt,
		rushing: rushing, cancelled: cancelled,
		premium:      premium,
		allContested: s.cfg.P.SupPremiumAdapt && stuckRate(s.stuckEMA, s.subEMA) > 0.15,
		slots:        contractSlots(s.cfg.P.SupContractBudget, s.supplySubmitted, live, T-t),
	}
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
			if !rushing[c.SupplierId] && s.cfg.P.CancelAndRoll && c.DurationTicks >= 3 && c.EndTick <= T {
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

		k := storeTick{snap: snap, st: st, e: e, T: T, t: t, inv: inv, del1: del1, del2: del2, avail: avail, maxDemand: maxDemand, shared: shared}
		forecast := s.priceStore(ctx, k, sups)
		s.orderStock(ctx, k, forecast, sups, &supply, s.client.SubmitContract)
	}
	if s.cfg.P.SupCashAdapt {
		old := s.stockShare()
		s.cashFrac = adaptCashShare(old, s.cfg.P.CashForStock, supply.stockout && supply.budgetLimited)
		if s.cashFrac != old && t%10 == 0 {
			slog.Info("contracts: cash share", "share", s.cashFrac)
		}
	}
}

// stockShare: fraction of cash one tick of ordering may prepay (CashForStock, or adapted).
func (s *SpiceStrategy) stockShare() float64 {
	if s.cfg.P.SupCashAdapt && s.cashFrac > 0 {
		return s.cashFrac
	}
	return s.cfg.P.CashForStock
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

func minInt(a, b int) int {
	if a < b {
		return a
	}
	return b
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

// saveMemory stores this game's auction profiles once, when trading starts
// (the auction is over, so they are final), merged with earlier games.
func (s *SpiceStrategy) saveMemory(snap game.Snapshot) {
	w := s.getWorld()
	if s.memSaved || s.cfg.MemoryPath == "" || w == nil {
		return
	}
	s.memSaved = true
	if !sawAuction(len(snap.RoundWinners), len(w.Stores)) {
		// Restarted after (most of) the auction: we saw too little to learn from,
		// and saving would count this game twice. Keep the file as it is.
		slog.Info("memory: not saved, auction mostly missed (restart)", "closedSeen", len(snap.RoundWinners), "stores", len(w.Stores))
		return
	}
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
	if rate, n := marketRate(snap.RoundPrices, snap.RoundWinners, s.auc.rels(), snap.TeamName); n > 0 && s.auc.startBal > 0 {
		m := learn.MergeMarket(s.market, rate/float64(s.auc.startBal), n)
		if err := learn.SaveMarket(learn.MarketPath(s.cfg.MemoryPath), m); err != nil {
			slog.Warn("memory: market save failed", "err", err)
		} else {
			slog.Info("memory: market saved", "rateFrac", m.RateFrac, "games", m.Games)
		}
	}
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

// sawAuction: this process saw at least half of the auction rounds close.
func sawAuction(closedSeen, nStores int) bool {
	return nStores > 0 && 2*closedSeen >= nStores
}

// logStatus is a periodic money/stock line for post-game analysis (tools/analyze, reports).
func logStatus(snap game.Snapshot, t, bal int64) {
	inv, used, shelf := 0, 0, 0
	for _, st := range snap.MyStores {
		shelf += st.ShelfCapacity
		used += st.UsedShelfSpace
		for _, it := range st.Inventory {
			inv += it.Quantity
		}
	}
	active, queued, perTick := 0, 0, 0
	for _, c := range snap.Contracts {
		switch c.Status {
		case "ACTIVE":
			active++
			perTick += c.QuantityPerTick
		case "QUEUED":
			queued++
		}
	}
	slog.Info("status", "tick", t, "balance", bal, "inv", inv, "shelfUsed", used, "shelf", shelf,
		"active", active, "queued", queued, "inflowPerTick", perTick)
}
