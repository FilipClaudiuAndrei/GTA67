# Spice Rush bot (spicebot): shared context for every AI agent

Read this whole file before you change anything. Codex reads `AGENTS.md`; Gemini/Antigravity read `GEMINI.md`; Claude reads `CLAUDE.md`. The last two only point here, so keep everything shared in THIS file.

SAP hackathon, team of 3 humans + AI agents: Claude, Codex 1, Codex 2, Antigravity. We build **spicebot**, a Go bot for "The Spice Rush" game. About 24 h left (as of Sat 2026-12-05 11:30 Bucharest).

## Competition facts (confirmed)
- **20 teams, 40 outposts (stores)** per map. **Starting cash 100,000.**
- 3 games, each on a **different, unknown map**. About 500 ticks, about 20 min each.
- Auction is **SEQUENTIAL**: one store per round, hard deadline, no extension.
- Opponents are real bots written by other teams; the bot must adapt to them.
- **Max 2 stores (outposts) per team: confirmed by Ancusi 2026-12-05** (20 x 2 = 40, so every store can be sold). The bot still reads auctionSettings.maxStoresPerTeam at runtime.
- Not confirmed: auction round length, whether rival prices are visible, demand settings.
- Fact sheet and idea list: `.planning/competition-facts.md`. Strategy decisions come from the team; this repo holds code.

## Hard rules
1. **Hardcode nothing about the map.** Read stores, zones (`zones[].storeIds`), suppliers, prices, game length (`playingTicks`) and `auctionSettings` at runtime and derive every number from them. Tunables must be ratios or flags in `internal/params`, never map numbers.
2. **Tests before every commit:** in `spicebot/`, `go vet ./... && go test -race ./...` must pass. Write a test for each new pure function (TDD).
3. **One branch per agent**, created from `spicebot-local`: `feat/<agent>-<topic>` (e.g. `feat/codex1-auction-timing`). Never commit to `main`. Do not push unless your human says so. Merges into `spicebot-local` are done by Claude/Ancusi after review.
4. **Stay inside your area** (table below). If you must touch another area, keep the change minimal and say so in the commit message.
5. Smallest complete change. Keep `playbot/` untouched. No new dependencies (Go stdlib only). Keep the bot crash-free: a panic or a stuck goroutine loses the game.
6. Every new behaviour goes behind a param/flag with a safe default, so `params/best.json` keeps working.

## Who touches what (avoid merge conflicts)
**Update 2026-12-05 14:20:** Codex 1 (Claudiu) and Codex 2 (Ana) are DONE (merged into spicebot-local). From now on only **Claude** and **Antigravity** work on the bot. Claudiu/Ana: do not push old branches onto spicebot-local; start any new work from a fresh branch off `origin/spicebot-local`. Teammates may only add `spicebot/strategies/*.md` and `spicebot/params/*.json` (Claudiu also `supply.go` + `supply_*_test.go`); full rules in `spicebot/strategies/README.md`.
Design to implement: `.planning/competition-strategy-design.md` (approved by Ancusi, Romanian). Your prompt: `.planning/features/competition-prep/prompts/<you>.md`.
`internal/strategy/` is split by area: `auction.go`, `supply.go`, `pricing.go`; `spice.go` keeps setup and the `OnTick` loop only.
| Worker | Owns | Design sections |
|---|---|---|
| Claude | `auction.go`, `internal/game/state.go`, `internal/learn/profiler.go`, `internal/learn/memory*.go`; review + merge | 1, 2, 3b (auction), 3c rival budgets, memory between games |
| Codex 1 (Claudiu) | `supply.go` (+ new `supply_*_test.go`) | 3 supplier loops, 3b supplier queue at tick 1, order splitting, items 3-4 |
| Codex 2 (Ana) | `pricing.go`, new `internal/learn/rivals.go` (+ tests) | 3 price loop, 3c level 2 (rival sheet: prices, suppliers), solo-zone pricing |
| Antigravity | `tools/`, `spicebot/scripts/`, `tools/maps/` | 4: 40-store map, 20 seats, league run 2 TONIGHT; cross-review |
Shared files, touch minimally: `spice.go` (OnTick wiring only), `internal/params/params.go` (append new fields at the END of `Params`, prefixed by area: `Auc*`, `Sup*`, `Prc*`; defaults = current behaviour), `internal/client/types.go` (append fields only).

