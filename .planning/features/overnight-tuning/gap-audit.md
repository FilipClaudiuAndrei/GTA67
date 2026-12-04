# Spice Rush — Gap Audit & Anti-Sniper Strategy

Audit date: 2026-12-04 (branch `spicebot-local`, commit `ef55152`).
All claims are backed by exact file and line references from `game-server/`, `docs/GAME_MANUAL.md`, `README.md`, and `spicebot/`.
No map facts are hardcoded: every recommendation is expressed as a map-independent formula read from the live API, with the bundled **Default map** (8 zones, 2,680 total pop; 24 stores; 7 suppliers, prices `18–24`, mean `W = 21.86`, `cMin = 18`, total cap `5,027`; `T = 200`, `D = 20`, `k = 3`, `d = 1.5`, `R = 65.57`, `p* ≈ 43`) used strictly as a labelled worked example.

---

## Part 1: Gap Audit (Ranked by Expected Gain per Effort)

### Ranked Summary Table

| Rank | Gap | Effort | Risk | Est. Gain (Default Map, 200t, 2 stores) | Map-Independent Core Rule / Formula |
|---:|---|---|---|---|---|
| 1 | `GetSuppliers` runs **before** `CancelContract`, plus `cheapestFree` skips partial capacity | **S** | Very Low | **+8k – +25k** | Refresh or credit `usedCapacity -= qty` for just-cancelled ACTIVE contracts; greedily fill `min(need, free)` in ascending `pricePerUnit` order whenever `free > 0`. |
| 2 | Final-`D`-tick contracts expire at `T` (0 refund) + un-tapered `TargetBuffer` at endgame | **S** | Low | **+10k – +22k** | Set `dur = min(D, T - t + 1)` when `t >= T - D` so `endTick = T + 1 > T` delivers through `T` and captures `2(1-p)c` refund; taper `TargetBuffer` linearly to `0` over the last `D` ticks. |
| 3 | No sniper counter + 100 ms auction polling lag + cooldown dead-zone trap | **M** | Low–Med | **+30k – +90k** (vs snipers) | Wake immediately on SSE `auction` events, calibrate clock skew, avoid bidding in `(cooldown, 2*cooldown]` before `endTime`, and apply sniper counters (Part 2). |
| 4 | Constant `Undercut` & over-reactive `priceMult` (no late-game harvest, ignores solo-vs-shared mix) | **M** | Low–Med | **+25k – +70k** | Weight undercut by remaining-game horizon `(T-t)/T` and shared-zone revenue share; dampen `priceMult` steps (confirmed by live `night1` `PriceStep r = +0.773`). |
| 5 | `ZONE_PARALLEL` blind spots (`FALLBACK` miscount, random map iteration, `leadingElsewhere` block) | **S–M** | Low | **+0** (SEQUENTIAL) / **+40k – +150k** (`ZONE_PARALLEL`) | Sort open rounds by descending marginal value; confirm owners via `GET /game/state` on `winOutcome == "FALLBACK"`; drop `leadingElsewhere` block when a better round is open. |
| 6 | Fixed `ChunkQty = 50` can exhaust the 5,000-contract budget on long games | **S** | Very Low | **Avoids catastrophic 429 brick** on `T >= 1,000` | Scale `chunk = max(ChunkQty, ceil(need / maxChunks))` and throttle micro-orders so projected submissions stay `< 0.8 * contractLimit`. |
| 7 | Auction `maxBid` ignores portfolio cannibalization & monopoly-completion synergy | **M** | Low–Med | **+15k – +45k** | Value candidate store `a` by **marginal** customers `Δcust(owned ∪ {a}) - cust(owned)` and add a monopoly bonus when `a` completes sole ownership of a zone. |
| 8 | `computeEcon` prices off `cMin` instead of marginal supplier cost `c_marg` | **S** | Low | **+4k – +12k** (on scarce/skewed maps) | Compute `p* = (R + c_marg * costFactor) / 2` where `c_marg` is the capacity-weighted cost of suppliers actually filling our `need`. |
| 9 | `DemandEstimator` disabled by default + zero price variance + truncated `int(cust)` | **M** | Med | **+0** (default `d,k`) / **+50k+** (custom `d,k`) | Run a tiny 2-tick `±2` price probe early on an unrationed store, pass `math.Round(cust)` and actual delivered `min(prevDel1, shelf - prevInv)`, then adopt `(d, k)`. |
| 10 | `GET /suppliers` `queuedQuantity` & `GET /stores/{id}` LOBBY inspection unused | **S** | Very Low | **+3k – +15k** (when flags/skewed maps active) | Parse optional `queuedQuantity` to pick the least-congested cheap queue; inspect store shelves in LOBBY to compute true average shelf-capped capacity. |
| 11 | Multi-zone rounding edge case in rationing near `fulfillmentTarget = 0.8` | **S** | Very Low | **+2k – +6k** | Add `+1` safety unit per served zone when rationing (`avail < forecast`) so per-zone `Math.round` never dips fulfillment below `0.8` (`-0.05` penalty slope). |
| 12 | `setOpeningPrices` runs on a 2s timer instead of immediately on round win | **S** | Very Low | **Low** (safety net) | Trigger `setPrice(1_000_000)` immediately inside `OnClosed` when `winner == TeamName`, preventing an unpriced store on the final auction round. |

