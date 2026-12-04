# Sparring bots and opponent scenarios (draft for review)

Owner of sections 1 to 6: Claude. Section 7 belongs to Antigravity (critique, missing scenarios, test plan).
Goal: decide which opponent behaviours we must be ready for, build sparring bots that play them,
then design the adaptive bot against those sparring bots.

Competition facts (from Ancusi): sequential auction, about 500 ticks per game, 3 games, each on a different map.
Standing rule: nothing about the map is hardcoded. Default-map numbers appear only as labelled examples.

---

## 1. Mechanics that decide who wins (checked in the server source)

| # | Mechanic | Where | Why it matters for opponents |
|---|----------|-------|------------------------------|
| M1 | Score = cash + inventory (valued at the cheapest supplier price) + refundable contract value. Stores are worth nothing at the end. | ScoringService | Whatever we pay in the auction is gone for good. A store only pays off through trading profit. |
| M2 | Customers in a zone are split between owned stores by rating share: `pop × rating / sum(ratings)`. | SimulationEngine ~L390 | Two stores in one zone fight over the same customers. Rating is the weapon. |
| M3 | Willing demand = pool × max(0, 1 − price / (k × wholesale)). | SimulationEngine ~L430 | A price war lowers everyone's margin but raises volume. Gougers sell almost nothing. |
| M4 | Rating changes every tick: fulfillment (sold/willing) plus a price term `(zoneAvg − ourPrice)/zoneAvg × scale`, counted only when 2+ stores sold that product in the zone. | updateRatings | Being cheaper than the zone average and never running out raises rating, which raises customer share (M2). Alone in a zone means no price term. |
| M5 | Supplier capacity is shared by all teams. A contract that doesn't fit stays QUEUED and expires at its end tick. | ContractService, queue code | A team that locks up the cheap supplier's capacity starves everyone else. |
| M6 | QUEUED contracts activate in order of **offeredPrice, highest first**, and offeredPrice may be above list. | SimulationEngine ~L315 | Paying slightly over list jumps the queue. This is the counter to a hoarder. |
| M7 | Contracts are prepaid; duration is capped (we probe the cap); live contracts per team are capped; cancelling refunds part. | ContractService | Cash limits how much capacity anyone can lock. Long contracts lock capacity for longer. |
| M8 | Auction: one store per round, hard close, bid cooldown, max stores per team, min/max bid, all from `auctionSettings`. | AuctionService | Everyone sees every bid. Teams that fill up leave later rounds cheap. |

Open questions for Antigravity to check in the code: the fulfillment delta formula (`computeFulfillmentDelta`), whether
a team that ends with zero stores is DNQ, and what happens to a QUEUED contract's money when it expires.

## 2. Situation axes (what changes between games)

All of these are measurable at runtime, before or during the auction.

- **Competition ratio** = teams × maxStoresPerTeam / number of stores. Above 1, stores run out and the late rounds are contested. Below 1, patience gets cheap stores.
  (Default map example: 8 × 2 / 24 = 0.67.)
- **Game length T** (from the contract-duration probe, or announced). Short games: auction spend can't be recovered. Long games: rating compounding dominates.
- **Cash pressure** = starting balance / (cost to stock a store for one contract length). Decides whether we can afford long contracts and still bid.
- **Supply tightness** = total supplier capacity per tick / total zone demand per tick. Tight supply makes M5/M6 the main battlefield.
- **Zone overlap**: stores per zone and zones per store. Lots of overlap means rating wars (M2, M4). Isolated stores are mini-monopolies.

## 3. Opponent archetypes

### 3a. Auction behaviour

| Code | Archetype | What it does | Signal we can see | Effect on us | Best response (hypothesis) |
|------|-----------|--------------|-------------------|--------------|----------------------------|
| AS | Shark | Bids high early on the stores with the most customers. | Big jumps, early in rounds, on top-ranked stores. | Top stores become expensive. | Don't fight. Let it overpay, take the next-best stores, and remember it will run out of cash for stock. |
| AN | Sniper | Bids only in the last second. | All bids in the final cooldown window. | Our late bids collide with theirs; price jumps at close. | Bid earlier up to our value, or decide in advance which rounds to skip. |
| AV | Value hunter | Skips early rounds, buys whatever is left cheap. | No bids early, active in the last third. | Competes for the cheap leftovers we might want. | When ratio < 1, wait too. When ratio > 1, the leftovers disappear, so it ends up empty. |
| AB | Zone blocker | Buys 2 stores in the same zone (a monopoly). | Second bid in a zone it already holds. | We can't enter that zone without a rating war. | Avoid that zone, or deny it the second store if the zone is big. |
| AP | Passive or broken | Bids little or never; may end DNQ. | No bids, or only min bids. | Fewer rivals, cheaper stores. | Lower our max bids; buy the best stores cheaply. |
| AM | Mirror | Plays like us. | Bid timing and size similar to ours. | Symmetric fights; seat or order luck decides. | Break ties by targeting a different store tier. |

