// Package params holds every tunable decision constant of spicebot.
// All fields are ratios, behaviour switches or timing choices, never map facts:
// map values (stores, zones, prices, populations) are always read from the API.
package params

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"log/slog"
	"math"
	"os"
)

// Params are the tunable knobs. Default() reproduces the original spicebot behaviour.
type Params struct {
	// Auction bidding
	BidStep            float64 // raise over the high bid, as a fraction of it
	LastShotJump       float64 // extra raise on the last realistic shot, as a fraction of the high bid
	LastShotMarginMs   int64   // "last shot" = msLeft <= cooldown + this
	SnipeFrac          float64 // start bidding in the last fraction of a round (scales with round length)
	BudgetCap          float64 // max fraction of the free budget one store may take while 2+ slots remain
	ValueCap           float64 // max fraction of a store's estimated profit we pay for it
	ReserveSafety      float64 // multiplier on the cash kept back to stock our stores
	EarlyPessimismFrac float64 // before this fraction of stores is seen, assume every unseen store has a rival
	BidAggression      float64 // global multiplier on the per-slot bid
	SharkAvoid         float64 // bid multiplier on top stores while a shark is still bidding
	Picky              float64 // bid multiplier on below-average stores while rounds are plentiful
	ProfileWindow      int     // opponent labels use each team's last N rounds

	// Style multipliers (A blue chip, B monopolist, C rating climber)
	AHighRel, AMidRel float64 // relative-customer thresholds for A
	AHigh, AMid, ALow float64 // A multipliers above/between/below the thresholds
	BEarly            float64 // B multiplier (times rel) before BLateFrac of the stores are seen
	BLateFrac         float64
	BSolo             float64 // B bonus where we would be the only seller
	CMin, CMax        float64 // C clamps rel to [CMin, CMax]

	// Trading
	Undercut        float64 // C: fraction under the profit price in shared zones
	TargetBuffer    float64 // target stock = forecast + (TargetBuffer*forecast - inv)/TargetSmoothing
	TargetSmoothing float64
	MinOrderFrac    float64 // skip orders smaller than this fraction of the forecast
	CashForStock    float64 // max fraction of cash one tick of ordering may prepay
	InitDuration    int     // contract length used to size the cash reserve during the auction
	EndgameTicks    int64   // last N ticks use clear-out pricing
	ChunkQty        int     // max units per tick in one contract
	CancelAndRoll   bool    // cancel ACTIVE contracts right after their second-to-last delivery
	QueueOverbid    float64 // offer this fraction over list when the supplier is full (0 = never)
	PriceAtCost     bool    // sparring "warrior": sell just above our effective unit cost
	PriceStep       float64 // shared zones: lower/raise our price by this fraction when our rating falls/rises
	MinPriceMult    float64 // never price below this fraction of the profit price...
	MinMargin       float64 // ...nor below effective unit cost × (1 + MinMargin)
	LearnDemand     bool    // adopt live estimates of the hidden demand constants
	LearnRate       float64 // how fast an estimate replaces the current value (0..1)

	// Auction v2 (2026-12-05 design). Defaults keep the original behaviour.
	AucPollMs          int64   // auction loop period in ms (0 = 100)
	AucTiming          bool    // RTT-aware final shot; skip bids whose cooldown would block it
	AucFinalMs         int64   // final shot when msLeft <= max(AucFinalMs, 2*RTT) (AucTiming)
	AucShrink          float64 // pull the relative store score toward 1: rel = 1 + AucShrink*(rel-1) (1 = off)
	AucDNQFrac         float64 // no store after this fraction of rounds: raise the cap (0 = off)
	AucDNQRamp         float64 // extra cap multiplier reached when all rounds are gone (AucDNQFrac)
	AucMarket          bool    // cap bids at what rivals paid so far for similar stores (contrarian)
	AucMarketMult      float64 // cap = AucMarketMult * market price per unit of relative score * rel
	AucMarketMin       int     // closed rounds with a price needed before the market cap applies
	AucRivalBudget     bool    // never bid more than richest rival that can still win + 1 (GET /leaderboard)
	AucTwoPhase        bool    // first store: only top stores at full price; second store: cheap until late
	AucTopFrac         float64 // phase 1: "top" = this best fraction of the map's stores (static score)
	AucOffTop          float64 // phase 1: bid multiplier on stores outside the top (0 = skip them)
	AucSecondMult      float64 // phase 2: bid multiplier on the second store before AucSecondLate
	AucSecondLate      float64 // phase 2: after this fraction of rounds, bid the second store normally
	AucMarketMemory    bool    // seed the market cap with prices paid in earlier games (--memory)
	SupCreditCancelled bool
	SupSplitOrders     bool
	SupContractBudget  float64 // fraction of documented contract limits to use; zero disables
	SupRushThreshold   float64 // increase in supplier utilization that signals a rush; zero disables
	SupRushPremium     float64 // maximum fraction over list to offer when supply is contested
	SupQuietDuration   float64 // fraction of the allowed duration to use without a rush; zero disables
	SupProtectShelf    bool    // reserve space for deliveries even if sales stop
	SupTickBudget      bool    // one stock budget per tick (cash*CashForStock), shared across stores
	SupOverflowCancel  float64 // shelf fill ratio at which we cancel the longest active contract of that store (0 = off)
	SupStuckMemory     int     // ticks to remember a supplier where our contract got stuck QUEUED; it counts as contested (0 = off)
	SupStuckAfter      int     // cancel a contract still QUEUED this many ticks after submit (0 = 2, the old rule)
	SupEffectivePick   bool    // pick the supplier with the lowest price we would really offer (list, or list+premium where contested)
	SupQueueAware      bool    // count a supplier's queuedQuantity (if the server exposes it) as used capacity
	SupFreeShare       float64 // take at most this share of a supplier's free capacity per order, so it fits even if rivals take some (0 = off)
	AucKeepWon         bool    // auction reserve also keeps first-stock cash for stores we already won
	AucReserveDurFrac  float64 // reserve sized for max(InitDuration, this fraction of max contract duration D) ticks (0 = off)
	SupBufferAdapt     bool    // thermostat per store: empty shelf -> TargetBuffer x1.15, shelf 80% full -> x0.85 (bounds 0.5x..2.5x)
	SupCashAdapt       bool    // thermostat: raise the stock cash share while cash blocks orders for empty shelves, drift back otherwise
	AucReactive        bool    // react to how rivals bid: hot market (they overpay) -> let them have top stores, buy cheaper ones; cold market -> grab top stores
	PosAdapt           bool    // leaderboard dial: outside the top 3 and far behind -> chase (cheaper price, more stock); safely top 3 -> safe (less stock)
	PosChaseCut        float64 // chase mode: price cut fraction (0 = 0.04)
	SupPremiumAdapt    bool    // thermostat: raise SupRushPremium while our orders get stuck in queues, lower it when they don't
	SupPremiumMax      float64 // upper bound for the adapted premium (0 = 0.5)

	// Pricing (Ana)
	PrcDamped            bool
	PrcScaleUndercut     bool
	PrcSolo              bool
	PrcRivalSheet        bool
	PrcNoiseRatio        float64 // minimum relative rating movement
	PrcStepScale         float64
	PrcHighRatingRatio   float64 // fraction of maximum rating
	PrcLateFraction      float64 // remaining fraction at which downward reactions stop
	SupContestedDuration float64 // fraction of normal duration to prepay at contested suppliers (0 = off)
}

