#!/usr/bin/env bash
# Night 3: strategy league (~80 games), then tune the winner until morning.
# Run from the repo root (GTA67):  bash tools/night3.sh
set -u
JAR=game-server/target/retail-sim-0.0.1-SNAPSHOT.jar
MAP=tools/maps/comp40.zip
P=spicebot/params
GAMES=${GAMES:-80}
pkill -f retail-sim 2>/dev/null; sleep 5
python3 tools/tournament.py --servers 3 --server-jar "$JAR" --map-file "$MAP" --seats 20 \
  --games "$GAMES" --playing-ticks 500 --tick-ms 500 --auction-round-seconds 2 --run-id strat3 \
  --lineup spicebot:params=$P/reactive.json*3,spicebot:params=$P/adaptive.json*3,spicebot:params=$P/anti-queue-reserve.json*3,spicebot:params=$P/shark-reserve.json*3,spicebot:params=$P/shark-adaptive.json*2,spicebot:params=$P/reserve-shrink.json*2,spicebot:persona=shark,spicebot:persona=sniper,naive,playbot
python3 tools/league_report.py tools/results/strat3 | tee tools/results/strat3/report.txt
WIN=$(python3 tools/pick_winner.py tools/results/strat3)
echo "strategy winner: $WIN" | tee tools/results/strat3/winner.txt
pkill -f retail-sim 2>/dev/null; sleep 5
python3 tools/tune.py --space tools/space-reserve.json --seed-params "$WIN" --baseline-params "$WIN" \
  --seats 20 --ticks 500 --final-ticks 500 --auction-sec 2 --final-auction-sec 2 \
  --servers 3 --server-jar "$JAR" --map-file "$MAP" --run-id tune3 \
  --league-at "${LEAGUE_AT:-+2h}" --until "${UNTIL:-+5h}"
