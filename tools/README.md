# Spice Rush Local Tournament & Tuning Tools

Python 3 standard library only. Run inside WSL from the repository root (`GTA67/`).

## 1. Parallel Tournament Runner (`tools/tournament.py`)

### Build the server JAR once (recommended for `--servers N` & cloud runs)
```bash
cd game-server && mvn -q package -DskipTests && cd ..
```

### Run 4 games in parallel across 4 local servers (ports 8080..8083)
```bash
python3 tools/tournament.py \
  --servers 4 \
  --server-jar game-server/target/retail-sim-0.0.1-SNAPSHOT.jar \
  --games 4 --playing-ticks 60 --tick-ms 500 --auction-round-seconds 2 \
  --lineup spicebot:C,spicebot:persona=shark,spicebot:persona=sniper,spicebot:persona=hoarder,spicebot:persona=warrior,playbot,playbot,playbot
```

### Custom map upload (`--map-file`)
```bash
python3 tools/tournament.py \
  --server-jar game-server/target/retail-sim-0.0.1-SNAPSHOT.jar \
  --map-file tools/maps/highprice-scarce.zip \
  --games 1 --playing-ticks 60 --tick-ms 500 --auction-round-seconds 2 \
  --lineup spicebot:C,spicebot:persona=shark,spicebot:persona=sniper,spicebot:persona=hoarder,spicebot:persona=warrior,playbot,playbot,playbot
```
Three diverse test maps live in `tools/maps/` (`highprice-scarce.zip`, `cheap-sprawl.zip`, `tight-choke.zip`; regenerate via `python3 tools/maps/build_maps.py`).

### Supported lineup tokens
- `playbot` / `playbot-fixed`: sparring reference bot (`playbot-fixed/`)
- `spicebot:A` / `spicebot:B` / `spicebot:C`: default `spicebot` strategy
- `spicebot:persona=<name>`: `spicebot` with `--persona <name>` (`shark`, `sniper`, `hoarder`, `warrior`, `value`, `blocker`, `passive`, `gouger`, `lean`, `follower`, `dumper`)
- `spicebot:params=<path.json>`: `spicebot` with `--params <path.json>`

### Outputs (`tools/results/<run_id>/`)
- `scores.csv`: per-game final scores, rank, `persona`, `params_hash`, balance, revenue, inventory value, contract refund value, owned stores, and classification.
- `ticks.csv`: per-tick team score, balance, revenue, owned stores, average rating, average price, and total inventory.
- `stores_ticks.csv`: per-tick per-owned-store details (skip with `--skip-store-detail`).
- `summary.txt` and `bot_logs/`.

## 2. Overnight Resumable Tuner & League (`tools/tune.py`)

### Overnight cloud run (10 PM → 2 AM random search, 2 AM → 6 AM league, final top-3 at 500 ticks / 10s auction)
```bash
python3 tools/tune.py \
  --space tools/space.json \
  --run-id overnight-20261204 \
  --servers 4 \
  --server-jar game-server/target/retail-sim-0.0.1-SNAPSHOT.jar \
  --ticks 200 --auction-sec 5 \
  --league-at 02:00 --until 06:00 \
  --final-ticks 500 --final-auction-sec 10 --final-games 3
```

To resume after any interruption, re-run with the **exact same `--run-id`**; completed games in `results.jsonl` are skipped and league state is reconstructed automatically.

### Fast dry run (Phase 1 + Phase 2 + Final check)
```bash
python3 tools/tune.py \
  --space tools/space.json \
  --run-id dryrun \
  --servers 4 \
  --server-jar game-server/target/retail-sim-0.0.1-SNAPSHOT.jar \
  --ticks 60 --auction-sec 2 \
  --phase1-games 8 --budget-games 10 \
  --final-ticks 60 --final-auction-sec 2 --final-games 1
```

### Unit tests
```bash
python3 -m unittest -v tools/test_tools.py
```