---

### Detailed Gap Breakdown

#### Gap 1 — Stale `UsedCapacity` after `CancelContract` & partial-capacity skip in `cheapestFree`
- **Server rule:**
  - `ContractService.cancelContract` immediately decrements `supplier.usedCapacity` (`ContractService.java:167-171`).
  - `SimulationEngine.processSupplierQueue` activates queued contracts in descending `offeredPrice` order as long as `remainingCapacity >= quantityPerTick` (`SimulationEngine.java:316-325`); multiple smaller contracts can fill remaining capacity on the cheapest supplier.
- **What `spicebot` does today:**
  - `OnTick` calls `GetSuppliers(ctx)` at `spice.go:512` **before** cancelling roll/stuck contracts at `spice.go:558-563`. Therefore `sups[i].UsedCapacity` still includes the capacity of the contracts we just cancelled.
  - `cheapestFree(sups, ordered, want)` (`spice.go:788-798`) requires `free >= want` (`L793`). If the cheapest supplier has `49` free units and `qty = 50`, it skips that supplier entirely and moves to a more expensive one.
- **Improvement:**
  - Subtract each successfully cancelled ACTIVE contract's `QuantityPerTick` from the matching supplier's `UsedCapacity` (or call `GetSuppliers` after `CancelContract`).
  - Change `cheapestFree` to pick the cheapest supplier with `free > 0`, and let the existing `for need > 0` loop (`spice.go:659-690`) take `min(qty, free)` from it before spilling only the remainder to the next supplier.
- **Worked example (Default map):** Cheap suppliers (`18`, `19`) have `593 + 621 = 1,214` cap; expensive ones are `22–24` (`+4` to `+6` per unit). Avoiding a 50-unit/tick spill onto a `23` supplier for 2 stores over 80 contested ticks saves `50 × 5 × 80 = 20,000` credits (≈ **+8k to +25k**).
- **Map-independent formula:** For each chunk, select `argmin_{s: free(s) > 0} s.PricePerUnit`, order `q = min(need, ChunkQty, free(s))`, where `free(s) = s.CapacityPerTick - (s.UsedCapacity - cancelledBySupplier[s.Id]) - ordered[s.Id]`.
- **Effort / Risk:** **S** / Very Low.

#### Gap 2 — Final-`D`-tick contract expiry loses the 80% `ScoringService` refund + un-tapered endgame `TargetBuffer`
- **Server rule:**
  - `ContractService.submitContract` caps `durationTicks <= max(1, min(playingTicks, floor(playingTicks * frac)))` (`ContractService.java:80-89`) — contracts are explicitly allowed to have `endTick > playingTicks` (`docs/GAME_MANUAL.md:184`).
  - On tick `T`, `SimulationEngine.tick` runs `processDeliveries` (`L139`) → `processSupplierQueue` (`L140`) → `expireContracts` (`L141`, expiring any ACTIVE contract with `tick >= endTick`, `L333`) → `simulateShopping` (`L143`) → `finishGame` (`L147-149`).
  - `ScoringService.computeScoreBreakdown` adds `ContractRefundCalculator.calculate(c, T, penalty)` for every still-`QUEUED`/`ACTIVE` contract (`ScoringService.java:66-76`). For an ACTIVE contract, `remainingTicks = max(0, durationTicks - (T - startTick))` (`ContractRefundCalculator.java:15-18`) and refund is `remainingTicks * offeredPrice * qty * (1 - penalty/100)` (`L19-24`).
  - Leftover shelf inventory at `T` is scored at `cMin` (`ScoringService.java:58-65, 156-163`), not `cEff` or the actual supplier price paid.
- **What `spicebot` does today:**
  - `spice.go:652-655` clamps `dur = int(T - t)` near the end so `endTick == T`. Then `spice.go:552` cancels that contract at `t = T - 1` (`c.EndTick <= T`), **dropping tick `T`'s delivery completely**! And `spice.go:642` stops ordering at `t >= T - 2` (`continue`).
  - `spice.go:646` keeps `TargetBuffer = 0.5` all the way to `t = T - 3`, holding `~0.5 * forecast` unsold units on the shelf at `t = T` that were bought at `cEff > cMin` (or from a `22–24` supplier) but scored at `cMin`.
