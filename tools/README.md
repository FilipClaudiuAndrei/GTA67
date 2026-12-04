# Spice Rush Local Tournament Harness

Run inside WSL from the repository root (`GTA67/`).

## Quick Examples

### 1. Sparring test with 8 copies of `playbot-fixed` (500 ticks, 500 ms/tick)
```bash
python3 tools/tournament.py --games 2 --playing-ticks 500 --tick-ms 500
```

### 2. Evaluate `spicebot` strategies `A`, `B`, `C` (5 games each, 1 vs 7 `playbot-fixed`, rotating seats)
```bash
python3 tools/tournament.py --strategies A,B,C --games 5 --playing-ticks 500 --tick-ms 500
```

### 3. Head-to-head mixed table (all 3 strategies in the same game, rotating all 8 seats)
```bash
python3 tools/tournament.py \
  --lineup spicebot:A,spicebot:B,spicebot:C,playbot,playbot,playbot,playbot,playbot \
  --games 8 --playing-ticks 500 --tick-ms 500
```

## Outputs
Each run writes to `tools/results/<run_id>/`:
- `scores.csv`: per-game final scores, rank, balance, revenue, inventory value, contract refund value, owned stores, and classification for all 8 teams.
- `ticks.csv`: per-tick team score, balance, revenue, owned stores, average rating, average price, and total inventory.
- `stores_ticks.csv`: per-tick per-owned-store rating, price, inventory, shelf capacity, and total revenue (disable with `--skip-store-detail`).
- `summary.txt`: aggregated mean, std, min, max, mean rank, wins, DNQ count, and mean stores by matchup/bot.
- `bot_logs/`: per-bot stdout/stderr logs for debugging.
