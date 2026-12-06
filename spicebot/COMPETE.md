# Competition day runbook

Rehearsed 2026-12-05 in the cloud: 500 ticks, bot killed once in the auction and once
mid-game; compete.sh restarted it both times and it finished 3rd of 8 (two-phase.json).

## Before game 1
1. Use the `spicebot-local` branch (claudiu-final is merged into it, 2026-12-06).
   From `spicebot/`, run `go vet ./...` and `go test ./...`.
2. FINAL BOT = anti-queue-reserve. The launcher defaults to
   `params/anca-championship.json`, which is identical to `params/competition.json`
   (won night2e, 59 games, and Claudiu's 35-game championship 27-8).
3. Use a **new, empty memory folder** for the competition. Never reuse a memory file
   from local tests: prices from 8-team test games are far too low and would cap our bids.
4. PC on power, sleep off, stable network.

## Each game (same command for games 1, 2 and 3)
    cd spicebot
    scripts/compete.sh --server <URL> --api-key <OUR KEY> \
      --memory comp-memory/memory.json

- Keep the SAME `--memory` path for all 3 games: that is how the bot remembers rivals
  (memory.json) and auction prices (memory-market.json) from earlier games.
- If the bot crashes, compete.sh restarts it (max 5 times) until the game is FINISHED.
  A restart after the auction does not overwrite the memory (it saw too little).
- If compete.sh itself stops (Ctrl+C, terminal closed): run the same command again.
- Log: `spicebot/logs/spicebot_<time>.log`. The last line is the final score.

## Check during the game
- `grep "auction: closed" logs/spicebot_*.log | tail` : who wins stores.
- Our position: the leaderboard in the browser player console.

## Between games: playbook (decide in 5 minutes)
Check the log of the game that just ended (`logs/spicebot_<time>.log`):
- Rank: final leaderboard in the player console.
- Auction: `grep "auction: closed" logs/spicebot_*.log | tail -40` (prices rivals paid, did we get 2 stores?).
- Stuck orders: `grep -c "stuck in queue" <log>` vs `grep -c "contracts: submitted" <log>`.
- Cash: `grep "msg=status" <log> | tail -5` (balance, inv, shelf, queued).

| What happened | Action for the next game |
|---|---|
| Top 5, no problems | Keep `competition.json`. |
| We got 0 or 1 store, rivals paid a lot | Keep; memory now knows the prices. If we had no store: switch to `reactive.json` (auction reacts to how much rivals pay). |
| Big sales but a low final score (cash sunk in orders) | Switch to `adaptive.json` (cash share and stock buffer adapt). |
| More than half of our orders "stuck in queue" | Keep (premium already adapts); if it repeats, try `claudiu-final.json` (shorter contracts at busy suppliers). |
| Shelves often empty (inv=0 in status lines) | Switch to `adaptive.json` (stock buffer adapts). |
To switch: run the SAME command plus `--params params/<file>.json`
(same `--memory` path, so the memory carries over). Never switch mid-game.

## Handoff for the next AI

Read [AGENTS.md](../AGENTS.md) first, then the
[championship results](../CHAMPIONSHIP-RESULTS.md). The competition choice is
the Anca preset bundled on `claudiu-final`.

- **Code and presets.** The Go strategy is based on Anca's `spicebot-local`
  commit `70e0c2c`. [The selected preset](params/anca-championship.json) is a
  copy of that commit's competition preset. It leaves `SupContestedDuration`
  at zero, preserving Anca's original behavior. The optional
  [hybrid preset](params/claudiu-final.json) sets it to 0.75. Its implementation
  lives in `internal/strategy/supply.go`, with the parameter in
  `internal/params/params.go`.
- **How the default works.** [The competition launcher](scripts/compete.sh)
  resolves the preset relative to its own directory, checks that the file
  exists, and passes its absolute path to the Go bot as `--params`.
  The launch command above supplies only the connection and memory settings.
  An explicit `--params FILE` overrides the preset. The Go binary's defaults
  and this branch's `params/competition.json` were left as they were.
- **Why we picked it.** Anca finished ahead of Claudiu's earlier bot in 27 of
  35 championship games. The hybrid won three of the first five follow-up
  games. In 12 subsequent games with starting seats swapped in pairs, Anca
  finished ahead seven times and placed in the top three 11 times, versus
  seven for the hybrid. Both won four games outright with zero collapses.
  Anca's advantage was clearest on the new district layout.
- **Where to continue.** [LOOP-LOG.md](../LOOP-LOG.md) covers the earlier
  supply experiments. The championship report covers all three comparisons.
  Raw CSVs and logs live locally under `tools/results/` and are Git-ignored.
  Use the selected preset as the control for future tests.