- **Improvement:**
  - For orders placed when `T - t + 1 <= D` (and `t <= T - 2`), set `dur = T - t + 1` so `endTick = T + 1 > T`. It activates at `t + 1`, delivers on **every tick including `T`** (`k = T - t - 1` deliveries), does **not** expire on tick `T`, and automatically receives `remainingTicks = 2` refund (`2*(1-p)*c`) in `ScoringService`. Net cost per delivery is `(k + 2p)/k * c` (identical to cancel-and-roll, without sacrificing tick `T`!).
  - Taper `TargetBuffer` linearly to `0` across the last `D` ticks so shelves drain near `0` at tick `T` instead of paying `cEff` for stock scored at `cMin`.
- **Worked example (Default map):** Two stores selling `~120` units/tick each (`240` total) at `p* ≈ 43`, `c ≈ 19`: recovering 1 full tick `T` delivery across both stores earns `240 × (43 - 19×1.1) ≈ +5,300`; capturing the `0.6 × c` refund edge on final-`D` deliveries (`240 × 11.4 ≈ +2,700`); plus avoiding `~120` leftover units bought at `~23 × 1.15 = 26.5` and scored at `18` saves `~1,000–4,000` (larger on high-price/high-spread maps) → **+10k to +22k** total.
- **Map-independent formula:**
  - `dur = min(D, T - t + 1)` for `t <= T - 2` (requires `dur >= 3`).
  - `effBuffer = TargetBuffer * clamp(float64(T - t - 2) / float64(D), 0, 1)`.
- **Effort / Risk:** **S** / Low (note: relies on `T` being accurate; if `PlayingTicks == 0`, `probeDuration` recovers `D` and estimates `T = D / DurationFraction`, `spice.go:154, 657-670`).

#### Gap 3 — Auction sniping vulnerability, 100 ms polling lag, and cooldown dead-zone
- **Server rule:** Hard deadline with no extension (`AuctionService.java:97, 173, 197, 209-213`), 250 ms SSE poll (`SimulationEngine.java:225-231, 255`, `GameProperties.java:27`), 500 ms per-team cooldown consumed even on rejected bids (`AuctionBidFilter.java:65-73`, `AuctionBidLimiter.java:34-54`).
- **What `spicebot` does today:** `auctionLoop` polls every 100 ms (`spice.go:166`), adds `+50 ms` on top of cooldown (`spice.go:276`), trusts raw local wall clock `a.EndsAtEpochMs - now.UnixMilli()` (`spice.go:240`), and `storeFactor` ignores `"sniper"` (`spice.go:460, 839-848`).
- **Improvement & worked numbers:** Detailed in **Part 2** below (**+30k to +90k** against sniper-heavy lobbies).
- **Effort / Risk:** **M** / Low–Med.

#### Gap 4 — Time-invariant `Undercut` & over-reactive `priceMult` (no late-game harvest, ignores solo-zone dilution)
- **Server rule:**
  - Rating delta per tick is `fulfillmentDelta + Σ(zoneSold/totalSold) * ((zoneAvg - yourPrice)/zoneAvg) * ratingDeltaScale` (`SimulationEngine.java:519-545`), clamped to `[0.5, 5.0]` (`GameProperties.java:50-52`).
  - Zones with `< 2` selling stores contribute **0** price delta (`SimulationEngine.java:552`).
  - Customer share in a zone is `pop * r_i / Σ r_j` (`SimulationEngine.java:394-396`). Therefore, a rating gain `+Δr` at tick `t` pays a stream of extra profit over `(T - t)` remaining ticks, whereas undercutting costs margin **this tick** on every unit sold.
- **What `spicebot` does today:**
  - Applies the same `Undercut` on tick 5 as on tick `T - 5` (`spice.go:613-615`), even when too few ticks remain for a rating gain to pay back the lost margin.
  - Marks `shared = true` if **any** served zone has a rival (`spice.go:751-753`), even when most customers come from a solo monopoly zone.
  - Steps `m *= (1 - PriceStep)` on *any* tick with `rating < prevRating` (`spice.go:896-898`), allowing a `warrior` persona (selling at `1.02 * cEff`) to drag us down toward `MinPriceMult = 0.65`. Live `night1` tuning (`tools/results/night1/analysis/params_effect.md`) already shows `PriceStep` has the 2nd strongest correlation with rank (`r = +0.773`: low `PriceStep` 0.012–0.025 averaged rank `2.42` vs high `0.042–0.070` at rank `4.06`).
- **Improvement:**
  - Compute the store's **shared-customer fraction** `sharedFrac = sharedCust / totalCust` inside `customers()` (`spice.go:730-768`), and scale `Undercut` by `sharedFrac * clamp((T - t - harvestTicks) / float64(T), 0, 1)` (e.g., taper undercut to `0` over the final 25% of ticks so the bot harvests its earned rating at `p*`).
  - Only step `priceMult` down when `prevRating - rating > eps` (ignore tiny `< 0.003` wobbles) and bound downward chasing when `rating` is already high (`rating >= 0.9 * maxRating`) or near the end of the game.
