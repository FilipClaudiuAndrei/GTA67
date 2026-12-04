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
		PriceStep: 0.03, MinPriceMult: 0.3, MinMargin: 0.05, LearnDemand: true, LearnRate: 0.2,
	}
}

// Load starts from Default and overlays the JSON file; unknown keys are an error.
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
	return p, nil
}

// Hash is a short fingerprint for logs and result tables.
func (p Params) Hash() string {
	b, _ := json.Marshal(p)
	sum := sha256.Sum256(b)
	return hex.EncodeToString(sum[:4])
}