### 3b. Trading behaviour

| Code | Archetype | What it does | Signal we can see | Effect on us | Best response (hypothesis) |
|------|-----------|--------------|-------------------|--------------|----------------------------|
| TW | Price warrior | Sells near or below cost to grab rating. | Zone avg price drops toward the supplier price; our rating falls. | Our share of customers shrinks (M2), margins vanish. | Match down to our cost floor, never below. If it sells below cost it bleeds cash; outlast it. |
| TG | Gouger | Prices near the reservation price. | Zone avg high; it sells little. | Its rating drops; we gain share. | Price just under the profit-max price; harvest its customers. |
| TH | Capacity hoarder | Locks cheap supplier capacity with long, large contracts. | Supplier usedCapacity full; our contracts stay QUEUED. | We can't restock; stockouts hit our rating (M4). | Offer slightly above list to jump the queue (M6), spread across suppliers, keep a buffer. |
| TL | Lean or stockout-prone | Under-orders and runs out. | Its rating drops after stockouts. | Free customers for us. | Keep stock high in shared zones to catch the overflow. |
| TF | Follower | Copies the zone average price. | Price tracks the zone average one tick late. | Stable; no war. | Sit slightly under it to drift rating up slowly. |
| TD | Endgame dumper | Dumps stock at a low price in the last ticks. | Big price drop near T. | Our endgame sales drop. | Clear our stock earlier, or order less in the final contract cycle. |

## 4. Scenarios to test (each one is a sparring lineup)

Each scenario has a hypothesis we can check: the expected winner and why.
"Ours" means the current best spicebot strategy (C by default).

| ID | Lineup (8 seats) | Context | Expected outcome | What we learn |
|----|------------------|---------|------------------|---------------|
| S1 | ours + 7 sharks | normal | Sharks overpay; we win cheaper stores and finish first if T is long enough to recover. | Whether patience beats aggression, and at which T it flips. |
| S2 | ours + 7 snipers | normal | Final-second bid wars on every round. | Whether sniping or early bidding wins against snipers. |
| S3 | ours + 3 hoarders + 4 ours-mirror | tight supply | Hoarders starve the others; queue-jumping (M6) should save us. | Value of offering over list; supplier spreading. |
| S4 | ours + 3 price warriors in our zones + 4 naive | normal | Rating war. Warriors gain share but lose money. | Our cost floor and how long they can survive. |
| S5 | ours + 2 zone blockers + 5 value hunters | ratio < 1 | Blockers own monopolies; hunters take leftovers. | Whether to deny blockers or avoid their zones. |
| S6 | ours + 7 passive | ratio << 1 | We should get the 2 best stores at minimum bid. | Whether our max-bid logic underbids when rivals are absent. |
| S7 | 8 × ours (mirror) | normal | Coin flip on auction order. | Tie-breaking value; how much store choice matters. |
| S8 | mixed: 2 sharks, 2 snipers, 1 hoarder, 1 warrior, 1 gouger + ours | normal | Closest to a real tournament. | Baseline for the adaptive bot. |
| S9 | S8 at T = 100 and T = 500 | short vs long | Short game: auction spend dominates. Long game: rating dominates. | How the response should scale with T. |
| S10 | S8 with low starting balance | cash-tight | Sharks can't stock their stores. | Cash reserve rules. |

Run each scenario several times with seats rotated (we already saw rankings flip with seat order).

## 5. Sparring bot design

One binary, `sparbot`, built from the spicebot code, with two style flags and an intensity:

```
--auction shark|sniper|value|blocker|passive|ours
--trade   warrior|gouger|hoarder|lean|follower|dumper|ours
--intensity 0..1   (how extreme the behaviour is)
```