- **Worked example (Default map):** Two stores selling `120` units/tick each at `p* = 43` vs `5%` undercut (`40.8`) over the final 50 ticks of a 200-tick game: harvesting at `p*` instead of undercutting gains `~2.2 × 240 × 50 ≈ +26k` directly, and avoiding a `warrior`-induced `priceMult` spiral (from `43` down to `30`) saves `~50k+` → **+25k to +70k**.
- **Map-independent formula:** `effUndercut = Undercut * sharedFrac * max(0, (float64(T-t) - harvestFrac*float64(T)) / float64(T))`, where `sharedFrac = Σ_{z: owners(z)>1} cust(z) / Σ_z cust(z)`.
- **Effort / Risk:** **M** / Low–Med.

#### Gap 5 — `ZONE_PARALLEL` auction blind spots
- **Server rule:**
  - When `auctionStrategy == ZONE_PARALLEL`, groups of stores open simultaneously (`AuctionService.java:55-89`).
  - Bids do not reserve cash/slots across open rounds; rounds close in **descending order of leading bid** (ties by earliest timestamp, `AuctionService.java:60-69`).
  - If the top bidder hits `maxStores` or lacks cash, `closeRound` awards the store to the next eligible bidder (`winOutcome = "FALLBACK"`), **while still broadcasting `currentLeader` = the original highest bidder** (`AuctionService.java:126, 139-147`, `docs/GAME_MANUAL.md:92`).
- **What `spicebot` does today:**
  - `game/state.go:101-108` unconditionally sets `RoundWinners[a.StoreName] = a.CurrentLeader` and increments `WonStores` if `CurrentLeader == TeamName` — **wrong on `FALLBACK`**.
  - `spice.go:187-191` loops over `snap.ActiveAuctions` (Go map = random order) so a single global 500 ms cooldown (`spice.go:276`) gets spent on a random weak store instead of the best store in the batch.
  - `spice.go:315-320` counts `leadingElsewhere` against `slotsLeft`, stopping us from bidding on a vastly better store in the same batch when we happen to hold a $1 lead on a weak store.
- **Improvement:**
  - On `CLOSED` events with `winOutcome == "FALLBACK"`, trigger `refreshWorld` and resolve true owners from `w.Stores`.
  - Sort `snap.ActiveAuctions` by descending `maxBid(snap, a) - a.CurrentHighBid` before calling `maybeBid`, and in multi-round batches allow bidding on a store whose value beats the weakest store we currently lead (knowing descending-bid close order awards our higher bid first!).
- **Worked example (Default map):** `0` in `SEQUENTIAL`, **+40k to +150k** if organizers switch to `ZONE_PARALLEL` (prevents winning 0 or wrong stores and miscounting `slotsLeft`).
- **Map-independent formula:** Sort open rounds by `netSurplus(a) = maxBid(a) - a.CurrentHighBid` descending; if `len(ActiveAuctions) > 1`, only count `leadingElsewhere` for rounds whose `CurrentHighBid > a.CurrentHighBid` (since higher bids settle first).
- **Effort / Risk:** **S–M** / Low.

