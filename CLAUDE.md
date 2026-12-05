# Spice Rush bot: read this first

SAP hackathon (48 h, team of 3). We are building **spicebot**, a Go bot for The Spice Rush game.
Current work: `.planning/features/competition-prep/` (handoff.md = plan, status.md = progress). Finished before it: `overnight-tuning/` (night1 report PDF, gap audit, Antigravity log).

## Rules from the user (Ancusi)
- **Hardcode nothing about the map.** The competition map differs from the local Default map. Read stores, zones, suppliers, prices, game length and auction settings at runtime and derive every number from them. Tuning values must be ratios or flags.
- **Commit locally, never push** until Ancusi says so. Branch: `spicebot-local`.
- **Don't start building or running until Ancusi says go.** They want to finish their questions first.
- Ancusi may write in Romanian; answer in the language they used. Use the brainstorming skill only when really needed (allowed for improvement planning).
- Keep night/background check-ins rare (tokens). Long runs go on Ancusi's PC, not the cloud.
- Ponytail mode: smallest complete change. End each reply with what was skipped and any risk.
- Use superpowers skills where possible and give work to Antigravity (another agent the user runs) where possible.
- Reply in short, plain English. Ancusi skims.

## Competition facts
- 3 games, each on a **different map**. About 500 ticks, about 20 minutes each. The auction is **sequential** (one store per round).
- Opponents are real human-built bots, so the bot must adapt to rival behaviour.
- Rival shelf prices are hidden (publicStoreVisibility OFF), not confirmed by organizers. spicebot uses real rival prices only if `/game/state` returns `pricing`; otherwise unchanged.
- Organizers' API change (2026-12-04 20:45): `/game/state` zones get `storeIds` (list of store ids). Not yet in our team fork (origin/main b5efca4). spicebot ignores it until we add it.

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
  - **Best settings: `spicebot/params/best.json` (= night1 p2_r021)**, backup `params/backup-r026.json`.
  - Competition launcher: `scripts/compete.sh --server URL --api-key KEY --params params/best.json [--memory rivals.json]` (preflight check, auto-restart on crash).
  - `internal/params` (all tunables + personas), `internal/learn` (opponent profiler, demand estimator, memory), `internal/strategy/spice.go`.
  - Local game: `TICKS=200 AUCTION_SEC=5 scripts/run-local-game.sh C shark sniper naive ...`. Seat tokens: A/B/C, naive, a persona, a `*.json` params file, `old`.
- `tools/` (Antigravity): `tournament.py` (`--map-file` for custom maps), `tune.py` (tuner + league, resumable by `--run-id`), `space.json` (search ranges), `analyze.py` (report tables), `maps/` (3 test maps). Results in `tools/results/` (git-ignored).
- Docs: `docs/superpowers/plans/2026-12-04-adaptive-spicebot-plan.md`, `design/sparring-scenarios.md`.

## Local server
`mvn spring-boot:run "-Dspring-boot.run.profiles=local"` in `game-server/`. Admin secret `changeme-local` (local only). Team keys are in the README table.

## Running long jobs
- Run in the VS Code WSL terminal on Ancusi's PC; the PC must not sleep. Claude can read files on the PC (Claude desktop app open) but cannot run WSL commands: give Ancusi one command to paste.
- tune.py: use relative times, e.g. `--league-at +3h --until +5h`. Resume with the same `--run-id`. `--league-at +0m --until +0m` jumps to the final check.
- Git from Claude's device shell needs file-deletion permission (lock files); GitHub is not reachable from there.
