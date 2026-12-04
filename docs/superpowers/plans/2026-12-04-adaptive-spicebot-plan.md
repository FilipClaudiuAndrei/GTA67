# Adaptive Spicebot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Spice Rush bot that tunes itself offline against sparring opponents and adapts live to the map, the hidden server constants and the opponents it meets.

**Architecture:** Every decision in spicebot reads from one `Params` struct (loadable from JSON). Sparring opponents are spicebot "personas" (Params presets plus a few behaviour hooks), so one binary plays every seat. Antigravity's Python harness (`tools/`) runs batches on parallel local servers and tunes Params. A `learn` package adds live estimation of hidden constants, opponent profiling and store selection, plus memory between games.

**Tech Stack:** Go 1.22 standard library only (spicebot). Python 3 standard library only (tools). Local game server (Spring Boot, H2 in-memory, `local` profile).

**Spec:** `design/sparring-scenarios.md` (archetypes, scenarios S1 to S10, mechanics M1 to M8) and the thread discussion of 2026-12-04 (three learning levels: hidden constants, opponents, offline tuning).

## Global Constraints

- Nothing about the map is hardcoded. Every number comes from the API at runtime. Params are ratios or behaviour switches, never map values.
- Competition: sequential auction, about 500 ticks, 3 games on different maps.
- Never push. Local commits only, on branch `spicebot-local`.
- Ownership: Claude edits `spicebot/` only. Antigravity edits `tools/` and `design/` section 7 only.
- Server limit: `tickIntervalMs` ≥ 500.
- No new dependencies (Go stdlib; Python stdlib).
- Default Params must reproduce today's spicebot behaviour exactly (no silent strategy change).

## Review Focus

1. A competition run must never start with a sparring persona by accident. Expected: `--persona` defaults to none and the bot logs the active persona and params hash at startup.
2. A map with one supplier, one zone or a zone with population 0. Expected: no division by zero, no panic (tests in Tasks 1 and 8).
3. The bot wins 0 stores in the auction. Expected: the store selector forces bids in the last rounds that can still be won (test in Task 10).
4. Server answers 429 or the event stream drops mid-game. Expected: back off and continue; the estimators keep their state (test in Task 8: the estimator ignores ticks with missing data).
5. A memory file from another game with different team names. Expected: unknown teams ignored, no crash (test in Task 12).

## File Map

| File | Owner | Responsibility |
|------|-------|----------------|
| `spicebot/internal/params/params.go` | Claude | `Params` struct, `Default()`, `Load(path)`, `Hash()` |
| `spicebot/internal/persona/persona.go` | Claude | `Apply(name, *Params) error`: sparring presets |
| `spicebot/internal/strategy/spice.go` | Claude | reads Params instead of literals; persona hooks |
| `spicebot/internal/learn/estimator.go` | Claude | online fit of demand constants |
| `spicebot/internal/learn/profiler.go` | Claude | per-team auction profile and label |
| `spicebot/internal/learn/selector.go` | Claude | which store rounds to bid and how much |
| `spicebot/internal/learn/market.go` | Claude | price-war / monopoly detection per zone |
| `spicebot/internal/learn/memory.go` | Claude | save/load team profiles between games |
| `spicebot/scripts/run-local-game.sh` | Claude | accept persona seat names |
| `tools/tournament.py` | Antigravity | per-seat persona/params, parallel servers |
| `tools/tune.py` | Antigravity | search over Params, writes best JSON |

---

## Phase 1: Tunable bot and sparring personas (Claude, about 4 h)

### Task 1: Params struct

**Files:** Create `spicebot/internal/params/params.go`, `params_test.go`. Modify `spicebot/cmd/bot/main.go` (new flags `--params`, `--persona`), `spicebot/internal/strategy/spice.go` (replace literals).

**Interfaces:**
- Produces: `type Params struct` with JSON tags; `func Default() Params`; `func Load(path string) (Params, error)` (starts from Default, overlays JSON, rejects unknown keys); `func (p Params) Hash() string` (8 hex chars).
- Fields (defaults = current literals): `BidStep 0.10`, `LastShotJump 0.30`, `BudgetCap 0.70`, `ValueCap 0.50`, `SnipeFrac` (snipe window as a fraction of round duration, default = 2000 ms / round duration at runtime, so store the existing `SnipeMs` too), `StyleMultA/B/C` (existing multipliers), `TargetBuffer 0.5`, `TargetSmoothing 3`, `Undercut 0.05`, `CashForStock 0.6`, `InitDuration 5`, `EndgameTicks 3`, `QueueOverbid 0.0`, `EarlySkipFrac 0.0`, `BidAggression 1.0`.

