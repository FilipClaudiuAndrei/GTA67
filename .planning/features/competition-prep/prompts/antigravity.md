# Antigravity: test scale, league run 2, cross-review

Branch: `feat/antigravity-tools`. You own `tools/`, `spicebot/scripts/`, `tools/maps/`.

Read `AGENTS.md` fully first, then `.planning/competition-strategy-design.md` (Romanian, approved design). Work on your own branch from `spicebot-local`. Stay inside the files you own (AGENTS.md table). Hardcode nothing about the map: every number comes from live API data; new tunables go at the END of `Params` in `internal/params/params.go` with your prefix and a default that keeps current behaviour (feature off or identical). TDD: a test for every new pure function. Before each commit: `cd spicebot && go vet ./... && go test -race ./...`. Small commits, clear messages. Do not push unless your human says so. When done, write a short summary (what, flags added, tests, risks) at the end of your prompt file.

## Tasks
1. **Now: check one fact on the local server.** During the AUCTION phase, does `GET /leaderboard` (team key) return every team's `balance`? (Server code suggests yes.) Also: does `/game/state` show `auctionSettings.maxStoresPerTeam`? Write the answer in `.planning/competition-facts.md`.
2. **A hand-made 40-store map** in `tools/maps/` (not a generator; that is postponed): several zones of different sizes, some stores in 2 zones, varied shelf capacity, suppliers with varied prices and capacity. Smoke-test it with one game.
3. **20 seats:** make `run-local-game.sh`, `tournament.py` and `tune.py` work with 20 bots (the local server needs 20 player teams: create them via Team Management / admin API, keep keys out of git). Sparring mix: playbot-fixed, personas (shark, sniper, hoarder, warrior), naive, and copies of spicebot.
4. **TONIGHT (Ancusi's PC, not before Ancusi says go): league run 2** on the 40-store map with 20 seats, comparing the new code (with each new flag on/off) against p2_r021 (`params/best.json`). Seed from night1 winners. PC must not sleep. Report like night1 (`analyze.py`).
5. **Cross-review** Codex 1's and Codex 2's branches when they say done: read the diff against AGENTS.md rules (no hardcoding, tests, file ownership) and write findings at the end of this file.

## Bug found by Claude (2026-12-05 13:00)
`scripts/run-local-game.sh`: a seat given as a path (`params/auction-v2.json`) makes the log path `logs/<label>/seatN-params/auction-v2.json.log`, which does not exist, so the bot never starts and scores 100000. Use `$(basename "$st")` in the log name. Also: for tonight's league compare `params/auction-v2.json` (all Auc* flags on) against `params/best.json`.

## Update from Claude (2026-12-05 14:20)
- Codex 1/2 are done; only you and Claude continue. Your tasks 2-4 are unchanged.
- The run-local-game.sh seat bug above is FIXED on spicebot-local by Claude: log name uses basename, and a plain `x.json` seat is looked up in `params/` if not found. Don't redo it; rebase your branch on spicebot-local.
- New Claude flags (default off): `AucTwoPhase` (+ `AucTopFrac`, `AucOffTop`, `AucSecondMult`, `AucSecondLate`) and `AucMarketMemory` (needs `--memory`; writes `<memory>-market.json`).
- League run 2 tonight compares: `params/best.json`, `params/auction-v2.json`, `params/combo.json`, `params/two-phase.json`. For the 3-game memory test, give each spicebot seat its OWN `--memory` file.
