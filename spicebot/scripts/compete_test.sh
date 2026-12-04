#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COMPETE="$SCRIPT_DIR/compete.sh"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

PASS=0
FAIL=0

assert_eq() {
  local label="$1" got="$2" want="$3"
  if [[ "$got" == "$want" ]]; then
    echo "PASS: $label"
    PASS=$((PASS + 1))
  else
    echo "FAIL: $label (got='$got', want='$want')" >&2
    FAIL=$((FAIL + 1))
  fi
}

assert_contains() {
  local label="$1" hay="$2" needle="$3"
  if [[ "$hay" == *"$needle"* ]]; then
    echo "PASS: $label"
    PASS=$((PASS + 1))
  else
    echo "FAIL: $label (expected '$needle' in output)" >&2
    echo "  output: $hay" >&2
    FAIL=$((FAIL + 1))
  fi
}

TMPDIR_TEST="$(mktemp -d)"
trap 'rm -rf "$TMPDIR_TEST"' EXIT

# 1. Argument parsing tests
set +e
out="$(bash "$COMPETE" 2>&1)"; rc=$?
set -e
assert_eq "missing args exits non-zero" "$([[ $rc -ne 0 ]] && echo 1 || echo 0)" "1"
assert_contains "missing args mentions --server" "$out" "--server"

set +e
out="$(bash "$COMPETE" --server http://localhost:1 --unknown-flag foo 2>&1)"; rc=$?
set -e
assert_eq "unknown flag exits non-zero" "$([[ $rc -ne 0 ]] && echo 1 || echo 0)" "1"
assert_contains "unknown flag mentions error" "$out" "Unknown"

set +e
out="$(bash "$COMPETE" --server http://localhost:1 --api-key k --params "$TMPDIR_TEST/nope.json" 2>&1)"; rc=$?
set -e
assert_eq "missing --params file exits non-zero" "$([[ $rc -ne 0 ]] && echo 1 || echo 0)" "1"

# 2. Build step test (builds when missing, skips when fresh, rebuilds when stale)
TEST_BIN="$TMPDIR_TEST/spicebot-test-bin"
set +e
out="$(COMPETE_BOT_BIN="$TEST_BIN" COMPETE_BUILD_ONLY=1 bash "$COMPETE" --server http://localhost:1 --api-key k 2>&1)"; rc=$?
set -e
assert_eq "build-only missing binary exits 0" "$rc" "0"
assert_eq "binary created" "$([[ -x "$TEST_BIN" ]] && echo 1 || echo 0)" "1"
assert_contains "reports building binary" "$out" "Building"

# Up-to-date binary should NOT rebuild
mtime1="$(stat -c %Y "$TEST_BIN")"
sleep 1
set +e
out="$(COMPETE_BOT_BIN="$TEST_BIN" COMPETE_BUILD_ONLY=1 bash "$COMPETE" --server http://localhost:1 --api-key k 2>&1)"; rc=$?
set -e
mtime2="$(stat -c %Y "$TEST_BIN")"
assert_eq "fresh binary skips rebuild" "$mtime2" "$mtime1"

# Stale binary (older than source) MUST rebuild
touch -t 202001010000 "$TEST_BIN"
set +e
out="$(COMPETE_BOT_BIN="$TEST_BIN" COMPETE_BUILD_ONLY=1 bash "$COMPETE" --server http://localhost:1 --api-key k 2>&1)"; rc=$?
set -e
assert_eq "stale binary exits 0" "$rc" "0"
assert_contains "stale binary triggers rebuild" "$out" "Building"

# 3. Restart loop test A: fake bot crashes twice, finishes on 3rd attempt
FAKE_BOT="$TMPDIR_TEST/fake_bot.sh"
COUNT_FILE="$TMPDIR_TEST/count.txt"
ARGS_FILE="$TMPDIR_TEST/args.txt"
PHASE_FILE="$TMPDIR_TEST/phase.txt"
PARAMS_FILE="$TMPDIR_TEST/best.json"
LOG_DIR="$TMPDIR_TEST/logs"
echo '{}' > "$PARAMS_FILE"
echo '0' > "$COUNT_FILE"
echo 'PLAYING' > "$PHASE_FILE"

