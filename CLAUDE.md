# Spice Rush bot: read this first

SAP hackathon (48 h, team of 3). We are building **spicebot**, a Go bot for The Spice Rush game.
Current work: `.planning/features/overnight-tuning/` (handoff.md = plan, status.md = progress).

## Rules from the user (Ancusi)
- **Hardcode nothing about the map.** The competition map differs from the local Default map. Read stores, zones, suppliers, prices, game length and auction settings at runtime and derive every number from them. Tuning values must be ratios or flags.
- **Commit locally, never push** until Ancusi says so. Branch: `spicebot-local`.
- **Don't start building or running until Ancusi says go.** They want to finish their questions first.
- Ponytail mode: smallest complete change. End each reply with what was skipped and any risk.
- Use superpowers skills where possible and give work to Antigravity (another agent the user runs) where possible.
- Reply in short, plain English. Ancusi skims.

## Competition facts
- 3 games, each on a **different map**. About 500 ticks, about 20 minutes each. The auction is **sequential** (one store per round).
- Opponents are real human-built bots, so the bot must adapt to rival behaviour.
- Rival shelf prices are hidden (publicStoreVisibility OFF). Organizers have not confirmed this yet. Build for hidden prices only.

## Server mechanics (from the game-server source)
- Score = cash + inventory + refunds. Stores are worth 0.
- Customers split by rating share. Willing demand = pool × (1 − p/(k·W)).
- Rating change = fulfilment term (target 0.8) + price term 0.05·(avg−p)/avg (only when 2+ stores in the zone sold).
- Supplier capacity is shared. QUEUED contracts activate highest offeredPrice first (offeredPrice ≥ list price).
- Contracts start QUEUED; first delivery at t+2. tickIntervalMs ≥ 500.

## Layout (repo GTA67, on Ancusi's Windows PC; WSL + VS Code)
- `playbot/`: original reference bot, keep untouched. `playbot-fixed/`: sparring copy with the auction bug fixed.
- `spicebot/`: our bot (Go 1.22, stdlib only, TDD).
  - Flags: `--strategy=A|B|C`, `--params file.json`, `--persona shark|sniper|hoarder|warrior`, `--memory file`, `--snipe-frac`.
  - `internal/params` (all tunables + personas), `internal/learn` (opponent profiler, demand estimator, memory), `internal/strategy/spice.go`.
  - Local game: `TICKS=200 AUCTION_SEC=5 scripts/run-local-game.sh C shark sniper naive ...`. Seat tokens: A/B/C, naive, a persona, a `*.json` params file, `old`.
- `tools/` (Antigravity): `tournament.py`, `tune.py` (overnight tuner + league), `space.json` (search ranges).
- Docs: `docs/superpowers/plans/2026-12-04-adaptive-spicebot-plan.md`, `design/sparring-scenarios.md`.

## Local server
`mvn spring-boot:run "-Dspring-boot.run.profiles=local"` in `game-server/`. Admin secret `changeme-local` (local only). Team keys are in the README table.
