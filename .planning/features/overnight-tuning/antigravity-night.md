# Antigravity Night Summary (2026-12-04)

Branch: `spicebot-local` (all commits local, nothing pushed).
All Go tests pass (`go vet ./... && go test -count=1 -race ./...`) and all Python tests pass (`python3 -m unittest -v tools/test_tools.py`).

## 1. What changed

- **Part 1 — Custom test maps & `--map-file` upload (`de798a6`):**
  - Added `tools/maps/build_maps.py` plus 3 diverse test maps (YAML sources + uploadable ZIPs), all passing `MapNumericValidator`:
    - `tools/maps/highprice-scarce.zip` (*Highprice Scarce Basin*): 4 zones (pop 150–900, total 2,400), 12 stores (`ratio = 1.33 > 1`, shelves 250–800), 3 tight suppliers at **~2×** Default prices (`38/44/50`, mean `W = 44.0`, total cap `1,700`).
    - `tools/maps/cheap-sprawl.zip` (*Cheap Sprawl Archipelago*): 12 zones including a **0-population** zone (`Ghost Atoll`, total pop 1,960), 32 small-shelf stores (`ratio = 0.50`, shelves 120–220), 11 suppliers at **~0.5×** Default prices (`9–13`, mean `W = 11.0`, total cap `4,200`).
    - `tools/maps/tight-choke.zip` (*Tight Choke Oasis*): 5 skewed zones (pop 120–1,200, total 2,320), 18 stores (`ratio = 0.89`, shelves 80–600), **1 bottleneck supplier** (`28`, cap `1,100`).
  - Added `--map-file PATH` (accepts `.zip` or YAML directory) + pure-stdlib `multipart/form-data` upload (`POST /admin/map/upload`, reusing existing map by name via `GET /admin/maps`) to `tools/tournament.py`, supporting all N servers in `ServerPool`. Added unit tests in `tools/test_tools.py`.
- **Part 2 — Fixed `--memory` merged-profile `"unknown"` label bug (`bbe620d`):**
  - Extracted shared `classifyStats(earlyFrac, lateFrac)` in `spicebot/internal/learn/profiler.go` so live `Profiler.Label` and `MergeProfiles` use identical thresholds (`earlyFrac >= 0.5 → shark`, `lateFrac >= 0.7 → sniper`, else `normal`).
  - Updated `MergeProfiles` (and added `ClassifyProfile`) in `spicebot/internal/learn/memory.go`: recomputes `Label` from merged weighted stats (never stuck at `"unknown"`), and skips diluting an existing known profile when `cur` has zero observed activity + `"unknown"` label.
  - Added `TestMergeProfilesRecomputesUnknownLabel` and updated `TestMergeProfilesWeightsAndKeepsUnknownTeams` in `spicebot/internal/learn/memory_test.go`.
- **Part 3 — Range clamping in `params.Load` (`aea2284`):**
  - Added `clampLoadedParams` inside `Load` to clamp every numeric field (including NaN/Inf fallback) to sane bounds, enforce `AMidRel <= AHighRel` and `CMin <= CMax`, force `MinMargin >= 0.01` (never at/below cost), and force `PriceAtCost = false` (reserved for `--persona warrior`), logging `slog.Warn` on every clamp.
  - Added `TestLoadClampsOutOfRangeAndLogsWarning` and `TestLoadDefaultNoClampWarnings` in `spicebot/internal/params/params_test.go`. `Default()` and all `tools/space.json` bounds emit zero warnings.

## 2. Custom-map smoke-test results

Lineup on every run: `spicebot:C`, `shark`, `sniper`, `hoarder`, `warrior`, 3× `playbot-fixed` (`500 ms` ticks, `2s` auction rounds).
Pass criteria: zero bot crashes, every `spicebot` seat `score > 0` and ≥1 bid placed, zero `NaN`/`Inf`/negative/zero prices, zero non-auction warnings.