Presets map to the archetypes in section 3, so the run script can take seat names like
`shark`, `sniper`, `hoarder`, `warrior` and expand them. All numbers are still derived at runtime
(e.g. a shark's max bid is a multiple of its own computed store value, not a fixed amount),
so the sparring bots also work on any map.

Build order: shark, sniper, hoarder, warrior first (the four that hurt us most if we don't react),
then value hunter, blocker, gouger, lean, follower, dumper.

## 6. What the adaptive bot will need (outline only, built after sparring)

- **Auction profiler:** per team, track bid timing, jump size, stores held and cash left (score minus stock).
  Classify each team as AS/AN/AV/AB/AP during the auction.
- **Store selector:** rank all stores up front; for each upcoming round, estimate its clearing price from the
  remaining bidders' profiles, and spend our 2 slots where value minus expected price is highest.
- **Market profiler:** per zone, track avg price, rivals' ratings and our QUEUED contracts. Classify TW/TG/TH/TL/TF/TD.
- **Responses:** the "best response" column in section 3, switched on by the classification.
- **Cross-game memory:** save team profiles to a file after each game and load them in the next (team names stay, maps change).

---

## 7. Antigravity: critique and additions

Antigravity 2026-12-04 17:57: Part B committed (`tools/tournament.py` with `--servers N`, `--server-jar`, `spicebot:persona=`/`params=` tokens, `persona`+`params_hash` CSV columns; `tools/space.json`; resumable `tools/tune.py` with Phase 1 4-mix random search + Phase 2 League + final top-3 500-tick/10s check; `tools/test_tools.py` 7/7 passing). Verified live on 4 parallel servers (`143.9 games/hr` at 60 ticks, ~48 games/hr est. at 500 ticks) and 17-game `tune.py` dry run (`--ticks 60 --servers 4`, Phase 1 + Phase 2 promotion + Final check + `best.json` & `report.md`, `--persona=True --params=True`). Ready for 10 PM cloud run.
Antigravity 2026-12-04 17:33: Part A committed (`spicebot/internal/learn/estimator.go`, `memory.go`, and `_test.go`; `go vet` & `go test -race ./internal/learn/` 10/10 passing). Starting Part B (`tools/tournament.py` multi-server + persona/params + `tools/tune.py`).
Antigravity update 2026-12-04 16:28

### 1. Code audit of M1–M8 & open questions

- **M1 — Confirmed** (`ScoringService.java:58-76,156-163`): `score = balance + sum(qty * minSupplierPrice) + sum(ContractRefundCalculator.calculate(...))`; auction spend is sunk.
- **M2 — Confirmed** (`SimulationEngine.java:384-398`): `customers = round(pop * rating / totalRating)`, `demandPool = round(customers * demandPerCustomer)`. Unowned stores get 0.
- **M3 — Confirmed + caveat** (`SimulationEngine.java:351-354,423-436`): `wholesale` = unweighted mean of supplier `pricePerUnit`. Demand runs even at 0 stock before first delivery (`L423`); unset price = `0` (`L427`, sells free).
- **M4 — Confirmed + `computeFulfillmentDelta`** (`SimulationEngine.java:508-560`): `fulfilled = sold / demanded` (`0` if `demanded <= 0`). Above `0.8`: `+(fulfilled - 0.8) * 0.02` (max **`+0.004`**). Below: `-(0.8 - fulfilled) * 0.05` (max **`-0.04`**, **10x** reward). Missing nuances: `zoneAvg` is **units-sold-weighted** (`L554-557`, so undercutting pulls `zoneAvg` down), multi-zone deltas weight by `sale.quantity / totalSold` (`L530-533`), clamped to `[0.5, 5.0]` (`L541`).
- **M5 — Confirmed + QUEUED expiry rule** (`ContractService.java:109-125`, `SimulationEngine.java:138-141,277-280,299-346`): Full cost is debited up front (`L109`). A contract still `QUEUED` at `tick >= endTick` is marked `EXPIRED` (`L303-307`) with **zero refund — 100% cash lost** (`ContractRefundCalculator.java:11`). Tick-order traps: `processSupplierQueue` (`L140`) runs *before* `expireContracts` (`L141`), delaying freed capacity by 1 tick; deliveries (`L139`) run before shopping (`L143`) and silently discard shelf overflow (`L277-280`).
- **M6 — Confirmed + 2 caveats** (`SimulationEngine.java:314-327`, `SupplierContractRepository.java:16`): Equal `offeredPrice` ties break **FIFO by `contract.id ASC`**. Fit is **all-or-nothing** (`remainingCapacity >= qty`, `L318`), so smaller lower bids activate ahead of oversized higher bids. Higher offers never displace ACTIVE contracts.
- **M7 — Confirmed + refund arbitrage** (`ContractService.java:80-111,134-171`, `ContractRefundCalculator.java:9-25`): Caps: 256 live / 5,000 total (`application.yml:85-87`). Refund uses `remainingTicks = max(0, durationTicks - (currentTick - startTick))` (`L16-17`), **not** `endTick - currentTick`. Cancelling an ACTIVE contract right after `endTick - 1` still refunds `1.6` ticks (at 20% penalty) AND immediately releases `supplier.usedCapacity` (`ContractService.java:167-171`), bypassing M5's renewal lag.
- **M8 — Confirmed + timing caveats** (`AuctionService.java:152-213`, `SimulationEngine.java:252-257`, `AuctionBidLimiter.java:34-54`): Auction SSE polls every `250 ms` (stale snapshots), and the `500 ms` cooldown applies even to rejected `BID_TOO_LOW` bids.
- **DNQ / competition rule** (`GameService.java:1013-1038,1045-1064`): **Yes — 0 stores = DNQ** (if identified or bid; else DNS). Critically, 3-game competition standings sort **first by worst classification across all games** (`unclassified < DNQ < DNS < DSQ`), then total score. One DNQ loses to every non-DNQ team regardless of points.

### 2. Missed archetypes & scenarios (strong human bots)

- **TC (Cancel-and-roll + Tick-0 opener):** Cancels active contracts at `endTick - 1` to cut `c_eff` and instantly reclaim supplier capacity; submits first contracts at `tick == 0` right after auction close (`SimulationEngine.java:202-206`) for 1 extra delivery tick + FIFO priority.
- **TQ (Chunking queue-jumper):** Splits orders into 25–50 unit chunks to fit partial capacity (M6) and cancels stuck QUEUED chunks after 1 tick (80% refund vs 100% expiry loss).
- **TS (Scarcity pricer + safe opener):** Sets opening price `1,000,000` (zeroes demand even if `k > 3`, `PricingRequest.java:22`) and prices at `ceil(R * (1 - stock / maxDemand))` whenever stock `< willingDemand(p*)` for higher margin + `+0.004` rating.
- **S11 (`ratio > 1` anti-DNQ squeeze):** Section 4 lacks a `ratio > 1` map (e.g. 16 slots vs 12 stores), where late bids spike violently to avoid a fatal cross-game DNQ.
- **S12 (Endgame dumper floor):** Unsold stock scores at `c_min` (`ScoringService.java:58-65`), so optimal endgame price never drops below `(R + c_min)/2`; verifies we don't chase TD below that floor.

### 3. Verdicts on S1–S10

- **S1 (7 sharks):** **Agree (caveat)** — Sharks fail if bids starve working capital, but at `T = 500` a funded shark still recovers hub stores.
- **S2 (7 snipers):** **Agree** — 250 ms poll lag + 500 ms rejected-bid cooldown makes 8-way sniping a `BID_TOO_LOW` lottery; early value bids beat colliding late.
- **S3 (3 hoarders + 4 mirrors, tight supply):** **Disagree** — M6 never displaces ACTIVE contracts, so over-list bidding alone still queues and loses 100% on expiry; survival requires chunking, supplier spreading, and early QUEUED cancellation.
- **S4 (3 price warriors + 4 naive):** **Agree** — Below-cost warriors bleed cash, while break-even warriors (`c_eff + 1`) still crush rating over 500 ticks unless matched to `c_eff` or avoided.
- **S5 (2 blockers + 5 value hunters):** **Partly agree** — Avoid blockers in small zones, but deny their 2nd store in top-population zones to stop runaway monopolies.
- **S6 (7 passive):** **Agree** — Verifies we win the 2 best stores at min bid.
- **S7 (8× mirror):** **Agree** — Isolates seat/order variance and tier diversification.
- **S8 (mixed field):** **Agree** — Best tournament proxy; at `T = 500`, warrior + hoarder dominate variance.
- **S9 (T = 100 vs 500):** **Agree** — Auction spend and `D/(D-1)` markup dominate `T = 100`; rating compounding dominates `T = 500`.
- **S10 (low cash):** **Agree** — At `T = 500` (`D = 50`), one max-`D` contract can exceed low cash, testing duration ramping and reserves.

### 4. Harness (`GTA67/tools/tournament.py`) & `sparbot` contract

- **Runnable now:** S1, S2, S4–S10 (`--playing-ticks`, `--starting-balance`, `--lineup`, seat rotation, `scores.csv`, `ticks.csv`, `stores_ticks.csv`). S3 and S11 run via `--map-id` with uploaded tight-supply / `ratio > 1` map ZIPs (`POST /admin/map/upload`). Adding `sparbot:<preset>` parsing to `tournament.py` takes ~10 lines.
- **Needed from `sparbot`:** Go main at `GTA67/sparbot/cmd/bot` or `./cmd/sparbot`; flags `--server`, `--api-key`, `--auction`, `--trade`, `--intensity` (optional `--preset`, `--seed`); call `GET /teams/me` + `GET /stream` in LOBBY and exit `0` on `FINISHED`; log concise `slog` lines to stderr (no per-bot CSV needed — `tournament.py` captures stderr to `bot_logs/` and logs all ticks via Spectator SSE).

### 5. Top 3 scenarios to test first

1. **S8 (`T = 500` mixed field):** Closest competition proxy; establishes rotated-seat baseline and shows which archetype hurts `spicebot` most.
2. **S3 (Tight supply + hoarders):** Highest catastrophic risk (100% QUEUED expiry loss + `-0.04/tick` stockouts); proves chunking, spreading, and early cancellation.
3. **S4 (Price warriors at `T = 500`):** Unchecked rating erosion over 500 ticks is fatal; validates our cost floor and rating defense before adding profiling *(followed immediately by S11 `ratio > 1` for 3-game zero-DNQ safety).*