- [ ] Step 1: Write `TestDefaultMatchesLegacy` (asserts each default above), `TestLoadOverlay` (JSON `{"BidStep":0.2}` changes only BidStep), `TestLoadRejectsUnknownKey`, `TestHashStable`.
- [ ] Step 2: `go test ./internal/params/` fails (package missing).
- [ ] Step 3: Implement; use `json.Decoder.DisallowUnknownFields`.
- [ ] Step 4: Replace every literal in spice.go with a Params field; existing flags still work and override Params.
- [ ] Step 5: `go vet ./... && go test ./...` pass; a 60-tick local game with default params scores within the usual spread of before (compare against `logs/` baseline).
- [ ] Step 6: Commit `spicebot: move strategy constants into Params`.

### Task 2: Supplier queue jump (M6)

**Files:** Modify `spice.go`; Create `spicebot/internal/strategy/offer_test.go`.

**Interfaces:** Produces `func offerPrice(list int64, supplierFull bool, queuedBefore bool, p params.Params) int64`.

- [ ] Step 1: Tests: free supplier → list; full supplier with `QueueOverbid 0.05` → `ceil(list*1.05)`; `QueueOverbid 0` → list; never below list.
- [ ] Step 2: Fails. Step 3: implement and use it in contract creation (supplier full = `usedCapacity+qty > capacity`, or our previous contract there is QUEUED).
- [ ] Step 4: Tests pass. Step 5: Commit.

### Task 3: Sparring personas

**Files:** Create `spicebot/internal/persona/persona.go`, `persona_test.go`. Modify `spice.go` (hooks).

**Interfaces:**
- Consumes: `params.Params`.
- Produces: `func Apply(name string, p *params.Params) error`; `func Names() []string`; new Params flags used only by personas: `BidEarly bool`, `PreferSameZone bool`, `MaxStoresWanted int` (0 = auction max), `PriceAtCostFloor bool`, `PriceNearReservation bool`, `HoardCapacity bool`, `FollowZoneAvg bool`, `EndgameDump bool`, `StockCoverage float` (1 = normal).
- Personas (spec section 3): `shark` (BidEarly, BidAggression 2, ValueCap 1.0), `sniper` (SnipeMs = cooldown+300 at runtime, LastShotJump 0.6), `value` (EarlySkipFrac 0.6), `blocker` (PreferSameZone), `passive` (MaxStoresWanted 1, BidAggression 0.2), `warrior` (PriceAtCostFloor), `gouger` (PriceNearReservation), `hoarder` (HoardCapacity: max qty, max duration at the cheapest supplier), `lean` (StockCoverage 0.5), `follower` (FollowZoneAvg), `dumper` (EndgameDump, EndgameTicks ×3).

- [ ] Step 1: Tests: `Apply("shark")` sets BidEarly and BidAggression 2; every name in `Names()` applies without error; `Apply("nope")` errors; `Apply("")` leaves Default unchanged.
- [ ] Step 2: Fails. Step 3: implement presets and the hooks in spice.go (each hook is one `if p.X` branch at the decision point it changes).
- [ ] Step 4: Tests pass; startup log prints `persona` and `params` hash (Review Focus 1).
- [ ] Step 5: Commit.

### Task 4: Persona seats in the local script

**Files:** Modify `spicebot/scripts/run-local-game.sh`, `spicebot/README.md`.

- [ ] Step 1: Seat tokens: `A|B|C|naive` as today; any persona name → `--strategy C --persona <name>`; `X=path.json` → `--params path.json`.
- [ ] Step 2: Verify: `TICKS=60 scripts/run-local-game.sh C shark sniper hoarder warrior` finishes and prints a leaderboard with persona labels.
- [ ] Step 3: Commit.

## Phase 2: Batch runs and tuning (Antigravity, about 4 h)

### Task 5: Per-seat personas and params in the harness

**Files:** Modify `tools/tournament.py`, `tools/README.md`.

**Interfaces:** Consumes the spicebot flags `--persona`, `--params`. Produces lineup tokens `spicebot:C`, `spicebot:persona=shark`, `spicebot:params=path.json`; `scores.csv` gains columns `persona`, `params_hash`.

- [ ] Steps: test that `parse_lineup` handles the three token forms; run `--lineup spicebot:C,spicebot:persona=shark,...` for 1 game at 60 ticks; commit.

### Task 6: Parallel local servers

**Files:** Modify `tools/tournament.py`.

**Interfaces:** `--servers N` starts N servers on ports 8080..8080+N−1 (`--server.port`), each with its own in-memory H2; games are spread across them.

- [ ] Steps: run 4 games with `--servers 4` at 60 ticks; check the 4 games overlapped in time and all scored; report games/hour at 500 ticks on Ancusi's machine; commit.

### Task 7: Tuner

**Files:** Create `tools/tune.py`.

**Interfaces:** `python3 tools/tune.py --space tools/space.json --scenarios S1,S4,S8 --budget-games 200 --out tools/results/tune-<id>/best.json`. Space file lists Params fields with min/max. Objective: mean rank of the tuned seat across the scenarios, seats rotated, ties broken by mean score. Method: random search for the first third of the budget, then successive halving on the top configurations.

- [ ] Steps: dry-run test with a fake objective that the tuner finds the known optimum of a quadratic; real run with budget 20 at 100 ticks; commit.