## Priorities (current, from improvement list)
1. Auction: event-driven bidding (wake on SSE auction events, not the 100 ms timer), avoid the 500 ms bid-cooldown dead zone, last shot just before the deadline.
2. Auction valuation for 20 teams / 40 stores: pay only the premium over the cheap stores left at the end; always keep cash for the first stock; bid big only on top stores.
3. Supply: credit cancelled contracts' capacity, use partial free capacity; scale ChunkQty with game length; stay well under the contract limit (5,000 per team, 256 live).
4. Tests at real scale: 20 bots, 40-store maps, several random maps.
5. Optional: late-game pricing, anti-sniper store choice, locking cheap suppliers early.
Details and server file:line references: `.planning/features/overnight-tuning/gap-audit.md`.

## Server mechanics (from game-server source)
- Score = cash + inventory (valued at the cheapest supplier price) + refunds of unfinished contracts. **Stores are worth 0**, so auction money is pure cost.
- Customers in a zone split by store rating share. Willing demand = pool x (1 - p/(k*W)), W = mean supplier list price.
- Rating change per tick = fulfilment term (target 0.8; stockouts hurt 2.5x more than overfill helps) + price term 0.05*(avg-p)/avg (only when 2+ stores in the zone sold).
- Supplier capacity is shared by all teams. Contracts start QUEUED, first delivery at t+2; QUEUED contracts activate highest offeredPrice first (offeredPrice >= list). Contracts are paid up front; cancel refunds part.
- Max contract duration = a fraction of playingTicks. tickIntervalMs >= 500. Bid cooldown 500 ms per team, consumed even by rejected bids.
- API reference: `README.md` and `docs/GAME_MANUAL.md` (organizers' upstream: github.com/lmarsanu/SpiceRush, remote `organizers`).

## Layout
- `spicebot/` our bot (Go). `cmd/bot/main.go` flags: `--strategy=A|B|C` (use C), `--params file.json`, `--persona shark|sniper|hoarder|warrior`, `--memory file`, `--snipe-frac`.
  - `internal/strategy/spice.go` the strategy (auction, prices, contracts). `internal/learn/` opponent profiler, demand estimator, memory. `internal/params/` all tunables + personas. `internal/client/` API types. `internal/game/state.go` shared state from SSE.
  - Strategies and their params files: `spicebot/strategies/README.md` (table + file format rules). Params to compare tonight: `best.json`, `auction-v2.json`, `combo.json` (all flags, SupProtectShelf off), `two-phase.json` (combo + AucTwoPhase + AucMarketMemory), `clod-supply.json`.
  - `params/best.json` = best settings from night1 tuning (tuned on 8 teams / 24 stores, Default map only). Backup `params/backup-r026.json`.
  - `scripts/run-local-game.sh` local test game; `scripts/compete.sh` competition launcher with auto-restart.
- `tools/` tournament.py, tune.py, analyze.py, maps/ (custom test maps). Results in `tools/results/` (git-ignored).
- `playbot/` organizers' reference bot (untouched); `playbot-fixed/` sparring copy.
- `.planning/features/` plans and status: `competition-prep/` (current), `overnight-tuning/` (night1 report, gap audit).

## How to run (WSL)
Server, from `game-server/`:
```
mvn spring-boot:run "-Dspring-boot.run.profiles=local" "-Dspring-boot.run.arguments=--server.address=0.0.0.0"
```
Browser: http://localhost:8080/player/index.html (admin secret `changeme-local`, team keys in README section 2; local only).
Test game, from `spicebot/` (each argument = one seat: C, A, B, naive, a persona, a .json params file; plain names are looked up in `params/`):
```
TICKS=200 AUCTION_SEC=5 scripts/run-local-game.sh best.json two-phase.json shark sniper naive
```
Logs: `spicebot/logs/<timestamp>/` (leaderboard.json + one log per seat).
Tests: `cd spicebot && go vet ./... && go test -race ./...`