#### Gap 6 — Fixed `ChunkQty = 50` risks hitting the 5,000-contract cap on long games
- **Server rule:** `ContractService.java:98-108` (`README.md:480`) enforces `maxLiveContractsPerTeam = 256` and `maxContractsPerTeam = 5,000` (cumulative since reset, including cancelled/expired), returning `429 CONTRACT_LIMIT`.
- **What `spicebot` does today:** `spice.go:660` chunks every order into `ChunkQty = 50` (`params.go:72`). With 2 large stores (`need ~ 150–250/tick`), smoothing submits 2–5 contracts per tick across `T = 1,800` ticks (the README's custom example, `README.md:127`) → **3,600–9,000 contracts**, hitting `429 CONTRACT_LIMIT` and completely stopping supply!
- **Improvement:** Scale effective chunk size dynamically from `T`, `D`, and store demand: e.g. allow at most `~0.5 * 5000 / (nStores * (T / max(1, D-2)))` chunks per renewal cycle, or simply use `min(need, freeSupplierCap)` when the supplier is uncontested (only chunking down to `ChunkQty` when a supplier is tight/queued!).
- **Worked example:** On `T = 200`, harmless; on `T = 1,800` (`README.md:127`), avoids total supply lockout (worth **+500k+** in a long competition game).
- **Map-independent formula:** When `supplier.free >= need`, submit 1 contract of size `need` (instead of `ceil(need/50)` contracts); only split into `ChunkQty` when `need > supplier.free` or `full == true`.
- **Effort / Risk:** **S** / Very Low.

#### Gap 7 — Auction `maxBid` ignores own-store cannibalization & monopoly-completion bonus
- **Server rule:** `SimulationEngine.java:390-396` splits zone `z` customers across all owned stores in `z`. If you already own 1 of 2 stores in zone `z`, winning the 2nd store gives you **100% of `z`** AND eliminates price-rating competition in `z` (`SimulationEngine.java:552`), whereas adding a 2nd store to a 4-store zone cannibalizes your own 1st store (`2/4 - 1/3 = 1/6` marginal share instead of `1/4`).
- **What `spicebot` does today:** `spice.go:360-375` counts `ownedSeen[z]` without distinguishing our own stores from rival stores, so it overbids for a store that cannibalizes our existing store in a crowded zone and undervalues a store that locks up a 2-store monopoly zone.
- **Improvement:** Compute `Δcust = totalExpectedCust(myStores ∪ {a}) - totalExpectedCust(myStores)` using the same `rivals` model, plus a monopoly-margin factor `((p* - cEff) / (p*_undercut - cEff))` on zones where winning `a` leaves `0` rivals.
- **Worked example (Default map):** Avoiding self-cannibalization in a 4-store zone (`450` pop: marginal `75` cust instead of `112`) or locking up a 2-store zone (`+5%` monopoly price margin) is worth **+15k to +45k** over 200 ticks.
- **Map-independent formula:** `Δcust(a) = Σ_{z ∈ zones(a)} pop(z) * [(myIn(z)+1)/(1 + myIn(z) + rivalIn(z)) - myIn(z)/(myIn(z) + rivalIn(z))]` (with `0/0 = 0`).
- **Effort / Risk:** **M** / Low–Med.

#### Gap 8 — `computeEcon` prices off `cMin` rather than actual marginal supplier cost
- **Server rule:** Demand reservation price `R = k * W` uses the **mean** listed supplier price `W` (`SimulationEngine.java:351-355, 428-430`), while profit-maximizing price `p* = (R + c_actual) / 2` depends on the **actual marginal wholesale price** you pay for the next unit.
- **What `spicebot` does today:** `spice.go:130-131` always sets `e.cEff = e.cMin * costFactor(...)`. If the cheapest suppliers are full and we are buying from a `24` supplier (or paying `QueueOverbid`), `p*` is computed from `18` instead of `24`.
- **Improvement:** Compute `cMarg` as the capacity-weighted average price of the cheapest available `need` units in `sups` (or our current active contracts' weighted `OfferedPrice`) and use `cMarg` in `e.cEff` for `p*` (while keeping `e.cMin` for `ScoringService` endgame inventory value!).
- **Worked example (Default map):** `cMin = 18` vs `cMarg = 24`: `p*` shifts from `43` to `46.5` (+3.5/unit); profit `(p - c)*q(p)` increases by `~2%` on contested ticks (**+4k to +12k**, higher on maps with wide supplier price spreads).
- **Map-independent formula:** `cMarg = Σ(qty_i * price_i) / Σ qty_i` across active + newly ordered contracts; `p* = (R + cMarg * costFactor) / 2`.
- **Effort / Risk:** **S** / Low.

#### Gap 9 — `DemandEstimator` is off by default, starved of price variance, and uses truncated `int(cust)`
- **Server rule:** `demandPerCustomer` (`d`) and `demandElasticityK` (`k`) are configurable per game (`GameProperties.java:55, 71`) and are **not** returned by `GET /game/state` (`docs/GAME_MANUAL.md:25`).
- **What `spicebot` does today:** `LearnDemand` defaults to `false` (`params.go:79`); `DemandEstimator.Estimate()` requires `varP > 0` (`estimator.go:98-100`), which never happens on a solo store holding constant `p*`; and `spice.go:604` passes `int(cust)` (truncating instead of `int(math.Round(cust))`) and uses `prevDel1` even if shelf capacity clipped the delivery (`spice.go:603, 1020-1026`).
- **Improvement:** If organizers don't announce `(d, k)`, enable `LearnDemand`, fix `int(math.Round(cust))` and `min(prevDel1, shelf - prevInv)`, and run a tiny 2-tick `±max(2, round(0.05*p*))` probe on tick 4–5 so OLS immediately gets clean variance and locks onto true `(d, k)` by tick 15.
- **Worked example:** `+0` when defaults (`d=1.5, k=3`) apply; **+50k to +200k** if organizers change `k` to `2` or `5` or `d` to `0.8` or `3.0`!
- **Map-independent formula:** Probe `p_probe = p* ± max(2, round(0.05 * R))` on 2 unrationed early ticks; fit `sold / round(cust) = d - (d/k)*(p/W)`.
- **Effort / Risk:** **M** / Med (bad OLS fit could distort `p*` if not clamped — `adoptDemand` already bounds `[0.5×, 2×]` prior, `spice.go:1031`).

#### Gap 10 — Unused optional API signals (`queuedQuantity`, LOBBY `GET /stores/{id}`)
- **Server rule:**
  - When `exposeQueuedDemand` is enabled, `GET /suppliers` includes `queuedQuantity` (`GameController.java:186-206`, `docs/GAME_MANUAL.md:211`).
  - `GET /stores/{id}` returns `shelfCapacity` during LOBBY (`GameController.java:139`, `docs/GAME_MANUAL.md:80`).
- **What `spicebot` does today:** `client.Supplier` (`types.go:105-113`) omits `QueuedQuantity`, and `spicebot` never calls `GET /stores/{id}` in LOBBY.
- **Improvement:** Parse `QueuedQuantity int` on `Supplier`; when all suppliers are full (`spice.go:664-674`), pick the supplier minimizing `PricePerUnit` among those with lowest `QueuedQuantity / CapacityPerTick` instead of blindly piling into `cheapest(sups)`. Optionally sample `GET /stores/{id}` in LOBBY so `uAvg` reflects real average shelf capacity.
- **Worked example:** **+3k to +15k** when `exposeQueuedDemand` is ON or on skewed-shelf maps.
- **Map-independent formula:** Queue score `s.PricePerUnit * (1 + alpha * float64(s.QueuedQuantity)/float64(max(1, s.CapacityPerTick)))`.
- **Effort / Risk:** **S** / Very Low.

#### Gap 11 — Multi-zone integer rounding in rationing near `fulfillmentTarget = 0.8`
- **Server rule:** `SimulationEngine.java:432-436` computes `willing = Math.round(pools[i] * fraction)` independently per zone, then `computeFulfillmentDelta` (`L508-517`) penalizes `< 0.8` at `2.5×` the reward slope (`0.05` vs `0.02`).
- **What `spicebot` does today:** `spice.go:632` computes `ceil(R * (1 - avail / maxDemand))` using total `maxDemand`. On a 2–3 zone store with low `avail`, upward rounding in each zone can make `Σ willing > avail`, nudging `fulfilled` below `1.0` (or `< 0.8` when `avail` is very small).
- **Improvement:** When rationing (`avail < forecast`), use `effAvail = max(0, avail - len(servedZones))` inside `ceil(R * (1 - effAvail / maxDemand))` so per-zone `Math.round` never causes an accidental stockout penalty.
- **Worked example:** Saves 1–3 stockout penalties on tight ticks (**+2k to +6k** via preserved rating).
- **Map-independent formula:** `p_rat = ceil(R * (1 - max(0, avail - nServedZones) / max(1, maxDemand)))`.
- **Effort / Risk:** **S** / Very Low.

#### Gap 12 — Delayed `setOpeningPrices` on the last auction round
- **Server rule:** Goods with no price set sell for **0** (`SimulationEngine.java:427`, `docs/GAME_MANUAL.md:226`).
- **What `spicebot` does today:** `setOpeningPrices` runs every 2 seconds in `auctionLoop` (`spice.go:179-183`), which exits immediately once `PLAYING` begins (`L176-178`). A store won in the last round isn't priced until Tick 1's `OnTick` (`spice.go:639`).
- **Improvement:** Call `setOpeningPrices` immediately when `OnClosed` fires with `winner == TeamName`.
- **Effort / Risk:** **S** / Very Low (pure safety net).

---

## Part 2: Beating Sniper Bots

### Why Sniping Works (from `game-server` source)

Four exact server mechanics combine to give late-jumping snipers a structural edge:

1. **Hard deadline with zero anti-snipe extension (`AuctionService.java:97, 173, 197, 209-213`):**
   - `round.setEndTime(start.plusSeconds(duration))` is fixed at round open and never extended on late bids (`docs/GAME_MANUAL.md:86`: *"deadlines never extend"*).
   - `placeBid` checks `!clock.instant().isBefore(endTime)` (`AuctionService.java:210`), so a bid arriving even **5 ms before `endTime`** is accepted and wins immediately.
2. **Up to 250 ms SSE broadcast lag (`SimulationEngine.java:213-231, 252-257`, `GameProperties.java:27`):**
   - `AuctionService.placeBid` saves the bid to DB (`AuctionService.java:203`) but does **not** push an SSE event directly.
   - Other bots only see the new high bid on the next `auctionTick()` poll (`auctionPollIntervalMs = 250 ms` default, `GameProperties.java:27`).
   - Add HTTP RTT (~5–50 ms) + `spicebot`'s own **100 ms** `auctionLoop` ticker (`spice.go:166`), and a rival takes **150–400 ms** just to *learn* a sniper has bid!
3. **500 ms global bid cooldown consumed even on rejected bids (`AuctionBidFilter.java:65-73`, `AuctionBidLimiter.java:34-54`, `GameProperties.java:30`):**
   - `AuctionBidFilter` charges `limiter.retryAfterMs(team.getId())` *before* checking if the bid is valid (`L65`). Even a `400 BID_TOO_LOW` burns a full **500 ms** cooldown!
   - A normal bot (`spicebot:C`: `SnipeFrac = 0.5`, `BidStep = 0.1`, `spice.go:249-260`) enters early, inches the bid up in small `+10%` steps, and frequently places a bid around `left ≈ 550–800 ms` — locking itself out on its `550 ms` cooldown (`spice.go:276`) right through the closing window!
   - Meanwhile, the sniper (`persona=sniper`: `SnipeFrac = 0, LastShotJump = 0.6`, `params/persona.go:11-13`) stays silent until the final window (keeping the base price low!), then fires a `+60%` jump inside the last `~350 ms`. By the time the next 250 ms SSE poll reaches other bots, the round has either closed or their own concurrent `+10%` bid fails with `BID_TOO_LOW` and locks them out for 500 ms.
4. **No reaction in `spicebot` (`spice.go:460, 839-848`):**
   - Even though `learn/profiler.go` now reliably classifies snipers (`LateFrac >= 0.63`), `spice.go:460` only counts `label == "shark"`; `storeFactor` does nothing when `snipers > 0`.

---

### Three Concrete Anti-Sniper Counters

#### Counter 1 — Cooldown-Aligned Event-Driven Counter-Snipe (Fix the Structural Lag)
- **How it works:**
  1. **Wake immediately on SSE `auction` events** (signal a buffered channel from `game.State.Apply` into `auctionLoop` instead of waiting on a 100 ms ticker, `spice.go:166`), cutting reaction lag by up to 100 ms.
  2. **Calibrate server clock offset** on the first round-open event (`clockOffsetMs = (a.EndsAtEpochMs - roundDurMs) - nowMs`, refreshed conservatively with EWMA) and measure HTTP RTT on `PlaceBid` so `left` is accurate even if the host clock drifts.
  3. **Cooldown dead-zone guard:** Never place a small incremental bid when `left` is in `(cooldown + latencyMargin, 2*cooldown + latencyMargin]` — doing so locks you out during the closing window! Wait until off-cooldown inside the final `cooldown` window, and fire your final shot at `left <= rttMs + FinalShotLeadMs` (or immediately on receiving a sniper's SSE event inside the final `cooldown` window) using `SniperLastJump` (e.g., `0.65`, capped by `maxBid`).
- **Expected gain:** **High (+25k to +65k vs snipers)**. Eliminates the sniper's free steal window without overpaying when no sniper competes.
- **Risk (including vs non-snipers):**
  - If `FinalShotLeadMs` is too tight and server load/network jitter spikes, bids can land after `endTime` (`409 ROUND_EXPIRED`). Mitigate by sizing lead time to `max(150 ms, 3*ewmaRttMs)`.
  - Against non-snipers: **purely beneficial** (also reduces wasted cooldowns and improves price discipline against sharks/default).
- **Params needed:** `FinalShotLeadMs` (`120–300 ms`), `SniperLastJump` (`0.40–0.85`), `DeadZoneBufferMs` (`50–150 ms`).
- **Short tournament test:** 12 games (4 rotated seats × 3 seeds, 200 ticks, test at BOTH `auction=2s` and `auction=10s`): 6 games in `mix_sniper` (1 candidate vs 2 `sniper`, 2 `shark`, 3 `spicebot:C`) + 6 games in `mix_default` (1 candidate vs 7 `spicebot:C`). Success criterion: candidate beats baseline `spicebot:C` on mean rank in `mix_sniper`, matches or beats in `mix_default`, and keeps `ROUND_EXPIRED` rate `< 2%`.

#### Counter 2 — Pre-emptive "Anti-Snipe Wall" on Must-Win / High-Value Stores
- **How it works:**
  - When `snipers > 0` (from live `Profiler` or `--memory`) and the current store is high-value (`rel >= AMidRel`) or a needed slot, do **not** hand the sniper a cheap base price to jump `+60%` over.
  - Instead, on our last pre-closing shot (timed just after the dead zone, at `left ≈ cooldown + 100 ms` if we want a follow-up, or `left ≈ FinalShotLeadMs` for a single sealed shot), jump directly to `wall = clamp(SniperWallFrac * maxBid, currentHigh + step, maxBid)` (e.g. `SniperWallFrac = 0.70–0.85`).
  - Because `wall` is already close to true value, a sniper jumping `+60%` either exceeds its own ceiling (so we win cleanly) or is forced to overpay above `0.85 * maxBid` (draining its working capital).
- **Expected gain:** **Medium–High (+20k to +55k vs snipers on top stores)**. Directly neutralizes cheap `+60%` steals on the map's best zones.
- **Risk (including vs non-snipers):**
  - **Overpayment risk** if `snipers` is a false positive or if snipers are already full/not contesting this store: we might pay `0.75 * maxBid` when `0.30 * maxBid` would have won.
  - Mitigate strictly by: (a) counting only **non-full** snipers (`s.prof.Label(team, capStores) == "sniper"`, which automatically becomes `"full"` once they hit `capStores`), and (b) only applying `SniperWallFrac` on high-`rel` stores (`rel >= AHighRel` or `slotsLeft == 1`).
- **Params needed:** `SniperWallFrac` (`0.55–0.90`).
- **Short tournament test:** 12 games (200 ticks, `auction=10s` — critical because `2s` rounds cap bid prices artificially low!): 6 games in `mix_sniper` (1 candidate vs 3 `sniper`, 2 `shark`, 2 `spicebot:C`) + 6 games in `mix_naive` (1 candidate vs 7 `playbot-fixed`). Check both mean rank/score AND average auction price paid per store (must not bloat price paid in `mix_naive`).

#### Counter 3 — Sniper-Aware Store Selection & Early Cash-Drain Baiting (`storeFactor` Extension)
- **How it works:**
  - Extend `storeFactor` (`spice.go:839-848`) to take `snipers int` (active, non-full snipers) alongside `sharks int`:
    1. **Avoid sniper magnets early (`SniperAvoid`):** Just like `SharkAvoid` (our strongest positive signal in live `night1` tuning at `r = +0.877`), when `snipers > 0 && rel >= AHighRel && roundsLeft > 2*slotsLeft`, scale down our ceiling by `SniperAvoid` so we don't bleed cash fighting snipers for Store #1, and instead scoop up undervalued tier-2 stores cheaply.
    2. **Safe early baiting (`SniperBaitFrac`):** On contested top stores early in the auction, place one early/mid bid up to `min(maxBid, SniperBaitFrac * maxBid)` (e.g. `0.45 * maxBid`) before the snipe window. Because `bait <= maxBid`, we are happy if we win it at `0.45 * maxBid`; if a sniper snipes over it (`+60%`), they pay `>= 0.72 * maxBid`, burning their cash early so they cannot contest later stores!
- **Expected gain:** **Medium (+15k to +40k)**. Very robust across 8–20 team lobbies where fighting head-to-head on the single best store is negative-EV.
- **Risk (including vs non-snipers):**
  - Low risk if `SniperBaitFrac <= 0.50` (never bids above profitable value) and `SniperAvoid` only activates while `roundsLeft > 2*slotsLeft`.
  - If the entire field consists of snipers and sharks, avoiding too many early stores could force us into weaker late stores — mitigate by keeping `SniperAvoid` moderate (`0.60–0.80`) and disabling it once `roundsLeft <= 2*slotsLeft`.
- **Params needed:** `SniperAvoid` (`0.40–1.00`), `SniperBaitFrac` (`0.30–0.55`).
- **Short tournament test:** 12 games (200 ticks, `auction=5s` and `10s`) in `mix_b_sparring` (`2× shark, 2× sniper, 1× hoarder, 1× warrior, 1× default`) and `mix_c_default` (`7× default`); measure candidate mean rank, candidate cash left after auction, and sniper mean score (should drop when baiting works).

*Recommended combination:* Implement **Counter 1** unconditionally (pure structural fix) + **Counter 3** (`SniperAvoid` + `SniperBaitFrac`) as the default multi-opponent policy, and optionally add **Counter 2** (`SniperWallFrac`) only when `roundsLeft <= 2*slotsLeft` (late auction must-win stores).

---

## Part 3: Top 5 Changes Before Competition (In Order)

1. **Credit cancelled contract capacity before ordering and greedily fill partial free capacity in `cheapestFree` (`spice.go:512, 558-563, 788-798`)** — instant margin savings on every contested/roll tick in ~15 lines of zero-risk code.
2. **Use `dur = min(D, T-t+1)` in the final `D` ticks and taper `TargetBuffer` to `0` at endgame (`spice.go:642-658`)** — stops losing tick-`T` deliveries, captures the 80% `ScoringService` contract refund at game end, and avoids buying expensive stock scored at `cMin`.
3. **Make `auctionLoop` event-driven with clock-offset calibration, cooldown dead-zone avoidance, and sniper counters (`SniperAvoid` + `SniperLastJump`, `spice.go:165-193, 240-276, 839-848`)** — closes the 100 ms ticker and cooldown timing gaps that currently hand top stores to snipers at a discount.
4. **Scale `Undercut` by shared-zone customer share and remaining-game horizon while dampening `priceMult` spirals (`spice.go:612-616, 730-768, 886-902`)** — lets the bot harvest earned ratings at `p*` in the final ~25% of ticks and stops `warrior` rivals from dragging prices down (directly supported by `night1`'s `PriceStep r = +0.773`).
5. **Harden `ZONE_PARALLEL` auction handling (`FALLBACK` owner refresh, surplus-sorted bidding) and avoid unnecessary `ChunkQty = 50` splitting when suppliers have free capacity (`game/state.go:101-108`, `spice.go:187-191, 660`)** — protects against competition-day organizer configs (`ZONE_PARALLEL` or `1,000+` tick games hitting the 5,000-contract limit).