## Phase 3: Live learning (Claude, about 7 h)

### Task 8: Demand-constant estimator

**Files:** Create `spicebot/internal/learn/estimator.go`, `estimator_test.go`.

**Interfaces:** `type DemandEstimator`; `func (e *DemandEstimator) Observe(price, wholesale float64, customers int, sold int, stockedOut bool)`; `func (e *DemandEstimator) Estimate() (d, k float64, ok bool)`. Model (M3): when not stocked out, `sold/customers = d − (d/(k·W))·price`; least squares over observations; `ok` only with ≥ 8 observations and price variance > 0.

- [ ] Tests: synthetic data with d = 1.5, k = 3 plus noise recovers both within 5%; stocked-out ticks are ignored; customers = 0 ignored; fewer than 8 points → `ok=false`.
- [ ] Implement; wire into spice.go: when `ok`, replace the `--elasticity-k` and `--demand-per-customer` values; add a small price probe (±`ProbeFrac`, new Param, default 0.03) every few ticks so the fit has price variance.
- [ ] Commit.

### Task 9: Opponent profiler

**Files:** Create `spicebot/internal/learn/profiler.go`, `profiler_test.go`.

**Interfaces:** `type BidObs struct{ Team string; Round int; Amount, PrevHigh int64; MsLeft int64; RoundMs int64 }`; `type Profile struct{ Bids, RoundsActive, StoresWon int; MeanJump, EarlyFrac, LateFrac float64; MaxPaidVsValue float64; Label string }`; `func (p *Profiler) Observe(b BidObs)`; `func (p *Profiler) RoundClosed(round int, winner string, price int64, storeValue float64)`; `func (p *Profiler) Get(team string) Profile`. Labels: `shark`, `sniper`, `value`, `passive`, `full`, `unknown` from thresholds held in Params.

- [ ] Tests: synthetic sequences for each label produce that label; a team at max stores is `full`.
- [ ] Implement from the AuctionEvent stream (leader changes reveal team, amount and time). Commit.

### Task 10: Store selector

**Files:** Create `spicebot/internal/learn/selector.go`, `selector_test.go`. Modify `maybeBid`/`maxBid` in spice.go.

**Interfaces:** `func PlanBids(stores []StoreValue, upcoming []int64, profiles map[string]Profile, slotsLeft int, roundsLeft int, p params.Params) map[int64]int64` returns store id → our max bid (0 = skip).

- [ ] Tests: passive field + a better store later → skips the mediocre early store; two sharks still active → skips the top store and bids on the second tier; `slotsLeft` > 0 with only that many winnable rounds left → bids on all of them (Review Focus 3).
- [ ] Implement: expected clearing price per round = max over active rivals of their predicted bid; pick the slots with the highest value minus expected price. Commit.

### Task 11: Market responses

**Files:** Create `spicebot/internal/learn/market.go`, `market_test.go`. Modify pricing in `OnTick`.

**Interfaces:** `func ZoneMode(ourPrice, zoneAvg, costFloor float64, rivals int, history []float64) string` returns `monopoly`, `war`, `normal`; pricing uses p* for monopoly, `max(costFloor·(1+Undercut), zoneAvg·(1−Undercut))` for war.

- [ ] Tests for each mode, including zone avg falling below our cost floor (we never price below the floor). Commit.

### Task 12: Memory between games

**Files:** Create `spicebot/internal/learn/memory.go`, `memory_test.go`; flag `--memory path.json`.

**Interfaces:** `func Save(path string, profiles map[string]Profile) error`; `func Load(path string) (map[string]Profile, error)`; loaded profiles seed the profiler with half weight.

- [ ] Tests: round trip; missing file → empty map, no error; unknown teams ignored (Review Focus 5). Commit.

## Phase 4: League tuning and freeze (both, about 3 h of work plus overnight runs)

### Task 13: League runs (Antigravity)

- [ ] Freeze each tuned Params as `tools/league/v<N>.json`; tune the adaptive bot against a pool of personas plus earlier versions; run overnight; write results to `design/sparring-scenarios.md` section 7.

### Task 14: Competition config (Claude)

- [ ] Pick the final `competition.json` from the league results; run the full test suite; a 500-tick local game with `--params competition.json --memory memory.json`; write the one-line competition command into `spicebot/README.md`; commit.

---

## Time estimate

| Phase | Who | Work | Wall clock |
|-------|-----|------|------------|
| 1 Tunable bot + personas | Claude | ~4 h | today evening |
| 2 Batch runs + tuner | Antigravity (parallel with 1 after Task 1) | ~4 h | today evening |
| 3 Live learning | Claude | ~7 h | tomorrow morning |
| 4 League + freeze | both | ~3 h | overnight runs tomorrow, freeze day 2 |
| Total | | ~18 h of work | fits in about 30 h of the 48, with buffer |

Your time: pasting prompts into Antigravity, approving runs on your computer, and a few decisions.
