#!/usr/bin/env bash
# Runs one local test game against your own game server (local profile).
#
# Usage (from the spicebot folder, in WSL):
#   scripts/run-local-game.sh [seat strategies...]
#   seat = A|B|C|naive|playbot|old (OLD_BIN), a sparring persona (shark|sniper|hoarder|warrior), a params file (*.json),
#          or ext (no bot started: run scripts/compete.sh for that seat yourself)
#   e.g. scripts/run-local-game.sh params/best.json shark sniper naive
#   e.g. PRESET=sparring20 MAP_FILE=../tools/maps/comp40.zip TICKS=200 AUCTION_SEC=3 scripts/run-local-game.sh params/best.json
#
# Settings come from environment variables, so short games are easy:
#   SERVER       game server URL                 (default http://localhost:8080)
#   ADMIN        admin secret                    (default changeme-local)
#   TICKS        playing ticks                   (default 200)
#   TICK_MS      ms per tick, server minimum 500 (default 500)
#   AUCTION_SEC  seconds per auction round       (default 3)
#   BALANCE      starting balance                (default 100000)
#   SEATS_COUNT  number of player seats (2..30)  (default 8, or auto-expanded to arg count / 20 with PRESET)
#   PRESET       optional preset: sparring20 or league2 (20-seat strategy comparison)
#   MAP_FILE     optional map ZIP or YAML folder (e.g. ../tools/maps/comp40.zip)
#   MEMORY_DIR   optional dir: gives each non-naive spicebot seat its own --memory "$MEMORY_DIR/seat$i.json"
#   LABEL        name of the logs folder         (default a timestamp)
#   EXTRA_ARGS   extra flags for every spicebot  (e.g. "--snipe-frac 0.3")
#
# Seats beyond the 8 seeded README teams are auto-created via POST /admin/teams/named-bulk
# with keys cached only in /tmp (never stored in git). Logs go to logs/<LABEL>/.
set -euo pipefail
cd "$(dirname "$0")/.."