// Default returns the original spicebot constants.
func Default() Params {
	return Params{
		BidStep: 0.10, LastShotJump: 0.30, LastShotMarginMs: 400, SnipeFrac: 0.5,
		BudgetCap: 0.70, ValueCap: 0.50, ReserveSafety: 1.2, EarlyPessimismFrac: 1.0 / 3, BidAggression: 1,
		SharkAvoid: 0.6, Picky: 0.7, ProfileWindow: 5,
		AHighRel: 1.2, AMidRel: 0.9, AHigh: 1.6, AMid: 0.8, ALow: 0.3,
		BEarly: 0.4, BLateFrac: 0.5, BSolo: 1.3, CMin: 0.4, CMax: 1.3,
		Undercut: 0.05, TargetBuffer: 0.5, TargetSmoothing: 3, MinOrderFrac: 0.05,
		CashForStock: 0.6, InitDuration: 5, EndgameTicks: 3, ChunkQty: 50, CancelAndRoll: true,
		PrcNoiseRatio: .005, PrcStepScale: .5, PrcHighRatingRatio: .9, PrcLateFraction: .1,
		PriceStep: 0.03, MinPriceMult: 0.3, MinMargin: 0.05, LearnDemand: true, LearnRate: 0.2,
		AucFinalMs: 250, AucShrink: 1, AucDNQRamp: 1, AucMarketMult: 1.3, AucMarketMin: 3,
		AucTopFrac: 0.3, AucOffTop: 0.3, AucSecondMult: 0.5, AucSecondLate: 0.7,
	}
}

