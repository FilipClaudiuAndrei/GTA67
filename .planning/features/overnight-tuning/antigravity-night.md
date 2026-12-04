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
