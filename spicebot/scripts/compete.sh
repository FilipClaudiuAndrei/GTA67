#!/usr/bin/env bash
# Competition launcher for spicebot (WSL / Linux bash).
# Usage:
#   scripts/compete.sh --server URL --api-key KEY [--params FILE] [--memory FILE]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

SERVER=""
API_KEY=""
PARAMS_FILE="$ROOT_DIR/params/anca-championship.json"
MEMORY_FILE=""
STRATEGY="C"
EXTRA_ARGS=()

usage() {
  cat <<'EOF'
Usage: scripts/compete.sh --server URL --api-key KEY [--params FILE] [--memory FILE] [--strategy A|B|C] [-- extra-bot-flags...]

Options:
  --server URL      Game server base URL (required)
  --api-key KEY     Team API key (required)
  --params FILE     Override the default params/anca-championship.json
  --memory FILE     Optional cross-game opponent memory JSON file
  --strategy STR    Bot strategy A, B, or C (default: C)
  -h, --help        Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --server)
      [[ $# -ge 2 ]] || { echo "ERROR: --server requires a value" >&2; usage >&2; exit 2; }
      SERVER="$2"; shift 2 ;;
    --server=*)
      SERVER="${1#*=}"; shift ;;
    --api-key)
      [[ $# -ge 2 ]] || { echo "ERROR: --api-key requires a value" >&2; usage >&2; exit 2; }
      API_KEY="$2"; shift 2 ;;
    --api-key=*)
      API_KEY="${1#*=}"; shift ;;
    --params)
      [[ $# -ge 2 ]] || { echo "ERROR: --params requires a value" >&2; usage >&2; exit 2; }
      PARAMS_FILE="$2"; shift 2 ;;
    --params=*)
      PARAMS_FILE="${1#*=}"; shift ;;
    --memory)
      [[ $# -ge 2 ]] || { echo "ERROR: --memory requires a value" >&2; usage >&2; exit 2; }
      MEMORY_FILE="$2"; shift 2 ;;
    --memory=*)
      MEMORY_FILE="${1#*=}"; shift ;;
    --strategy)
      [[ $# -ge 2 ]] || { echo "ERROR: --strategy requires a value" >&2; usage >&2; exit 2; }
      STRATEGY="$2"; shift 2 ;;
    --strategy=*)
      STRATEGY="${1#*=}"; shift ;;
    -h|--help)
      usage; exit 0 ;;
    --)
      shift
      EXTRA_ARGS+=("$@")
      break ;;
    *)
      echo "ERROR: Unknown argument: $1" >&2
      usage >&2
      exit 2 ;;
  esac
done

if [[ -z "$SERVER" ]]; then
  echo "ERROR: --server is required" >&2
  usage >&2
  exit 2
fi
if [[ -z "$API_KEY" ]]; then
  echo "ERROR: --api-key is required" >&2
  usage >&2
  exit 2
fi
if [[ -n "$PARAMS_FILE" && ! -f "$PARAMS_FILE" ]]; then
  echo "ERROR: --params file not found: $PARAMS_FILE" >&2
  exit 2
fi

# Trim any trailing slash on SERVER URL
SERVER="${SERVER%/}"

BOT_BIN="${COMPETE_BOT_BIN:-$ROOT_DIR/bin/spicebot}"
LOG_DIR="${COMPETE_LOG_DIR:-$ROOT_DIR/logs}"
MAX_RESTARTS="${COMPETE_MAX_RESTARTS:-5}"
RESTART_DELAY="${COMPETE_RESTART_DELAY:-3}"

# --- 1. Build bin/spicebot if missing or older than Go sources ---
build_if_needed() {
  if [[ "${COMPETE_SKIP_BUILD:-0}" == "1" ]]; then
    return 0
  fi
  local need_build=0
  if [[ ! -x "$BOT_BIN" ]]; then
    need_build=1
  else
    local newer
    newer="$(find "$ROOT_DIR" -maxdepth 4 \( -name '*.go' -o -name 'go.mod' -o -name 'go.sum' \) -newer "$BOT_BIN" -print -quit 2>/dev/null || true)"
    if [[ -n "$newer" ]]; then
      need_build=1
    fi
  fi
  if [[ "$need_build" -eq 1 ]]; then
    mkdir -p "$(dirname "$BOT_BIN")"
    echo "[compete] Building $BOT_BIN ..."
    (cd "$ROOT_DIR" && go build -o "$BOT_BIN" ./cmd/bot)
    echo "[compete] Build complete: $BOT_BIN"
  else
    echo "[compete] Binary up to date: $BOT_BIN"
  fi
}

