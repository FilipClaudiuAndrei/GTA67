# Spice Rush bot (spicebot): shared context for every AI agent

Read this whole file before you change anything. Codex reads `AGENTS.md`; Gemini/Antigravity read `GEMINI.md`; Claude reads `CLAUDE.md`. The last two only point here, so keep everything shared in THIS file.

SAP hackathon, team of 3 humans + several AI agents (2 Codex, 2 Gemini, Antigravity, Claude). We build **spicebot**, a Go bot for "The Spice Rush" game. About 24 h left (as of Sat 2026-12-05 11:30 Bucharest).

## Competition facts (confirmed)
- **20 teams, 40 outposts (stores)** per map. **Starting cash 100,000.**
- 3 games, each on a **different, unknown map**. About 500 ticks, about 20 min each.
- Auction is **SEQUENTIAL**: one store per round, hard deadline, no extension.
- Opponents are real bots written by other teams; the bot must adapt to them.
- Not confirmed: auctionMaxStoresPerTeam (server default 2, and 20 x 2 = 40), auction round length, whether rival prices are visible, demand settings.
- Fact sheet and idea list: `.planning/competition-facts.md`. Strategy decisions come from the team; this repo holds code.

## Hard rules
1. **Hardcode nothing about the map.** Read stores, zones (`zones[].storeIds`), suppliers, prices, game length (`playingTicks`) and `auctionSettings` at runtime and derive every number from them. Tunables must be ratios or flags in `internal/params`, never map numbers.
2. **Tests before every commit:** in `spicebot/`, `go vet ./... && go test -race ./...` must pass. Write a test for each new pure function (TDD).
3. **One branch per agent**, created from `spicebot-local`: `feat/<agent>-<topic>` (e.g. `feat/codex1-auction-timing`). Never commit to `main`. Do not push unless your human says so. Merges into `spicebot-local` are done by Claude/Ancusi after review.
4. **Stay inside your area** (table below). If you must touch another area, keep the change minimal and say so in the commit message.
5. Smallest complete change. Keep `playbot/` untouched. No new dependencies (Go stdlib only). Keep the bot crash-free: a panic or a stuck goroutine loses the game.
6. Every new behaviour goes behind a param/flag with a safe default, so `params/best.json` keeps working.

## Who touches what (avoid merge conflicts)
| Area | Files / functions | Owner |
|---|---|---|
| Auction timing & bidding | `spice.go`: `auctionLoop`, `maybeBid`, `snipeWindow`, `storeFactor`; `internal/game/state.go` | Codex 1 |
| Store valuation (how much to pay) | `spice.go`: `maxBid`, `maxBidFloat` | Codex 1 + strategy thread decides the rule |
| Supply & contracts | `spice.go`: `OnTick` supply part, `cheapestFree`, `cheapest`, `offerPrice`, `queueChunk`, `endgameDur`, `taperBuffer` | Codex 2 |
| Pricing | `spice.go`: `OnTick` price part, `priceMult`, `readZonePrice` | Codex 2 (only after supply is done) |
| Test tools, maps, 20-team runs | `tools/`, `spicebot/scripts/` | Gemini 1 |
| Sparring bots (realistic opponents) | `internal/params` personas, new files under `spicebot/internal/sparring/` | Gemini 2 |
| Tuning runs | `tools/tune.py`, `tools/space.json`, `tools/results/` | Antigravity |
| Review, merge, integration, docs | everything, `.planning/` | Claude |
New params go at the end of the `Params` struct in `internal/params/params.go`, one line each, to keep merges easy.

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
Test game, from `spicebot/` (each argument = one seat: C, A, B, naive, a persona, a .json params file):
```
TICKS=200 AUCTION_SEC=5 scripts/run-local-game.sh params/best.json shark sniper naive
```
Logs: `spicebot/logs/<timestamp>/` (leaderboard.json + one log per seat).
Tests: `cd spicebot && go vet ./... && go test -race ./...`