// Load starts from Default and overlays the JSON file; unknown keys are an error.
// Out-of-range values are clamped to sane bounds with a warning log.
func Load(path string) (Params, error) {
	p := Default()
	b, err := os.ReadFile(path)
	if err != nil {
		return p, err
	}
	dec := json.NewDecoder(bytes.NewReader(b))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&p); err != nil {
		return Default(), fmt.Errorf("params %s: %w", path, err)
	}
	clampLoadedParams(path, &p)
	return p, nil
}

func clampLoadedParams(path string, p *Params) {
	def := Default()
	clampF := func(name string, v *float64, lo, hi, fallback float64) {
		orig := *v
		if math.IsNaN(orig) || math.IsInf(orig, 0) {
			*v = fallback
			slog.Warn("params: clamped non-finite value", "file", path, "field", name, "got", orig, "clamped", *v)
			return
		}
		if orig < lo {
			*v = lo
			slog.Warn("params: clamped out-of-range value", "file", path, "field", name, "got", orig, "clamped", *v)
		} else if orig > hi {
			*v = hi
			slog.Warn("params: clamped out-of-range value", "file", path, "field", name, "got", orig, "clamped", *v)
		}
	}
	clampI := func(name string, v *int, lo, hi int) {
		orig := *v
		if orig < lo {
			*v = lo
			slog.Warn("params: clamped out-of-range value", "file", path, "field", name, "got", orig, "clamped", *v)
		} else if orig > hi {
			*v = hi
			slog.Warn("params: clamped out-of-range value", "file", path, "field", name, "got", orig, "clamped", *v)
		}
	}
	clampI64 := func(name string, v *int64, lo, hi int64) {
		orig := *v
		if orig < lo {
			*v = lo
			slog.Warn("params: clamped out-of-range value", "file", path, "field", name, "got", orig, "clamped", *v)
		} else if orig > hi {
			*v = hi
			slog.Warn("params: clamped out-of-range value", "file", path, "field", name, "got", orig, "clamped", *v)
		}
	}

	// Supply strategy
	clampF("SupContractBudget", &p.SupContractBudget, 0, 1, def.SupContractBudget)
	clampF("SupRushThreshold", &p.SupRushThreshold, 0, 1, def.SupRushThreshold)
	clampF("SupRushPremium", &p.SupRushPremium, 0, 1, def.SupRushPremium)
	clampF("SupQuietDuration", &p.SupQuietDuration, 0, 1, def.SupQuietDuration)
	clampF("SupContestedDuration", &p.SupContestedDuration, 0, 1, def.SupContestedDuration)
	clampF("SupOverflowCancel", &p.SupOverflowCancel, 0, 1, def.SupOverflowCancel)
	p.SupStuckMemory = max(0, p.SupStuckMemory)
	p.SupStuckAfter = max(0, p.SupStuckAfter)
	clampF("SupPremiumMax", &p.SupPremiumMax, 0, 1, def.SupPremiumMax)
	clampF("PosChaseCut", &p.PosChaseCut, 0, 0.3, def.PosChaseCut)
	clampF("SupFreeShare", &p.SupFreeShare, 0, 1, def.SupFreeShare)
	clampF("AucReserveDurFrac", &p.AucReserveDurFrac, 0, 1, def.AucReserveDurFrac)

	// Auction bidding
	clampF("BidStep", &p.BidStep, 0.01, 1.0, def.BidStep)
	clampF("LastShotJump", &p.LastShotJump, 0.0, 2.0, def.LastShotJump)
	clampI64("LastShotMarginMs", &p.LastShotMarginMs, 0, 5000)
	clampF("SnipeFrac", &p.SnipeFrac, 0.0, 1.0, def.SnipeFrac)
	clampF("BudgetCap", &p.BudgetCap, 0.05, 1.0, def.BudgetCap)
	clampF("ValueCap", &p.ValueCap, 0.05, 2.0, def.ValueCap)
	clampF("ReserveSafety", &p.ReserveSafety, 0.5, 5.0, def.ReserveSafety)
	clampF("EarlyPessimismFrac", &p.EarlyPessimismFrac, 0.0, 1.0, def.EarlyPessimismFrac)
	clampF("BidAggression", &p.BidAggression, 0.1, 3.0, def.BidAggression)
	clampF("SharkAvoid", &p.SharkAvoid, 0.1, 1.5, def.SharkAvoid)
	clampF("Picky", &p.Picky, 0.1, 1.5, def.Picky)
	clampI("ProfileWindow", &p.ProfileWindow, 1, 50)

	// Style multipliers
	clampF("AHighRel", &p.AHighRel, 0.5, 3.0, def.AHighRel)
	clampF("AMidRel", &p.AMidRel, 0.2, 2.5, def.AMidRel)
	if p.AMidRel > p.AHighRel {
		orig := p.AMidRel
		p.AMidRel = p.AHighRel
		slog.Warn("params: clamped AMidRel to AHighRel", "file", path, "got", orig, "clamped", p.AMidRel)
	}
	clampF("AHigh", &p.AHigh, 0.2, 3.0, def.AHigh)
	clampF("AMid", &p.AMid, 0.1, 2.5, def.AMid)
	clampF("ALow", &p.ALow, 0.05, 2.0, def.ALow)
	clampF("BEarly", &p.BEarly, 0.05, 2.0, def.BEarly)
	clampF("BLateFrac", &p.BLateFrac, 0.0, 1.0, def.BLateFrac)
	clampF("BSolo", &p.BSolo, 0.5, 3.0, def.BSolo)
	clampF("CMin", &p.CMin, 0.1, 2.0, def.CMin)
	clampF("CMax", &p.CMax, 0.2, 3.0, def.CMax)
	if p.CMin > p.CMax {
		orig := p.CMin
		p.CMin = p.CMax
		slog.Warn("params: clamped CMin to CMax", "file", path, "got", orig, "clamped", p.CMin)
	}

	// Trading
	clampF("Undercut", &p.Undercut, 0.0, 0.5, def.Undercut)
	clampF("TargetBuffer", &p.TargetBuffer, 0.0, 5.0, def.TargetBuffer)
	clampF("TargetSmoothing", &p.TargetSmoothing, 1.0, 20.0, def.TargetSmoothing)
	clampF("MinOrderFrac", &p.MinOrderFrac, 0.0, 0.5, def.MinOrderFrac)
	clampF("CashForStock", &p.CashForStock, 0.05, 1.0, def.CashForStock)
	clampI("InitDuration", &p.InitDuration, 2, 50)
	clampI64("EndgameTicks", &p.EndgameTicks, 0, 50)
	clampI("ChunkQty", &p.ChunkQty, 1, 2000)
	clampF("QueueOverbid", &p.QueueOverbid, 0.0, 0.5, def.QueueOverbid)
	if p.PriceAtCost {
		p.PriceAtCost = false
		slog.Warn("params: clamped PriceAtCost to false (reserved for --persona warrior)", "file", path)
	}
	clampF("PrcNoiseRatio", &p.PrcNoiseRatio, 0, 1, def.PrcNoiseRatio)
	clampF("PrcStepScale", &p.PrcStepScale, 0, 1, def.PrcStepScale)
	clampF("PrcHighRatingRatio", &p.PrcHighRatingRatio, 0, 1, def.PrcHighRatingRatio)
	clampF("PrcLateFraction", &p.PrcLateFraction, 0, 1, def.PrcLateFraction)
	clampF("PriceStep", &p.PriceStep, 0.0, 0.25, def.PriceStep)
	clampF("MinPriceMult", &p.MinPriceMult, 0.10, 1.0, def.MinPriceMult)
	clampF("MinMargin", &p.MinMargin, 0.01, 2.0, def.MinMargin)
	clampF("LearnRate", &p.LearnRate, 0.0, 1.0, def.LearnRate)
	clampI64("AucPollMs", &p.AucPollMs, 0, 1000)
	clampI64("AucFinalMs", &p.AucFinalMs, 50, 3000)
	clampF("AucShrink", &p.AucShrink, 0.0, 1.0, def.AucShrink)
	clampF("AucDNQFrac", &p.AucDNQFrac, 0.0, 1.0, def.AucDNQFrac)
	clampF("AucDNQRamp", &p.AucDNQRamp, 0.0, 5.0, def.AucDNQRamp)
	clampF("AucMarketMult", &p.AucMarketMult, 0.5, 5.0, def.AucMarketMult)
	clampI("AucMarketMin", &p.AucMarketMin, 1, 40)
	clampF("AucTopFrac", &p.AucTopFrac, 0.0, 1.0, def.AucTopFrac)
	clampF("AucOffTop", &p.AucOffTop, 0.0, 1.0, def.AucOffTop)
	clampF("AucSecondMult", &p.AucSecondMult, 0.0, 1.0, def.AucSecondMult)
	clampF("AucSecondLate", &p.AucSecondLate, 0.0, 1.0, def.AucSecondLate)
}

// Hash is a short fingerprint for logs and result tables.
func (p Params) Hash() string {
	b, _ := json.Marshal(p)
	sum := sha256.Sum256(b)
	return hex.EncodeToString(sum[:4])
}