SERVER=${SERVER:-http://localhost:8080}
ADMIN=${ADMIN:-changeme-local}
TICKS=${TICKS:-200}
TICK_MS=${TICK_MS:-500}
AUCTION_SEC=${AUCTION_SEC:-3}
BALANCE=${BALANCE:-100000}
PRESET=${PRESET:-}
MAP_FILE=${MAP_FILE:-}
MEMORY_DIR=${MEMORY_DIR:-}
LABEL=${LABEL:-$(date +%Y%m%d-%H%M%S)}
EXTRA_ARGS=${EXTRA_ARGS:-}

SEATS=("$@")
if [ "$PRESET" = "sparring20" ]; then
  SEATS_COUNT=${SEATS_COUNT:-20}
  SPARRING_FILL=(C C C C shark shark shark sniper sniper sniper hoarder hoarder warrior warrior naive naive playbot playbot playbot)
  idx=0
  while [ ${#SEATS[@]} -lt "$SEATS_COUNT" ]; do
    SEATS+=("${SPARRING_FILL[$((idx % ${#SPARRING_FILL[@]}))]}")
    idx=$((idx + 1))
  done
elif [ "$PRESET" = "league2" ]; then
  SEATS_COUNT=${SEATS_COUNT:-20}
  LEAGUE2_FILL=(best.json best.json auction-v2.json auction-v2.json combo.json combo.json two-phase.json two-phase.json clod-supply.json clod-supply.json shark shark sniper sniper hoarder warrior naive naive playbot playbot)
  idx=0
  while [ ${#SEATS[@]} -lt "$SEATS_COUNT" ]; do
    SEATS+=("${LEAGUE2_FILL[$((idx % ${#LEAGUE2_FILL[@]}))]}")
    idx=$((idx + 1))
  done
else
  default_seats=8
  if [ ${#SEATS[@]} -gt "$default_seats" ]; then
    default_seats=${#SEATS[@]}
  fi
  SEATS_COUNT=${SEATS_COUNT:-$default_seats}
  while [ ${#SEATS[@]} -lt "$SEATS_COUNT" ]; do SEATS+=(naive); done
fi

mkdir -p bin "logs/$LABEL"
if [ -n "$MEMORY_DIR" ]; then
  mkdir -p "$MEMORY_DIR"
fi
echo "Building spicebot..."
go build -o bin/spicebot ./cmd/bot

NEEDS_PLAYBOT=0
for st in "${SEATS[@]}"; do
  if [ "$st" = "playbot" ] || [ "$st" = "playbot-fixed" ]; then
    NEEDS_PLAYBOT=1
    break
  fi
done
if [ "$NEEDS_PLAYBOT" -eq 1 ]; then
  echo "Building playbot-fixed..."
  (cd ../playbot-fixed && go build -o ../spicebot/bin/playbot-fixed ./cmd/bot)
fi

# Provision up to SEATS_COUNT teams (8 seeded + dynamic House 09..N via admin API; keys stay in /tmp only)
# and optionally upload MAP_FILE.
TEAM_INFO_FILE="logs/$LABEL/.teams_runtime.json"
trap 'rm -f "$TEAM_INFO_FILE"' EXIT
python3 - "$SERVER" "$ADMIN" "$SEATS_COUNT" "$MAP_FILE" "$TEAM_INFO_FILE" <<'PY'
import json, sys
from pathlib import Path

server, admin, seats_n, map_file, out_path = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], Path(sys.argv[5])
repo_root = Path.cwd().parent
sys.path.insert(0, str(repo_root / "tools"))
import tournament  # noqa: E402

api = tournament.ApiClient(server, admin)
teams = tournament.ensure_teams(api, seats_n)
map_id = None
if map_file:
    mp = Path(map_file)
    if not mp.is_absolute():
        mp = (Path.cwd() / mp).resolve()
    map_id = tournament.upload_map_file(api, mp)

out_path.write_text(json.dumps({
    "teams": [{"id": tid, "name": nm, "key": key} for tid, nm, key in teams],
    "mapId": map_id,
}), encoding="utf-8")
PY

TEAM_IDS_JSON=$(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps([t['id'] for t in d['teams']]))" "$TEAM_INFO_FILE")
MAP_ID_JSON=$(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print('null' if d['mapId'] is None else d['mapId'])" "$TEAM_INFO_FILE")
mapfile -t NAMES < <(python3 -c "import json,sys; [print(t['name']) for t in json.load(open(sys.argv[1]))['teams']]" "$TEAM_INFO_FILE")
mapfile -t KEYS  < <(python3 -c "import json,sys; [print(t['key'])  for t in json.load(open(sys.argv[1]))['teams']]" "$TEAM_INFO_FILE")

H="X-Admin-Secret: $ADMIN"
BODY=$(printf '{"name":"spicebot-%s","tickIntervalMs":%s,"playingTicks":%s,"auctionRoundDurationSeconds":%s,"startingBalance":%s,"participatingTeamIds":%s,"mapId":%s}' "$LABEL" "$TICK_MS" "$TICKS" "$AUCTION_SEC" "$BALANCE" "$TEAM_IDS_JSON" "$MAP_ID_JSON")
RESP=$(curl -s -X POST "$SERVER/admin/game/init" -H "$H" -H 'Content-Type: application/json' -d "$BODY")
GID=$(echo "$RESP" | python3 -c "import json,sys;print(json.load(sys.stdin).get('gameId',''))" 2>/dev/null || true)
if [ -z "$GID" ]; then echo "Could not create the game. Server said: $RESP"; exit 1; fi
curl -sf -X POST "$SERVER/admin/game/$GID/publish" -H "$H" >/dev/null
echo "Game $GID: $SEATS_COUNT seats, $TICKS ticks x ${TICK_MS}ms, auction rounds ${AUCTION_SEC}s, mapId=$MAP_ID_JSON"

PIDS=()
for i in "${!SEATS[@]}"; do
  st=${SEATS[$i]}
  log="logs/$LABEL/seat$i-$(basename "$st").log"
  MEM_ARGS=()
  if [ -n "$MEMORY_DIR" ]; then
    MEM_ARGS=(--memory "$MEMORY_DIR/seat$i.json")
  fi
  if [ "$st" = ext ]; then
    continue   # seat played by a bot started elsewhere (e.g. scripts/compete.sh rehearsal)
  elif [ "$st" = "playbot" ] || [ "$st" = "playbot-fixed" ]; then
    PLAYBOT_DUR=$(( TICKS / 10 ))
    [ "$PLAYBOT_DUR" -lt 2 ] && PLAYBOT_DUR=2
    [ "$PLAYBOT_DUR" -gt 20 ] && PLAYBOT_DUR=20
    bin/playbot-fixed --server "$SERVER" --api-key "${KEYS[$i]}" --contract-dur "$PLAYBOT_DUR" > "$log" 2>&1 &
  elif [ "$st" = naive ]; then
    NAIVE_DUR=$(( TICKS / 10 ))
    [ "$NAIVE_DUR" -lt 2 ] && NAIVE_DUR=2
    [ "$NAIVE_DUR" -gt 20 ] && NAIVE_DUR=20
    bin/spicebot --server "$SERVER" --api-key "${KEYS[$i]}" --strategy naive --contract-dur "$NAIVE_DUR" > "$log" 2>&1 &
  elif [[ "$st" =~ ^(shark|sniper|hoarder|warrior)$ ]]; then
    # shellcheck disable=SC2086
    bin/spicebot --server "$SERVER" --api-key "${KEYS[$i]}" --strategy C --persona "$st" --playing-ticks "$TICKS" "${MEM_ARGS[@]}" $EXTRA_ARGS > "$log" 2>&1 &
  elif [ "$st" = old ]; then
    "${OLD_BIN:?set OLD_BIN to an older spicebot binary}" --server "$SERVER" --api-key "${KEYS[$i]}" --strategy C --playing-ticks "$TICKS" > "$log" 2>&1 &
  elif [[ "$st" == *.json ]]; then
    [ -f "$st" ] || st="params/$st"   # plain names are looked up in params/
    # shellcheck disable=SC2086
    bin/spicebot --server "$SERVER" --api-key "${KEYS[$i]}" --strategy C --params "$st" --playing-ticks "$TICKS" "${MEM_ARGS[@]}" $EXTRA_ARGS > "$log" 2>&1 &
  else
    # shellcheck disable=SC2086
    bin/spicebot --server "$SERVER" --api-key "${KEYS[$i]}" --strategy "$st" --playing-ticks "$TICKS" "${MEM_ARGS[@]}" $EXTRA_ARGS > "$log" 2>&1 &
  fi
  PIDS+=($!)
done
trap 'kill "${PIDS[@]}" 2>/dev/null || true; rm -f "$TEAM_INFO_FILE"' INT TERM EXIT

if [ "$SEATS_COUNT" -gt 8 ]; then sleep 8; else sleep 5; fi
curl -sf -X POST "$SERVER/admin/game/$GID/start-auction" -H "$H" >/dev/null
echo "Auction started. Waiting for the game to finish (Ctrl+C stops the bots)..."
wait "${PIDS[@]}" || true

curl -sf "$SERVER/leaderboard" -H "X-Api-Key: ${KEYS[0]}" > "logs/$LABEL/leaderboard.json"
python3 - "logs/$LABEL/leaderboard.json" "$TEAM_INFO_FILE" "${SEATS[@]}" <<'PY'
import json, sys
lb = json.load(open(sys.argv[1]))
teams = json.load(open(sys.argv[2]))["teams"]
seats = sys.argv[3:]
seat = {t["name"]: seats[i] for i, t in enumerate(teams) if i < len(seats)}
rows = lb if isinstance(lb, list) else lb.get("entries", lb.get("leaderboard", []))
print("\nLeaderboard")
for rank, e in enumerate(rows, start=1):
    print(f"  #{rank:2d} {e['teamName']:14s} {seat.get(e['teamName'],'?'):20s} {e['score']:>10}")
PY
echo "Logs: logs/$LABEL/"
