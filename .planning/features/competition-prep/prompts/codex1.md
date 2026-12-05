# Codex 1: supply and contracts

Branch: `feat/codex1-supply`. You own `spicebot/internal/strategy/supply.go` (function `orderStock` and helpers `cheapestFree`, `cheapest`, `offerPrice`, `queueChunk`, `endgameDur`, `taperBuffer`).

Read `AGENTS.md` fully first, then `.planning/competition-strategy-design.md` (Romanian, approved design). Work on your own branch from `spicebot-local`. Stay inside the files you own (AGENTS.md table). Hardcode nothing about the map: every number comes from live API data; new tunables go at the END of `Params` in `internal/params/params.go` with your prefix and a default that keeps current behaviour (feature off or identical). TDD: a test for every new pure function. Before each commit: `cd spicebot && go vet ./... && go test -race ./...`. Small commits, clear messages. Do not push unless your human says so. When done, write a short summary (what, flags added, tests, risks) at the end of your prompt file.

## Tasks, in order (each behind a `Sup*` param/flag)
1. **Capacity credit (gap 1):** OnTick reads suppliers before it cancels contracts, so cancelled ACTIVE contracts still count as used. Credit their `QuantityPerTick` back to the supplier's free capacity (pass the cancelled set into `orderStock` or adjust `sups` once; minimal wiring change in `spice.go` OnTick is allowed).
2. **Order splitting:** `cheapestFree` skips a supplier unless it has the whole chunk free. Take `min(need, free)` from the cheapest supplier with any free capacity, spill the rest to the next cheapest.
3. **Contract count (gap 6, item 4):** ChunkQty is a fixed unit count. Make chunking scale with need and game length, and keep projected contracts per team well under the server limits (5,000 total, 256 live; read from the README/API, not hardcoded where the API exposes them). When a supplier has room for the whole need, submit one contract.
4. **Supplier queue at tick 1 (design 3b):** detect a rush (supplier usedCapacity jumps, our contracts stuck QUEUED) and offer slightly above list price to be activated first (queue order = highest offeredPrice). Cap the premium by margin (we sell at about 2x cost). When there is no rush, offer list price.
5. **Contract duration loop (design 3):** rivals grab capacity early → sign from tick 1 as long as the cash reserve allows; keep ACTIVE contracts (they cannot be pushed out). Nobody rushing → shorter contracts, more free cash.
6. Never let end-of-tick stock + active deliveries exceed shelf capacity (overflow is discarded).

Coordinate with Claude: the cash reserve for stock (design section 2) is computed on the auction side; expose a pure function in supply.go `stockReserve(...)` that estimates cash needed for the first contract of a store from suppliers + shelf + D, so the auction can call it.

## Git steps (exact)
```
git fetch origin
git checkout -b feat/codex1-supply origin/spicebot-local   # or, if the branch exists: git checkout feat/codex1-supply && git merge origin/spicebot-local
# ... work, test, commit ...
git push -u origin feat/codex1-supply
```
Then open a pull request from `feat/codex1-supply` into `spicebot-local` on GitHub. Claude reviews it before merge.
## Codex 1 implementation

- `SupCreditCancelled` credits capacity released by confirmed cancellations against a fresh supplier snapshot. `SupSplitOrders` takes partial capacity in price order. `SupContractBudget` bundles orders and paces submissions using a fraction of the server's documented total and live limits.
- `SupRushThreshold` detects a rise in supplier utilization and treats our queued contracts as continued pressure. `SupRushPremium` caps the increase above list, with a second cap based on the store's selling price. `SupQuietDuration` uses a fraction of the available duration in quiet periods. `SupProtectShelf` reserves space for outstanding deliveries even if sales stop.
- All options default to off. The auction can call `stockReserve` with its first-contract duration and safety multiplier. The auction still owns bid valuation and when to apply the reserve.
- Supply coverage includes cancellation credit, a split across two suppliers, the rush and margin caps, contract pacing, the shelf reservation, and the stock reserve. The contract total is tracked in the bot process. The server still enforces the real limit after a restart or if its configuration differs.