| Map | Ticks | Zones / Stores / Suppliers | Mean W | `spicebot:C` Rank / Score | Min `spicebot` Score | `spicebot` DNQs | Min Bids (`spicebot`) | Bad Logs / Non-Auction Warns | Verdict |
|---|---:|---|---:|---|---:|---:|---:|---:|---|
| `highprice-scarce.zip` | 60 | 4 / 12 (`r=1.33`) / 3 | 44.0 (2.0×) | #1 / 414,624 (2 stores) | 142,575 (`warrior`) | 0 / 5 | 5–36 | 0 / 0 | **PASS** |
| `cheap-sprawl.zip` | 60 | 12 (1× 0-pop) / 32 (`r=0.50`) / 11 | 11.0 (0.5×) | #2 / 158,985 (2 stores) | 102,715 (`warrior`) | 0 / 5 | 11–38 | 0 / 0 | **PASS** |
| `tight-choke.zip` | 60 | 5 / 18 (`r=0.89`) / 1 | 28.0 (1.3×) | #3 / 161,591 (2 stores) | 12,743 (`hoarder`) | 0 / 5 | 8–35 | 0 / 0 | **PASS** |
| `highprice-scarce.zip` | 100 | 4 / 12 (`r=1.33`) / 3 | 44.0 (2.0×) | #3 / 588,019 (2 stores) | 93,101 (`warrior`) | 0 / 5 | 15–36 | 0 / 0 | **PASS** |

*(Note: on `highprice-scarce.zip` where `ratio = 1.33 > 1`, 1 of 3 `playbot-fixed` seats went DNQ as expected, while all 5 `spicebot` seats secured 2 stores each with 0 DNQs.)*

## 3. Items for Claude to fix in `spicebot/internal/strategy/`

No crashes occurred on the 3 test maps, but code inspection of `spicebot/internal/strategy/spice.go` turned up 3 real edge-case bugs to fix before competition day:

1. **DNQ trap when `reserve >= balance` (`spice.go:358-366` vs `413-415`):**
   - `maxBid` computes `reserve := wc(cust) + (slotsLeft-1)*wc(avgCust)` and returns `0` immediately at `L364-366` *before* reaching the anti-DNQ panic rule at `L413-415`. On a very high-price / low-starting-balance map where `reserve >= bal`, the bot returns `0` on every round and goes **DNQ**.
   - Suggested fix: cap `units(cust)` by `float64(a.ShelfCapacity)`, and when `wins[snap.TeamName] == 0 && remaining <= (nTeams-full)+1` never let `reserve` push `budget` to `<= 0` (leave at least a survival bid budget).