build_if_needed
if [[ "${COMPETE_BUILD_ONLY:-0}" == "1" ]]; then
  exit 0
fi

# --- 2. Preflight: verify server & API key and print map summary ---
TEAM_NAME=""

run_preflight() {
  if [[ -n "${COMPETE_PREFLIGHT_CMD:-}" ]]; then
    eval "$COMPETE_PREFLIGHT_CMD"
    return $?
  fi
  python3 - "$SERVER" "$API_KEY" <<'PYEOF'
import json
import sys
import urllib.error
import urllib.request

base, api_key = sys.argv[1], sys.argv[2]

def get_json(path: str):
    req = urllib.request.Request(
        f"{base}{path}",
        headers={"X-Api-Key": api_key, "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace").strip()
        except Exception:
            pass
        if e.code in (401, 403):
            print(f"ERROR: API key rejected on {path} (HTTP {e.code}): {body}", file=sys.stderr)
        else:
            print(f"ERROR: Server returned HTTP {e.code} on {path}: {body}", file=sys.stderr)
        sys.exit(1)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        print(f"ERROR: Cannot reach server at {base}{path}: {e}", file=sys.stderr)
        sys.exit(1)

me = get_json("/teams/me")
state = get_json("/game/state")
suppliers = get_json("/suppliers")

team = me.get("teamName", "unknown")
disp = me.get("displayName", team)
bal = me.get("balance", 0)
phase = state.get("phase", "unknown")
tick = state.get("tick", 0)
game_name = state.get("gameName") or "unnamed"
stores = state.get("stores") or []
zones = state.get("zones") or []
total_pop = sum(int(z.get("population", 0)) for z in zones)
aset = state.get("auctionSettings") or {}
round_sec = aset.get("roundDurationSeconds", "?")
max_stores = aset.get("maxStoresPerTeam", "?")
start_bal = aset.get("startingBalance", "?")
playing_ticks = state.get("playingTicks") or aset.get("playingTicks") or "hidden (probed at PLAYING)"
prices = [int(s.get("pricePerUnit", 0)) for s in suppliers]
price_str = f"{min(prices)}..{max(prices)}" if prices else "none"

print(f"[preflight] Team: {team} (display: {disp}, balance: {bal})")
print(f"[preflight] Game: {game_name} | Phase: {phase} (tick={tick})")
print(f"[preflight] Map: {len(stores)} stores, {len(zones)} zones (total pop={total_pop}), {len(suppliers)} suppliers (prices {price_str})")
print(f"[preflight] Settings: playingTicks={playing_ticks}, auctionRoundSeconds={round_sec}, maxStoresPerTeam={max_stores}, startingBalance={start_bal}")
PYEOF
}

PREFLIGHT_OUT="$(run_preflight)"
echo "$PREFLIGHT_OUT"
TEAM_NAME="$(printf '%s\n' "$PREFLIGHT_OUT" | sed -n 's/^\[preflight\] Team: \([^(]*[^ (]\).*/\1/p' | head -n 1)"

get_server_phase() {
  if [[ -n "${COMPETE_PHASE_CMD:-}" ]]; then
    eval "$COMPETE_PHASE_CMD"
    return $?
  fi
  python3 - "$SERVER" "$API_KEY" <<'PYEOF'
import json
import sys
import urllib.request

base, api_key = sys.argv[1], sys.argv[2]
req = urllib.request.Request(
    f"{base}/game/state",
    headers={"X-Api-Key": api_key, "Accept": "application/json"},
    method="GET",
)
try:
    with urllib.request.urlopen(req, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        print(data.get("phase", "UNKNOWN"))
except Exception:
    print("UNREACHABLE")
PYEOF
}

fetch_leaderboard_score() {
  [[ -n "${COMPETE_PHASE_CMD:-}" ]] && return 0
  python3 - "$SERVER" "$API_KEY" "$TEAM_NAME" <<'PYEOF'
import json
import sys
import urllib.request

base, api_key, team = sys.argv[1], sys.argv[2], sys.argv[3]
req = urllib.request.Request(
    f"{base}/leaderboard",
    headers={"X-Api-Key": api_key, "Accept": "application/json"},
    method="GET",
)
try:
    with urllib.request.urlopen(req, timeout=5) as resp:
        rows = json.loads(resp.read().decode("utf-8"))
    for idx, r in enumerate(rows, start=1):
        if r.get("teamName") == team:
            print(f"position={idx} team=\"{team}\" score={r.get('score')} balance={r.get('balance')} totalRevenue={r.get('totalRevenue')}")
            break
except Exception:
    pass
PYEOF
}

# --- 3. Launch bot with timestamped log & auto-restart until FINISHED ---
mkdir -p "$LOG_DIR"
STAMP="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/spicebot_${STAMP}.log"

BOT_ARGS=(--server "$SERVER" --api-key "$API_KEY" --strategy "$STRATEGY")
if [[ -n "$PARAMS_FILE" ]]; then
  BOT_ARGS+=(--params "$PARAMS_FILE")
fi
if [[ -n "$MEMORY_FILE" ]]; then
  BOT_ARGS+=(--memory "$MEMORY_FILE")
fi
if [[ ${#EXTRA_ARGS[@]} -gt 0 ]]; then
  BOT_ARGS+=("${EXTRA_ARGS[@]}")
fi

STOP_REQUESTED=0
on_signal() {
  STOP_REQUESTED=1
}
trap on_signal INT TERM

echo "[compete] Logging to $LOG_FILE"
restarts=0
final_rc=0

while true; do
  attempt=$((restarts + 1))
  echo "[compete] Launching $BOT_BIN (attempt $attempt)..." | tee -a "$LOG_FILE"

  set +e
  "$BOT_BIN" "${BOT_ARGS[@]}" 2>&1 | tee -a "$LOG_FILE"
  bot_rc="${PIPESTATUS[0]}"
  set -e

  if [[ "$STOP_REQUESTED" -eq 1 ]]; then
    echo "[compete] Interrupted by user; exiting." | tee -a "$LOG_FILE"
    final_rc=130
    break
  fi

  phase="$(get_server_phase || echo "UNKNOWN")"
  if [[ "$phase" == "FINISHED" ]]; then
    echo "[compete] Game phase is FINISHED (bot exit=$bot_rc)." | tee -a "$LOG_FILE"
    final_rc=0
    break
  fi

  if [[ "$restarts" -ge "$MAX_RESTARTS" ]]; then
    echo "[compete] Max restarts ($MAX_RESTARTS) reached while phase=$phase (last exit=$bot_rc); giving up." | tee -a "$LOG_FILE" >&2
    final_rc=1
    break
  fi

  restarts=$((restarts + 1))
  echo "[compete] Bot exited (code=$bot_rc) while phase=$phase; restarting ($restarts/$MAX_RESTARTS) in ${RESTART_DELAY}s..." | tee -a "$LOG_FILE" >&2
  if [[ "$RESTART_DELAY" -gt 0 ]]; then
    sleep "$RESTART_DELAY"
  fi
done

# --- 4. Print final score line ---
FINAL_LINE="$(grep -E 'msg="game finished"|game finished' "$LOG_FILE" | tail -n 1 || true)"
if [[ -n "$FINAL_LINE" ]]; then
  echo "[compete] Final score: $FINAL_LINE"
else
  LB_LINE="$(fetch_leaderboard_score || true)"
  if [[ -n "$LB_LINE" ]]; then
    echo "[compete] Final score: $LB_LINE"
  else
    echo "[compete] Final score: unavailable (see $LOG_FILE)"
  fi
fi

exit "$final_rc"
