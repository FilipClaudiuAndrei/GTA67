# Store-Value Offline Model vs. Spicebot's Auction Formula

**Date:** 2026-12-05 (offline analysis; read-only on existing game logs; zero changes to `spicebot/`).

## 1. Dataset

One row = one store owned by one bot in one completed game.

- **Exact per-store dataset (`stores_ticks.csv` + `scores.csv` + `game-server-*.log`):** **1,576 store-rows across 44 completed games** (two maps):
  - `night2d` (`comp40`, 20 teams, 500 ticks): 21 games, 798 store-rows
  - `night2e` (`comp40`, 20 teams, 500 ticks, completed games snapshot): 18 games, 678 store-rows
  - `night2` (`comp40`, 20 teams, 500 ticks): 2 games, 76 store-rows
  - `smoke_playbot_50t` (`Default`, 8 playbots, 50 ticks): 2 games, 16 store-rows
  - `verify_playbot_500t` (`Default`, 8 playbots, 500 ticks): 1 game, 8 store-rows
  - Of these, **1,472 rows (41 games)** are owned by `spicebot:C` (the actual use case: predicting what a store earns when our bot owns it), and **1,306 rows** are non-collapsed `spicebot:C` owners (`score >= 100k`).
- **Cross-map team-sum check (runs without `stores_ticks.csv`, evaluating sum of predicted values for each team's 1–2 owned stores):** **382 team-games across 42 additional games on 5 maps** (`Default` from `night1` final games, `cheap-sprawl`, `highprice-scarce`, `tight-choke`, and `comp40` from `league2-cmp`).
- **Target:** Store operating profit = `store_revenue - attributed_supply_spend` (splitting each team's exact net supply spend `team_rev - (score - 100,000 + auction_paid)` across its stores in proportion to exact units sold from `stores_ticks.csv`; exact sum equals team operating profit before auction fees), normalized by the game's average per-store profit (`mean = 1.0`). We also report normalized `store_revenue` (less noisy from supply-queue bugs) and **within-owner pair accuracy** (for 2-store owners in the same game, how often the model ranks their better store higher — eliminating owner-bot skill confounding).
- **Features:** 100% map-relative (ratios to map mean, shares, ranks; verified scale-invariant in `tools/storevalue/test_storevalue.py`). We separate **auction-time** features (knowable before bidding) from **ex-post** features (`rival_owners_in_zones`, `price_paid_frac`, only known after the auction ends).

## 2. Held-Out Validation Results (5-Fold Leave-Whole-Games-Out CV)

### A. Primary Slice — `spicebot:C` Owned Stores (1,472 rows, 41 games, normalized operating profit)

| Model | Held-Out Spearman | Mean In-Game Spearman | Held-Out MAE | Same-Owner 2-Store Pair Acc |
|---|---:|---:|---:|---:|
| **Baseline: `spicebot_rel` (raw formula)** | **0.2963** | **0.3493** | **0.5962** | **80.7%** |
| Baseline: `spicebot_rel` (`AucShrink = 0.6`) | 0.2963 | 0.3493 | 0.5964 | 80.7% |
| Baseline: `zone_pop_share_rel` (no shelf cap) | 0.2963 | 0.3493 | 0.5962 | 80.7% |
| Linear — compact 4 auction features (Ridge) | 0.3008 | 0.3521 | 0.5926 | 78.3% |
| Linear — prompt auction-time features (Ridge) | 0.3015 | 0.3515 | 0.5937 | 80.2% |
| Linear — rich auction-time features (Ridge) | 0.3028 | 0.3516 | 0.5917 | 79.3% |
| Linear — prompt all features incl. ex-post (Ridge) | 0.3157 | 0.3754 | 0.5897 | 79.8% |
| Linear — prompt all features incl. ex-post (OLS) | 0.3160 | 0.3756 | 0.5899 | 80.5% |
| Small GBDT (depth=2, rich auction-time) | 0.2916 | 0.3429 | 0.5935 | 78.8% |

### B. Robustness Slices (Held-Out Spearman / MAE)

| Slice (n rows, games) | `spicebot_rel` Baseline | Linear (Auction-Time) | Linear (All incl. Ex-Post) | Small GBDT (Auction-Time) |
|---|---:|---:|---:|---:|
| **All owned stores, profit** (1,576, 44g) | 0.2811 / 0.659 | 0.3194 / 0.646 | 0.3123 / 0.647 | 0.2906 / 0.657 |
| **`spicebot:C`, revenue** (1,472, 41g) | 0.4799 / 0.349 | 0.4820 / 0.351 | 0.5022 / 0.346 | 0.4674 / 0.354 |
| **Non-collapsed `spicebot:C` (`score>=100k`), profit** (1,306, 41g) | 0.3985 / 0.521 | 0.4102 / 0.508 | 0.4128 / 0.508 | 0.4004 / 0.513 |
| **Cross-map transfer (`Default` + 3 custom maps, `spicebot:C` team sums, 222 teams, 33g)** | 0.1039 (rev 0.518) | 0.1689 (rev 0.562) | — | — |
| **Held-out run (`league2-cmp` `comp40`, `spicebot:C` team sums, 96 teams, 6g)** | 0.0358 (rev 0.328) | -0.0119 (rev 0.272) | — | — |

Key diagnostics:
- **Theoretical ceiling:** Even memorizing all 40 exact store names on `comp40` only reaches `R² = 0.279` on non-collapsed `spicebot:C` profit (within-store profit std for the *exact same store* across games is **\$277k** from opponent/supply luck). Spicebot's single hand-written formula `spicebot_rel` alone achieves `R² = 0.252` — already capturing **90.5% of the entire theoretical store-identity ceiling**.
- **Dollar gap:** Across 41 `comp40` games, the top-8 stores picked by `spicebot_rel` average **\$741k** operating profit (+\$214k over the \$527k map mean); the top-8 picked by held-out auction-time linear regression average **\$749k** — a difference of **+\$8.3k per store** (`~1.1%`).
- **Why GBDT fails to beat linear:** Small depth-2 GBDT scores *worse* than both linear regression and the raw `spicebot_rel` baseline on auction-time features (`0.2916` vs `0.2963`), confirming linear regression is not underfitting — the unexplained variance is gameplay/owner/supply noise, not missing nonlinear map features.
- **Why ex-post `price_paid_frac` helped slightly (`+0.016` Spearman):** Its coefficient is strongly negative (`-1.87`), which is a **cash-starvation effect** (overpaying in the auction leaves less working capital for ticks 1–10), not a property of the store.

## 3. Fitted Linear Model Coefficients (Map-Relative Ratios)

Fitted on `spicebot:C` normalized operating profit (`game mean = 1.0`, `n = 1,472`, Ridge `alpha = 10`; OLS gives nearly identical weights):

| Feature (map-relative) | Auction-Time Model | All-Features Model (incl. ex-post) | Notes |
|---|---:|---:|---|
| `intercept` | `+0.2771` | `+0.3134` | Shrinks extreme store scores slightly toward map mean `1.0` |
| `zone_pop_share_rel` | `+0.9098` | `+0.9236` | Dominates everything; essentially `spicebot`'s existing core term |
| `shelf_rel` | `-0.0115` | `-0.0082` | Effectively zero when shelves aren't binding (even `Narrow Alley Stall` with shelf `160` earned \$593k vs \$532k–\$699k for `420–540` shelves in the same zone) |
| `num_zones` | `-0.0987` | `-0.0930` | Small discount on dual-zone hubs once `zone_pop_share_rel` is already counted (e.g. `Citadel Hub` `rel=2.18` earns `1.87×`, not `2.18×`) |
| `earlier_rivals_in_zones` | `-0.0439` | — | Slight penalty per rival already seated in the store's zones before this round |
| `rival_owners_in_zones` (ex-post) | — | `-0.0289` | Slight penalty per rival owner in its zones at auction end |
| `auction_pos` | `+0.0011` | `-0.0077` | Negligible (round order doesn't change store operating earnings) |
| `price_paid_frac` (ex-post) | — | `-1.8660` | Cash-starvation artifact (spending more cash hurts PLAYING working capital) |
| `game_length_rel`, `teams_per_store` | `0.0000` | `0.0000` | Constant across the 41 `comp40` 500-tick `spicebot:C` games |

Single-parameter shrinkage calibration (`y ≈ (1 - k) + k * spicebot_rel`): empirical profit slope is **`k = 0.78`** across all `spicebot:C` rows (`k = 0.84` on revenue, `k = 0.91` on non-collapsed profit), minimizing profit MAE at `k ≈ 0.80` (`0.5928` vs `0.5964` at current `AucShrink = 0.60`).

## 4. Verdict

**No — do not replace spicebot's store-value formula with a fitted ML model.** On held-out games, linear regression on auction-time features improves Spearman rank correlation over `spicebot_rel` by only **+0.005** on `spicebot:C` operating profit (`0.296 → 0.302`; `+0.002` in-game, `+0.002` on revenue) while actually *losing* 0.5–2.4 percentage points on within-owner 2-store pair accuracy (`80.7% → 78.3–80.2%`) and underperforming on the held-out `league2-cmp` run. In dollars, the difference between the top-8 stores chosen by the linear model vs. `spicebot_rel` is only **~\$8k per store** — roughly **20× smaller than the 150k–200k per-game score luck** — because `spicebot_rel` already captures **90.5%** of the theoretical store-identity variance ceiling. Keeping the simple, physics-based `spicebot_rel` formula avoids any risk of overfitting to `comp40` on tomorrow's unknown maps; the only minor takeaway worth keeping in mind for existing params is that true store earnings shrink slightly less toward the mean (`k ≈ 0.78–0.85`) than `AucShrink = 0.60`, and overpaying in the auction visibly hurts PLAYING profit via cash starvation (validating the existing working-capital reserve).