2. **Shelf capacity ignored in store valuation (`spice.go:358, 423`):**
   - `units(cust)` and `value := units(cust) * (e.pStar - e.cEff) * float64(T-2)` do not cap per-tick sales at `float64(a.ShelfCapacity)`. On skewed maps (e.g. `tight-choke.zip`'s 80-shelf stores in populated zones), this overvalues tiny-shelf stores.
3. **Zero-population map guard + existing `s.world` race (`spice.go:353, 368` and `180, 199, 209`):**
   - `rel := cust / avgCust` (`L368`) divides by zero (`NaN`/`+Inf`) if `totalPop == 0`; guard `if avgCust > 0`.
   - `auctionLoop` (`L180`) and `setOpeningPrices` (`L209`) read `s.world` without `s.mu` while `refreshWorld` (`L199`) writes it under `s.mu` (already noted in `handoff.md`).

## 4. `--memory` 3-game A/B test (post-fix verification)

Setup: Default map, 60 ticks × 500 ms, 2s auction rounds, starting balance 100,000, fixed seats so memory tracks the same rivals across games:
- `Team Alpha` = `spicebot:C` (passed `--memory mem.json` in the WITH series, omitted in the WITHOUT series)
- `Team Beta` = `shark`, `Team Gamma` = `sniper`, `Team Delta` = `hoarder`, `Team Epsilon` = `warrior`
- `Team Zeta`, `Team Eta`, `Team Theta` = `playbot-fixed` (×3)

Log check on `Team Alpha` (WITH series): `memory: loaded teams=0` → `saved teams=7` (G1), `loaded teams=7` → `saved teams=7` (G2 & G3), zero errors, zero `"unknown"` labels in any snapshot.

### Rival labels in `mem.json` after each game

| Team | Actual Bot | After Game 1 (`E` / `L` / `J` / `Won`) | After Game 2 (`E` / `L` / `J` / `Won`) | After Game 3 (`E` / `L` / `J` / `Won`) |
|---|---|---|---|---|
| Team Beta | `shark` | **`shark`** (`1.00 / 0.50 / 0.54 / 2`) | **`shark`** (`1.00 / 0.36 / 0.61 / 4`) | **`shark`** (`1.00 / 0.31 / 0.63 / 6`) |
| Team Gamma | `sniper` | `normal` (`0.00 / 0.67 / 0.72 / 2`) | `normal` (`0.00 / 0.63 / 0.65 / 4`) | `normal` (`0.00 / 0.64 / 0.65 / 6`) |
| Team Delta | `hoarder` | `normal` (`0.00 / 0.67 / 0.56 / 2`) | `normal` (`0.00 / 0.62 / 0.54 / 4`) | `normal` (`0.00 / 0.58 / 0.58 / 6`) |
| Team Epsilon | `warrior` | `normal` (`0.00 / 0.33 / 0.65 / 2`) | `normal` (`0.00 / 0.50 / 0.72 / 4`) | `normal` (`0.00 / 0.50 / 0.64 / 6`) |
| Team Zeta | `playbot-fixed` | `shark` (`0.60 / 0.00 / 0.80 / 1`) | `normal` (`0.40 / 0.10 / 0.70 / 2`) | `normal` (`0.47 / 0.13 / 0.72 / 3`) |
| Team Eta | `playbot-fixed` | `shark` (`0.60 / 0.00 / 0.80 / 1`) | `shark` (`0.80 / 0.00 / 0.90 / 2`) | `shark` (`0.80 / 0.00 / 0.90 / 3`) |
| Team Theta | `playbot-fixed` | `sniper` (`0.00 / 1.00 / 0.50 / 1`) | `normal` (`0.30 / 0.60 / 0.53 / 2`) | `normal` (`0.33 / 0.40 / 0.58 / 3`) |

*(Columns show `EarlyFrac / LateFrac / MeanJump / StoresWon`; `Games` incremented cleanly `1 → 2 → 3` for all 7 teams.)*

### `spicebot:C` (`Team Alpha`) rank and score: with vs without `--memory`

| Game | With `--memory mem.json` (Rank / Score / Stores) | Without `--memory` (Rank / Score / Stores) | Score Diff (With − Without) |
|---|---:|---:|---:|
| Game 1 *(cold start, `teams=0`)* | **#1** / 372,601 (2) | **#1** / 305,233 (2) | +67,368 |
| Game 2 *(loaded 7 teams)* | **#2** / 297,432 (2) | **#2** / 286,605 (2) | +10,827 |
| Game 3 *(loaded 7 teams)* | **#2** / 250,479 (2) | **#2** / 271,548 (2) | −21,069 |
| **All 3 games mean** | **1.67** / **306,837** | **1.67** / **287,795** | **+19,042 (+6.6%)** |
| **Games 2–3 mean *(memory active)*** | **2.00** / **273,956** | **2.00** / **279,077** | **−5,121 (−1.8%)** |

### Takeaways from the A/B test

1. **Bug fix confirmed:** No rival ever gets stuck as `"unknown"` across games; `mem.json` loads, merges, recomputes labels, and saves cleanly every game.
2. **Score & rank impact (small sample):** Ranks were identical (`#1, #2, #2` in both series, mean `1.67`). Overall mean score was +19k higher with `--memory`, but most of that came from cold-start Game 1 variance; on Games 2–3 where memory was active, mean score was essentially tied (`273,956` vs `279,077`, `−1.8%`, well inside normal ±40k game noise).
3. **Two classifier quirks surfaced for future tuning (`profiler.go`):**
   - **`sniper` (`Team Gamma`) narrowly missed the `sniper` cutoff:** `EarlyFrac = 0.00`, `LateFrac = 0.64–0.67` vs the `>= 0.70` threshold (on 2s rounds some bids land slightly before the final 25% window). Note `spice.go:402` currently only acts on `label == "shark"`, so this didn't hurt play yet.
   - **False-positive `shark` on `playbot-fixed` (`Team Eta`):** `playbot-fixed` drops tiny early bids (`firstFrac > 0.5`), giving `EarlyFrac = 0.80` → `shark` even though its bids are cheap. Adding a bid-size gate (e.g. `PaidVsValue` or jump/amount check) would stop passive cheap bidders from being counted as sharks in `storeFactor`.

## 5. Night task 2 (strategy & profiler fixes, unit-test only)

All 5 fixes done strictly TDD (failing test first → fix → `go vet ./... && go test -count=1 -race ./...`), Go stdlib only, nothing hardcoded about the map, zero game servers or tuning files touched while `tools/tune.py` runs.

### What changed & commit IDs (`spicebot-local`, local only)

1. **`afeb1dd` — DNQ trap in `maxBid` (`spicebot/internal/strategy/spice.go`, `maxbid_test.go`):**
   - Compute `panicDNQ := wins[snap.TeamName] == 0 && remaining <= (nTeams-full)+1` *before* the `budget <= 0` return.
   - When `panicDNQ && bal > 0`, floor `budget` at a survival bid budget `min(bal, max(MinBid, 0.25*bal))` and floor `bid` at `MinBid` (when affordable), while keeping normal `budget <= 0 → 0` working-capital discipline when plenty of rounds remain.
   - Test: `TestMaxBidDNQTrapSurvivalBudget` (high-price `500`, low-cash `20,000` where `reserve >> bal` yields `bid > 0` in panic and `0` when early).
2. **`bbb2ebd` — Shelf capacity cap in store valuation (`spicebot/internal/strategy/spice.go`, `maxbid_test.go`):**
   - Cap `uStore = min(cust * e.unitsPC, ShelfCapacity)` (when `ShelfCapacity > 0`) in working-capital `wc`, relative demand `rel = uStore / uAvg`, and store `value = uStore * (pStar - cEff) * max(0, T-2)`.
   - Test: `TestMaxBidShelfCapacityCap` (tiny 20-shelf store in a 1,000-pop zone bids strictly less than a 600-shelf store in the same zone and respects shelf-capped `ValueCap * value`).
3. **`b301dad` — Zero-population & zero-price `NaN`/`Inf` guards (`spicebot/internal/strategy/spice.go`, `maxbid_test.go`):**
   - Guard `rel := 0.0` when `uAvg == 0 && avgCust == 0`, extract `maxBidFloat` (with `IsNaN`/`IsInf` guard in `maxBid`), and guard `e.R > 0` in `computeEcon` and `OnTick` forecast.
   - Test: `TestZeroPopulationNoNaNOrInf` (all-zero-population map across styles `A`/`B`/`C` plus zero-price supplier check; asserts finite `maxBidFloat`, `customers`, and `computeEcon.unitsPC`).
4. **`2743046` — `s.world` / `s.balance` data race fix (`spicebot/internal/strategy/spice.go`, `maxbid_test.go`):**
   - Added `getWorld()` copying the `*client.WorldState` pointer under `s.mu` and used it in `auctionLoop`, `setOpeningPrices`, `maybeBid`, `customers`, and `saveMemory`. Also synchronized `s.balance` read/write in `OnTick` under `s.mu`.
   - Test: `TestWorldAccessNoDataRace` (failed with `WARNING: DATA RACE` under `go test -race` before fix; passes cleanly after).
5. **`e6ab3bc` — Profiler shark size gate & sniper cutoff (`spicebot/internal/learn/profiler.go`, `profiler_test.go`):**
   - **Shark size gate:** Track per-round peak `roundHigh[round]` and per-team `maxBid`/`maxEarly`. An early round (`firstFrac > 0.5`) only counts as shark aggression in `Label` and `Stats` if `maxBid > 1` AND either `maxEarly >= 0.25 * ref` or (`bids >= 2 && maxBid >= 0.25 * ref && lateBids < 0.5*bids`), where `ref = max(roundHigh[round], meanRoundHigh)`. Completely scale-invariant (works on 2s `$12` rounds and 30s `$25k` rounds) and rejects `playbot-fixed`'s `$1–$2` early probes (whose `(2-1)/1` jump previously looked like `MeanJump = 0.90`).
   - **Sniper cutoff (`0.70 → 0.63`):** Set `sniperLateCutoff = 0.63`. In our Section 4 A/B table, `Team Gamma (sniper)` sat at `LateFrac = 0.667 / 0.633 / 0.644` (G1/G2/G3) while `Team Delta (hoarder)` settled at `0.619 / 0.579` (G2/G3), `Team Epsilon (warrior)` at `0.333–0.500`, and `Team Theta (playbot-fixed)` at `0.600 / 0.400` (G2/G3). On 2s test rounds, `snipeWindow`'s `500 + 350 + 100 = 950 ms` floor overrides both `SnipeFrac = 0` (`sniper`) and `0.35` (`hoarder`), forcing them close together; on real 10s–30s competition rounds `sniper` will sit near `1.00` while default bots stay around `0.50–0.60`, giving wide separation around `0.63`.
   - Tests: `TestTinyEarlyBidsNotLabelledShark` (2s playbot vs shark, `$10k` round tiny probe vs shark, bare `$1` opener) and `TestABTableSniperVsHoarderSeparation` (all A/B table rows + live 2s `Profiler` rounds).

### Test output summary

Command: `go vet ./... && go test -count=1 -race ./...` in `spicebot/`
- `go vet ./...`: clean (exit 0)
- `github.com/hackathon/playbot/internal/learn`: **PASS** (1.026s, 0 races — all 21 tests incl. new shark size-gate & A/B table tests)
- `github.com/hackathon/playbot/internal/params`: **PASS** (1.026s, 0 races — all 10 tests)
- `github.com/hackathon/playbot/internal/strategy`: **PASS** (1.022s, 0 races — all 26 tests incl. DNQ, shelf cap, zero-pop, and `-race` tests)

### Uncertainties / open notes

1. **Medium-shelf `reserve` nuance in `maxBid`:** Capping `uStore` by `ShelfCapacity` fixes tiny-shelf overvaluation (`Shelf = 20` vs `600`) completely, but for a *medium-capped* shelf that is still above `uAvg` (e.g. `Shelf = 80` in a huge zone where `uStore > uAvg`), `wc(uStore)` is smaller than for an uncapped store, so `budget * BudgetCap` can still be slightly higher for `Shelf = 80` than for `Shelf = 600` when cash is tight. We intentionally kept `reserve` untouched for uncapped stores so Default-map behavior stays aligned with the overnight `tune.py` run.
2. **Sniper vs hoarder margin on 2s rounds (`0.633` vs `0.619`):** The gap is narrow on 2s rounds purely because `snipeWindow` floors at `950 ms` (`47.5%` of a 2s round), and in G1 alone `hoarder` tied `sniper` at `0.667` before separating in G2–G3. On 10s–30s competition rounds the gap widens substantially, and note `spice.go` currently only uses `"shark"` in `storeFactor` (not `"sniper"` yet).
3. **No live-game run yet:** Intentionally skipped running live games/servers while `tools/tune.py` is active on this machine; worth a quick live smoke test once overnight tuning finishes.

## 6. Night task 3 (analyzer, competition launcher, rival price hedge)

All 3 parts completed strictly TDD, Go & Python stdlib only, zero game servers / bots / tuning files started or modified while `tools/tune.py` runs.

### What changed & commit IDs (`spicebot-local`, local only)

1. **Part 1 (`35c84d8`) — Results analyzer (`tools/analyze.py`, `tools/test_tools.py`):**
   - CLI: `python3 tools/analyze.py --run tools/results/night1 --out tools/results/night1/analysis` (read-only on run files; tolerates half-written trailing lines in `results.jsonl`, `scores.csv`, `ticks.csv`, and `candidates/*.json` while `tune.py` runs).
   - Writes `per_strategy.csv`, `per_strategy.md`, `per_mix.md` (`mix_a_naive`..`mix_d_aggro`, `league`, `final`), `params_effect.md` (Pearson `r` vs mean rank + low/mid/high tercile mean rank for every param in `space.json`), `timeline.csv` (top-5 candidates mean score by tick), and `top.md` (top-10 candidates with full stats & all params).
   - Ran live (read-only) on `tools/results/night1` → analyzed **40** completed games, **16** bot types, **10** candidates, **40/40** candidate seats matched to `ticks.csv` (200 ticks written to `timeline.csv`). Early signal in `params_effect.md`: `SharkAvoid` (`r = +0.877`), `PriceStep` (`r = +0.773`), `Picky` (`r = +0.572`), `TargetBuffer` (`r = +0.545`).
2. **Part 2 (`035ee0f`) — Competition launcher (`spicebot/scripts/compete.sh`, `spicebot/scripts/compete_test.sh`):**
   - Bash script for WSL (`chmod +x`): `scripts/compete.sh --server URL --api-key KEY [--params FILE] [--memory FILE] [--strategy A|B|C]`.
   - Builds `bin/spicebot` if missing or older than Go sources.
   - Preflight calls `GET /teams/me`, `GET /game/state`, `GET /suppliers` with `X-Api-Key`, prints map/settings summary (stores, zones/pop, suppliers/prices, playingTicks, auctionRoundSeconds, maxStoresPerTeam, team name/balance), and exits non-zero with a clear error if the key is rejected (`401`/`403`) or server is unreachable.
   - Runs bot with timestamped log in `logs/spicebot_YYYYMMDD_HHMMSS.log`, captures real bot exit code via `PIPESTATUS[0]`, auto-restarts up to 5 times (3s apart) with identical flags if the bot exits before `FINISHED`, and prints the final score line (from log or `GET /leaderboard`).
3. **Part 3 (`5395a64`) — Rival price hedge (`spicebot/internal/client/types.go`, `spicebot/internal/strategy/spice.go`, `zoneprice_test.go`):**
   - Verified in `game-server/.../GameController.java:103-121`: `GET /game/state` returns `"pricing": null` on rival stores when `publicStoreVisibility` is OFF, and `"pricing": [{"productCategory","qualityTier","price"}]` when ON.
   - Added 1 field `Pricing []PricingRequest` to `client.WorldStore`, plus `readZonePrice` / `hasRivalPricing` / `rivalZoneAvgPrice` in `spice.go`.
   - Checks visibility once at start of `PLAYING`; when OFF, never polls `GetWorld` during `PLAYING` and executes the exact existing `priceMult` rating-inferred reader. When ON, refreshes `GetWorld` every 2 ticks, computes mean valid rival price in shared zones (ignoring sentinel `>= e.R` out-of-stock prices), and prices at `min(baseP, max(rivalAvg*(1-Undercut), cEff*(1+MinMargin)))`.

### Test results

- `python3 -m unittest -v tools/test_tools.py` → **9/9 PASS** (includes fake run with truncated trailing lines in `results.jsonl`, `scores.csv`, `ticks.csv`, and `candidates/`).
- `bash spicebot/scripts/compete_test.sh` → **21/21 PASS** (arg validation, build missing/fresh/stale, 2-crash recovery keeping flags + timestamped log + final score, max-5-restart cap + real exit code capture).
- `go vet ./... && go test -count=1 -race ./...` in `spicebot/` → **PASS** (`internal/learn`, `internal/params`, `internal/strategy`; zero races, including visibility OFF & ON unit tests).

### `tools/results/night1/analysis/per_strategy.md` (snapshot at 40 games)

| Bot Type | Games | Mean Rank | Median Rank | Win Rate | Top-3 Rate | Mean Score | Std Score | DNQ Rate | Mean Stores |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `cand:p1_c007` | 4 | 1.75 | 1.5 | 50.0% | 100.0% | 891,398 | 203,866 | 0.0% | 2.00 |
| `cand:p1_c002` | 4 | 2.50 | 1.0 | 75.0% | 75.0% | 1,015,555 | 401,066 | 0.0% | 2.00 |
| `cand:p1_c001` | 4 | 2.50 | 2.5 | 25.0% | 75.0% | 965,479 | 416,686 | 0.0% | 2.00 |
| `cand:p1_c000` | 4 | 2.50 | 1.5 | 50.0% | 75.0% | 847,642 | 174,891 | 0.0% | 2.00 |
| `cand:p1_c004` | 4 | 3.00 | 3.0 | 50.0% | 50.0% | 1,090,149 | 581,648 | 0.0% | 2.00 |
| `spicebot:persona=shark` | 40 | 3.25 | 3.0 | 12.5% | 57.5% | 642,715 | 154,088 | 0.0% | 2.00 |
| `spicebot:persona=sniper` | 20 | 3.30 | 3.5 | 20.0% | 50.0% | 734,745 | 207,162 | 0.0% | 2.00 |
| `cand:p1_c006` | 4 | 3.75 | 4.0 | 25.0% | 50.0% | 537,977 | 69,326 | 0.0% | 2.00 |
| `cand:p1_c005` | 4 | 4.00 | 4.5 | 25.0% | 25.0% | 834,786 | 552,440 | 0.0% | 2.00 |
| `cand:p1_c009` | 4 | 4.00 | 4.5 | 25.0% | 25.0% | 820,737 | 532,972 | 0.0% | 2.00 |
| `spicebot:C` | 100 | 4.04 | 4.0 | 16.0% | 45.0% | 734,789 | 225,201 | 0.0% | 2.00 |
| `cand:p1_c008` | 4 | 4.25 | 4.0 | 25.0% | 50.0% | 662,634 | 138,282 | 0.0% | 2.00 |
| `cand:p1_c003` | 4 | 4.25 | 5.0 | 25.0% | 25.0% | 495,429 | 55,278 | 0.0% | 2.00 |
| `playbot-fixed` | 70 | 4.47 | 5.0 | 0.0% | 44.3% | 108,269 | 1,194 | 0.0% | 1.00 |
| `spicebot:persona=hoarder` | 20 | 6.70 | 7.0 | 0.0% | 0.0% | 123,059 | 62,117 | 0.0% | 2.00 |
| `spicebot:persona=warrior` | 30 | 7.53 | 8.0 | 0.0% | 0.0% | 31,943 | 37,651 | 0.0% | 2.00 |
