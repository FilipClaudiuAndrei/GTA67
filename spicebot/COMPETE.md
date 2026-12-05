# Competition day runbook

Rehearsed 2026-12-05 in the cloud: 500 ticks, bot killed once in the auction and once
mid-game; compete.sh restarted it both times and it finished 3rd of 8 (two-phase.json).

## Before game 1
1. `git pull` on spicebot-local, then `cd spicebot && go test ./...`.
2. `params/competition.json` is the file we play with. Now = `two-phase-fix.json`
   (won league2-cmp). After tonight's league, Claude replaces it with the winner.
3. Use a **new, empty memory folder** for the competition. Never reuse a memory file
   from local tests: prices from 8-team test games are far too low and would cap our bids.
4. PC on power, sleep off, stable network.

## Each game (same command for games 1, 2 and 3)
    cd spicebot
    scripts/compete.sh --server <URL> --api-key <OUR KEY> \
      --params params/competition.json --memory comp-memory/memory.json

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
| We got 0 or 1 store, rivals paid a lot | Keep; memory now knows the prices. If we had no store: switch to the version with the more aggressive auction (runner-up from the league report). |
| Big sales but a low final score (cash sunk in orders) | Switch to `anti-queue-reserve.json` (smaller orders, more cash kept). |
| More than half of our orders "stuck in queue" | Switch to `anti-queue-adapt.json` or `adaptive.json` (premium adapts). |
| Shelves often empty (inv=0 in status lines) | Switch to `adaptive.json` (stock buffer adapts). |
To switch: `cp params/<file>.json params/competition.json` and run the SAME command
(same `--memory` path, so the memory carries over). Never switch mid-game.
