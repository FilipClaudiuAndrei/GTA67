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

---

## Summary (2026-12-05, branch `feat/antigravity-tools`, rebased onto `spicebot-local` `8653f7c`, local only)

### What changed
1. **Task 1 (`e776592`, already in `spicebot-local`) — Live AUCTION API check (`.planning/competition-facts.md`):**
   - Verified live on local `game-server`: during `AUCTION`, `GET /leaderboard` with a normal team key returns `HTTP 200` with every participating team's live `balance` (updated immediately as each round closes), and `GET /game/state` returns `auctionSettings.maxStoresPerTeam` (`2`) plus all other auction settings.
   - Rebuilt local `game-server/target/retail-sim-0.0.1-SNAPSHOT.jar` so local smoke tests include `zones[].storeIds` from `organizers/main`.
2. **Task 2 (`18af8ed`) — Hand-made 40-store competition map (`tools/maps/comp40.zip`, `tools/maps/comp40/`, `tools/maps/build_maps.py`):**
   - *Grand Basin 40*: 40 stores, 12 zones (pop 200–960, total 6,600), 7 dual-zone bridge stores, 1 two-store monopoly-test zone, varied shelf capacities (`140–650`, incl. trap small-shelf stores in large zones), 10 suppliers (`prices 16–29`, mean `W = 22.0`, `cap 360–1,000`, total `6,800`).
   - Passed `MapNumericValidator` upload and live smoke tests (8-seat and 20-seat).
3. **Task 3 (`b088a1d`) — 20-seat support (`tools/tournament.py`, `tools/tune.py`, `spicebot/scripts/run-local-game.sh`, `tools/test_tools.py`):**
   - Added `ensure_teams(api, count)` in `tools/tournament.py`: uses the 8 seeded README teams for seats 0..7 and dynamically creates `House 09..House N` via `POST /admin/teams/named-bulk` (resetting keys via `/admin/teams/{id}/reset-key` if reusing an already-running local server). Keys are cached only in `/tmp/spice-local-keys-<port>.json` (`0600`), **never in git**.
   - Preserved Claude's `run-local-game.sh` fixes (`basename "$st"` log path + plain `x.json` lookup in `params/`).
   - Added `*N` repeat syntax in `--lineup`, `naive` token support (with automatic `--contract-dur` sizing on short games), and balanced 20-seat sparring mixes (`playbot-fixed`, `shark`, `sniper`, `hoarder`, `warrior`, `spicebot:naive`, and `spicebot` copies).
