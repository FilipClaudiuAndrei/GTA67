# Handoff: competition prep for spicebot

## Goal
Get spicebot competition-ready: one tested settings file, one command, and the code improvements that matter most. Read `CLAUDE.md` first.

## Where we are (2026-12-05 09:10 Bucharest)
- Overnight tuning (run `night1`, 375 games) is done. Report: `../overnight-tuning/night1-report.pdf` (also in project files `reports/`). Commit 240e25b.
- Best settings: `spicebot/params/best.json` = p2_r021 (late, aggressive bidder; best league record). Backup `params/backup-r026.json`.
- Key finding: vs strong bots, tuned settings beat default C by only ~0.3-0.5 rank; store luck dominates (score std dev 150k-200k per game). Strongest dial effects are auction timing (LastShotJump, BidStep). So next gains are **code**, not dials.
- A, B, C strategies tied in a 4-game test: keep C.
- Antigravity's night fixes (afeb1dd..a89ad3e: DNQ trap, shelf cap, zero population, data race, profiler labels, rival-price hedge, analyze.py, compete.sh, gap-audit.md) ran 9 full-length games with no crashes. Not yet reviewed line by line by Claude.

## Decision waiting on Ancusi
Pick an approach (report section 10):
- **A** Safe fixes only (items 2-5 below), then tuning run 2.
- **B** Safe fixes + auction timing (item 1), then tuning run 2. **Recommended.**
- **C** Everything (items 1-7).

## Improvement list (ranked; details and file:line refs in `../overnight-tuning/gap-audit.md`)
1. Auction timing: event-driven bidding instead of the 100 ms timer, avoid the 500 ms cooldown dead zone, final shot just before the deadline (gap 3 + counter 1). M effort.
2. Endgame contracts: `dur = min(D, T-t+1)` near the end, taper TargetBuffer to 0 (gap 2). S.
3. Supplier capacity: credit cancelled contracts, use partial free capacity (gap 1). S.
4. No hardcoding: EndgameTicks and ChunkQty become ratios; keep contract count under the server limit (gap 6). S.
5. Use `zones[].storeIds` from `/game/state` once the organizers' change is in our repo. S-M.
6. Pricing: undercut shrinks late in the game, damp price reaction (gap 4). M.
7. Anti-sniper store choice (SniperAvoid, bait) after item 1 (counter 3). M.

## Next steps (after the pick)
1. Implement the chosen items with TDD, each with a short test game; commit locally on `spicebot-local`.
2. Memory test: 3 games in a row with vs without `--memory`, using best.json (cloud, during an active turn).
3. Tuning run 2 on Ancusi's PC: seed from night1 winners; add params ReserveSafety, EarlyPessimismFrac, MinPriceMult, MinMargin, LearnDemand on/off, plus new timing/sniper params. 3-4 h. PC must not sleep.
4. Rehearsal: `scripts/compete.sh` against the local server, including a forced crash to check auto-restart.

## Acceptance
- `go vet ./... && go test -race ./...` pass in spicebot.
- The chosen settings beat or match default C in a fresh test (mean rank over at least 12 games, both 5 s and 10 s rounds).
- compete.sh rehearsal completes a 500-tick game and survives one forced bot crash.
- Nothing map-specific is hardcoded (params are ratios/flags).

## Open questions and risks
- Organizers' storeIds change: need their repo link, or a teammate syncs the team fork (origin = FilipClaudiuAndrei/GTA67, main b5efca4 has no storeIds).
- Rival price visibility in the competition: unknown.
- Profiler sniper cutoff 0.63 is a narrow call on 2 s rounds; check on 10 s rounds.
- Only the Default map was used for tuning; 3 custom maps in `tools/maps/` passed a smoke test.
- Untracked leftovers in the repo: `game-server/udo apt install default-jdk` (stray file), `design/antigravity-prompt-overnight.md`, a modified plan doc. Not ours to delete without asking.