cat > "$FAKE_BOT" <<'EOF'
#!/usr/bin/env bash
c="$(cat "$COUNT_FILE")"
c=$((c + 1))
echo "$c" > "$COUNT_FILE"
echo "$*" >> "$ARGS_FILE"
if [[ "$c" -lt 3 ]]; then
  echo "time=2026-12-04T21:00:00Z level=ERROR msg=\"simulated crash\" attempt=$c" >&2
  exit 1
fi
echo "FINISHED" > "$PHASE_FILE"
echo 'time=2026-12-04T21:01:00Z level=INFO msg="game finished" position=1 score=987654 balance=987654' >&2
exit 0
EOF
chmod +x "$FAKE_BOT"

set +e
out="$(
  COUNT_FILE="$COUNT_FILE" ARGS_FILE="$ARGS_FILE" PHASE_FILE="$PHASE_FILE" \
  COMPETE_BOT_BIN="$FAKE_BOT" \
  COMPETE_SKIP_BUILD=1 \
  COMPETE_LOG_DIR="$LOG_DIR" \
  COMPETE_RESTART_DELAY=0 \
  COMPETE_PREFLIGHT_CMD="echo 'Map summary: fake ok'" \
  COMPETE_PHASE_CMD="cat '$PHASE_FILE'" \
  bash "$COMPETE" --server http://example.test:8080 --api-key secret-key --params "$PARAMS_FILE" --memory "$TMPDIR_TEST/mem.json" 2>&1
)"; rc=$?
set -e
assert_eq "restart recovery exits 0" "$rc" "0"
assert_eq "fake bot launched 3 times" "$(cat "$COUNT_FILE")" "3"
assert_contains "prints final score line" "$out" "score=987654"
assert_contains "passes --params on every attempt" "$(head -n 1 "$ARGS_FILE")" "--params $PARAMS_FILE"
assert_contains "passes --memory on every attempt" "$(tail -n 1 "$ARGS_FILE")" "--memory $TMPDIR_TEST/mem.json"
assert_eq "created timestamped log in logs dir" "$(ls -1 "$LOG_DIR"/spicebot_*.log 2>/dev/null | wc -l | tr -d ' ')" "1"

# 4. Restart loop test B: fake bot always crashes -> stops after max 5 restarts (6 runs)
echo '0' > "$COUNT_FILE"
echo 'PLAYING' > "$PHASE_FILE"
ALWAYS_CRASH="$TMPDIR_TEST/crash_bot.sh"
cat > "$ALWAYS_CRASH" <<'EOF'
#!/usr/bin/env bash
c="$(cat "$COUNT_FILE")"
c=$((c + 1))
echo "$c" > "$COUNT_FILE"
exit 2
EOF
chmod +x "$ALWAYS_CRASH"

set +e
out="$(
  COUNT_FILE="$COUNT_FILE" PHASE_FILE="$PHASE_FILE" \
  COMPETE_BOT_BIN="$ALWAYS_CRASH" \
  COMPETE_SKIP_BUILD=1 \
  COMPETE_LOG_DIR="$TMPDIR_TEST/logs2" \
  COMPETE_RESTART_DELAY=0 \
  COMPETE_PREFLIGHT_CMD="echo 'Map summary: fake ok'" \
  COMPETE_PHASE_CMD="cat '$PHASE_FILE'" \
  bash "$COMPETE" --server http://example.test:8080 --api-key secret-key 2>&1
)"; rc=$?
set -e
assert_eq "max restarts exits non-zero" "$([[ $rc -ne 0 ]] && echo 1 || echo 0)" "1"
assert_eq "runs initial + 5 restarts = 6" "$(cat "$COUNT_FILE")" "6"
assert_contains "reports max restarts reached" "$out" "Max restarts"
assert_contains "captures real bot exit code" "$out" "code=2"

echo "Summary: PASS=$PASS FAIL=$FAIL"
[[ "$FAIL" -eq 0 ]]