4. **14:20 Update — Per-seat `--memory`, `--no-rotate`, and `league2` preset (`tools/tournament.py`, `spicebot/scripts/run-local-game.sh`, `tools/test_tools.py`):**
   - Added `--memory-dir` + `--no-rotate` in `tools/tournament.py` and `MEMORY_DIR` in `spicebot/scripts/run-local-game.sh`: gives each non-naive spicebot seat its **own** `--memory <dir>/seat_XX.json` file (so `two-phase.json`'s `AucMarketMemory` writes separate `<dir>/seat_XX-market.json` per seat without clobbering other seats).
   - Added `--preset league2` (`PRESET=league2`): 20-seat comparison lineup with 2 seats each of `best.json`, `auction-v2.json`, `combo.json`, `two-phase.json`, `clod-supply.json` + 10 sparring bots (`shark*2, sniper*2, hoarder, warrior, naive*2, playbot*2`).

### Flags / env vars added (all defaults preserve existing 8-seat behaviour)
- `tools/tournament.py`: `--seats N` (default `8`), `--preset sparring20|league2` (default `""`), `--memory-dir PATH` (default `""`), `--no-rotate` (default `false`).
- `tools/tune.py`: `--seats N` (default `8`), `--map-file PATH` (default `""`), `--seed-params FILE[,FILE...]` (default `""`), `--baseline-params FILE` (default `""`).
- `spicebot/scripts/run-local-game.sh`: `SEATS_COUNT` (default `8`, auto-expands to arg count), `PRESET=sparring20|league2`, `MAP_FILE=...`, `MEMORY_DIR=...`, plus `playbot`/`playbot-fixed` seat tokens.
- Go `Params`: none touched (stayed strictly inside Antigravity's owned files).

### Tests
- `python3 -m unittest -v tools/test_tools.py`: **16/16 PASS** (incl. `comp40` structure check, 20-seat `parse_lineup`, `ensure_teams` up to 20, per-seat `--memory`, `--no-rotate`, `league2` preset, and 20-seat `tune.py` mixes + `--seed-params`).
- `bash -n spicebot/scripts/run-local-game.sh`: **PASS**.
- `cd spicebot && go vet ./... && go test -count=1 -race ./...`: **PASS** (`learn`, `params`, `strategy`; 0 races).
- Live smoke tests on rebuilt JAR (`comp40.zip`, 40 ticks × 500 ms, 1s auction):
  - 8 seats (`smoke_comp40_8p`): 40/40 ticks, 0 crashes, 0 DNQs, `best.json` #1 (`171,739`).
  - 20 seats (`smoke_comp40_20p`): 20 bots connected (`Team Alpha..Theta` + `House 09..20`), 40/40 ticks in 71.5s, 0 crashes, 0 DNQs (`best.json` led all 15 non-naive spicebots at `88,450`; default `spicebot:C` overbid cash in the 20-bot auction — confirms why Claude's auction v2 is critical).

### Risks & remaining items
- **Task 4 (League run 2 — TONIGHT, waiting for Ancusi's go):** Ready to launch:
  - **Head-to-head 20-seat strategy comparison** (`best.json`, `auction-v2.json`, `combo.json`, `two-phase.json`, `clod-supply.json` on `comp40.zip`):
    ```bash
    python3 tools/tournament.py --run-id league2-cmp --preset league2 --games 6 \
      --map-file tools/maps/comp40.zip --servers 2 \
      --server-jar game-server/target/retail-sim-0.0.1-SNAPSHOT.jar \
      --playing-ticks 500 --tick-ms 500 --auction-round-seconds 5 --skip-store-detail
    ```
  - **3-game consecutive memory test** (fixed seats, per-seat `--memory` + `<memory>-market.json`):
    ```bash
    python3 tools/tournament.py --run-id league2-mem3 --preset league2 --games 3 \
      --servers 1 --no-rotate --memory-dir /tmp/league2-mem3 \
      --map-file tools/maps/comp40.zip \
      --server-jar game-server/target/retail-sim-0.0.1-SNAPSHOT.jar \
      --playing-ticks 200 --tick-ms 500 --auction-round-seconds 3 --skip-store-detail
    ```
  - **Overnight tuner (`tools/tune.py`)** on 20 seats / `comp40.zip`:
    ```bash
    python3 tools/tune.py --run-id league2-tune --seats 20 --map-file tools/maps/comp40.zip \
      --servers 2 --server-jar game-server/target/retail-sim-0.0.1-SNAPSHOT.jar \
      --ticks 200 --auction-sec 3 --final-ticks 500 --final-auction-sec 5 \
      --seed-params spicebot/params/best.json,spicebot/params/auction-v2.json,spicebot/params/combo.json,spicebot/params/two-phase.json \
      --baseline-params spicebot/params/best.json --league-at 02:00 --until 06:00
    ```
  *Note on CPU/RAM:* 20 bots × 4 parallel servers = 80 Go processes + 4 JVMs; recommend `--servers 2` (or benchmark `--servers 3`) so tick timing stays crisp.
- **Task 5 (Cross-review):** Codex 1 and Codex 2 are done and merged into `spicebot-local` (per 14:20 update).
- **Worktree:** Antigravity now works in dedicated worktree `GTA67-antigravity` (`feat/antigravity-tools`), leaving `GTA67` cleanly on `spicebot-local`.
