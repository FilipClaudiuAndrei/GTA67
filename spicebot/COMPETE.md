# Competition day runbook

Rehearsed 2026-12-05 in the cloud: 500 ticks, bot killed once in the auction and once
mid-game; compete.sh restarted it both times and it finished 3rd of 8 (two-phase.json).

## Before game 1
1. `git pull` on spicebot-local, then `cd spicebot && go test ./...`.
2. `params/competition.json` is the file we play with. Right now it is a copy of
   `best.json` (night 1 winner). After league run 2, Claude replaces it with the winner.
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
