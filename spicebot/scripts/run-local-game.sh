#!/usr/bin/env bash
# Runs one local test game against your own game server (local profile).
#
# Usage (from the spicebot folder, in WSL):
#   scripts/run-local-game.sh [seat strategies...]
#   seat = A|B|C|naive|old (OLD_BIN), a sparring persona (shark|sniper|hoarder|warrior), a params file (*.json),
#          or ext (no bot started: run scripts/compete.sh for that seat yourself)
#   e.g. scripts/run-local-game.sh A B C naive naive naive naive naive
#
# Settings come from environment variables, so short games are easy:
#   TICKS=150 AUCTION_SEC=3 scripts/run-local-game.sh A B C
#
#   SERVER       game server URL                 (default http://localhost:8080)
#   ADMIN        admin secret                    (default changeme-local)
#   TICKS        playing ticks                   (default 200)
#   TICK_MS      ms per tick, server minimum 500 (default 500)
#   AUCTION_SEC  seconds per auction round       (default 3)
#   BALANCE      starting balance                (default 100000)
#   LABEL        name of the logs folder         (default a timestamp)
#   EXTRA_ARGS   extra flags for every spicebot  (e.g. "--snipe-frac 0.3")
#
# Seats without a strategy get "naive". Logs go to logs/<LABEL>/.
# The team keys are the local test keys from the game-server README.
set -euo pipefail
cd "$(dirname "$0")/.."

SERVER=${SERVER:-http://localhost:8080}
ADMIN=${ADMIN:-changeme-local}
TICKS=${TICKS:-200}
TICK_MS=${TICK_MS:-500}
AUCTION_SEC=${AUCTION_SEC:-3}
BALANCE=${BALANCE:-100000}
LABEL=${LABEL:-$(date +%Y%m%d-%H%M%S)}
EXTRA_ARGS=${EXTRA_ARGS:-}

TEAM_IDS=(1 2 3 4 5 7 8 9)   # 6 is the Spectator
NAMES=("Team Alpha" "Team Beta" "Team Gamma" "Team Delta" "Team Epsilon" "Team Zeta" "Team Eta" "Team Theta")
KEYS=(alpha-key-0000000100000000000000 beta-key-00000000200000000000000 gamma-key-0000000300000000000000 delta-key-0000000400000000000000 epsilon-key-00000050000000000000 zeta-key-00000006000000000000000 eta-key-000000007000000000000000 theta-key-0000000800000000000000)

SEATS=("$@")
while [ ${#SEATS[@]} -lt 8 ]; do SEATS+=(naive); done

mkdir -p bin "logs/$LABEL"
echo "Building spicebot..."
go build -o bin/spicebot ./cmd/bot

H="X-Admin-Secret: $ADMIN"
BODY=$(printf '{"name":"spicebot-%s","tickIntervalMs":%s,"playingTicks":%s,"auctionRoundDurationSeconds":%s,"startingBalance":%s,"participatingTeamIds":[1,2,3,4,5,7,8,9],"mapId":null}' "$LABEL" "$TICK_MS" "$TICKS" "$AUCTION_SEC" "$BALANCE")
RESP=$(curl -s -X POST "$SERVER/admin/game/init" -H "$H" -H 'Content-Type: application/json' -d "$BODY")
GID=$(echo "$RESP" | python3 -c "import json,sys;print(json.load(sys.stdin).get('gameId',''))" 2>/dev/null || true)
if [ -z "$GID" ]; then echo "Could not create the game. Server said: $RESP"; exit 1; fi
curl -sf -X POST "$SERVER/admin/game/$GID/publish" -H "$H" >/dev/null
echo "Game $GID: $TICKS ticks x ${TICK_MS}ms, auction rounds ${AUCTION_SEC}s"

PIDS=()
for i in "${!SEATS[@]}"; do
  st=${SEATS[$i]}
  log="logs/$LABEL/seat$i-$(basename "$st").log"
  if [ "$st" = ext ]; then
    continue   # seat played by a bot started elsewhere (e.g. scripts/compete.sh rehearsal)
  elif [ "$st" = naive ]; then
    bin/spicebot --server "$SERVER" --api-key "${KEYS[$i]}" --strategy naive > "$log" 2>&1 &
  elif [[ "$st" =~ ^(shark|sniper|hoarder|warrior)$ ]]; then
    # shellcheck disable=SC2086
    bin/spicebot --server "$SERVER" --api-key "${KEYS[$i]}" --strategy C --persona "$st" --playing-ticks "$TICKS" $EXTRA_ARGS > "$log" 2>&1 &
  elif [ "$st" = old ]; then
    "${OLD_BIN:?set OLD_BIN to an older spicebot binary}" --server "$SERVER" --api-key "${KEYS[$i]}" --strategy C --playing-ticks "$TICKS" > "$log" 2>&1 &
  elif [[ "$st" == *.json ]]; then
    [ -f "$st" ] || st="params/$st"   # plain names are looked up in params/
    # shellcheck disable=SC2086
    bin/spicebot --server "$SERVER" --api-key "${KEYS[$i]}" --strategy C --params "$st" --playing-ticks "$TICKS" $EXTRA_ARGS > "$log" 2>&1 &
  else
    # shellcheck disable=SC2086
    bin/spicebot --server "$SERVER" --api-key "${KEYS[$i]}" --strategy "$st" --playing-ticks "$TICKS" $EXTRA_ARGS > "$log" 2>&1 &
  fi
  PIDS+=($!)
done
trap 'kill "${PIDS[@]}" 2>/dev/null || true' INT TERM

sleep 5
curl -sf -X POST "$SERVER/admin/game/$GID/start-auction" -H "$H" >/dev/null
echo "Auction started. Waiting for the game to finish (Ctrl+C stops the bots)..."
wait "${PIDS[@]}" || true

curl -sf "$SERVER/leaderboard" -H "X-Api-Key: ${KEYS[0]}" > "logs/$LABEL/leaderboard.json"
python3 - "logs/$LABEL/leaderboard.json" "${SEATS[@]}" <<'PY'
import json, sys
lb = json.load(open(sys.argv[1])); seats = sys.argv[2:]
names = ["Team Alpha","Team Beta","Team Gamma","Team Delta","Team Epsilon","Team Zeta","Team Eta","Team Theta"]
seat = dict(zip(names, seats))
rows = lb if isinstance(lb, list) else lb.get("entries", lb.get("leaderboard", []))
print("\nLeaderboard")
for e in rows:
    print(f"  {e['teamName']:14s} {seat.get(e['teamName'],'?'):6s} {e['score']:>10}")
PY
echo "Logs: logs/$LABEL/"
