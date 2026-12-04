#!/usr/bin/env python3
"""Local tournament harness for The Spice Rush.

Starts (or reuses) the local game-server, builds Go bots (playbot-fixed and
spicebot) once into a temp directory, rotates seats across N games, logs
per-game scores and per-tick telemetry to CSV via the Spectator SSE + REST API,
and prints a summary table.

Run inside WSL (where Java 25, Maven, Go 1.22+, and Python 3 are installed):
    python3 tools/tournament.py --games 2 --playing-ticks 500 --tick-ms 500
    python3 tools/tournament.py --strategies A,B,C --games 5 --playing-ticks 500 --tick-ms 500
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import http.client
import json
import math
import os
import shlex
import signal
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Seeded local demo keys from README.md (ordered by seat 0..7)
README_TEAMS: list[tuple[str, str]] = [
    ("Team Alpha", "alpha-key-0000000100000000000000"),
    ("Team Beta", "beta-key-00000000200000000000000"),
    ("Team Gamma", "gamma-key-0000000300000000000000"),
    ("Team Delta", "delta-key-0000000400000000000000"),
    ("Team Epsilon", "epsilon-key-00000050000000000000"),
    ("Team Zeta", "zeta-key-00000006000000000000000"),  # README omits 1 trailing 0; verified vs Liquibase 005 SHA-256
    ("Team Eta", "eta-key-000000007000000000000000"),
    ("Team Theta", "theta-key-0000000800000000000000"),
]
SPECTATOR_KEY = "spectator00000000000000000000000"


@dataclass(frozen=True)
class BotSpec:
    bot_type: str  # "playbot" or "spicebot"
    strategy: str  # "" for playbot, "A"/"B"/"C" for spicebot
    label: str  # human-readable label e.g. "playbot-fixed" or "spicebot:A"


@dataclass
class SeatAssignment:
    seat_index: int
    team_id: int
    team_name: str
    api_key: str
    spec: BotSpec


class ApiClient:
    """Thin stdlib HTTP JSON client for game-server."""

    def __init__(self, base_url: str, admin_secret: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.admin_secret = admin_secret
        parsed = urllib.parse.urlparse(self.base_url)
        self.scheme = parsed.scheme or "http"
        self.host = parsed.hostname or "127.0.0.1"
        self.port = parsed.port or (443 if self.scheme == "https" else 80)

    def request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        admin: bool = False,
        api_key: str | None = None,
        timeout: float = 15.0,
    ) -> tuple[int, Any]:
        url = f"{self.base_url}{path}"
        headers: dict[str, str] = {"Accept": "application/json"}
        if admin:
            headers["X-Admin-Secret"] = self.admin_secret
        if api_key:
            headers["X-Api-Key"] = api_key
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, (json.loads(raw) if raw.strip() else None)
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw) if raw.strip() else None
            except json.JSONDecodeError:
                parsed = raw
            return e.code, parsed

    def is_healthy(self) -> bool:
        try:
            status, _ = self.request("GET", "/health", timeout=2.0)
            return status == 200
        except Exception:
            return False


class KeepAliveSpectatorClient:
    """Persistent HTTP connection for fast Spectator REST reads inside tick loop."""

    def __init__(self, host: str, port: int, api_key: str) -> None:
        self.host = host
        self.port = port
        self.api_key = api_key
        self._conn: http.client.HTTPConnection | None = None

    def _ensure(self) -> http.client.HTTPConnection:
        if self._conn is None:
            self._conn = http.client.HTTPConnection(self.host, self.port, timeout=5.0)
        return self._conn

    def get_json(self, path: str) -> Any:
        for attempt in range(2):
            try:
                conn = self._ensure()
                conn.request("GET", path, headers={"X-Api-Key": self.api_key})
                resp = conn.getresponse()
                raw = resp.read()
                if resp.status == 200 and raw:
                    return json.loads(raw.decode("utf-8"))
                return None
            except Exception:
                self.close()
                if attempt == 1:
                    return None
        return None

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None


class SpectatorTickLogger:
    """Listens on Spectator SSE /stream and writes per-tick & per-store CSV rows."""

    def __init__(
        self,
        api: ApiClient,
        run_id: str,
        game_index: int,
        game_id: int,
        matchup_label: str,
        assignments_by_name: dict[str, SeatAssignment],
        ticks_writer: csv.writer,
        stores_writer: csv.writer | None,
        csv_lock: threading.Lock,
        collect_store_detail: bool,
    ) -> None:
        self.api = api
        self.run_id = run_id
        self.game_index = game_index
        self.game_id = game_id
        self.matchup_label = matchup_label
        self.assignments_by_name = assignments_by_name
        self.ticks_writer = ticks_writer
        self.stores_writer = stores_writer
        self.csv_lock = csv_lock
        self.collect_store_detail = collect_store_detail

        self.finished_event = threading.Event()
        self.stop_event = threading.Event()
        self.connected_event = threading.Event()
        self.last_logged_tick = 0
        self.last_phase = "LOBBY"
        self.ticks_logged = 0
        self.final_leaderboard: dict[str, dict[str, Any]] = {}
        self._thread: threading.Thread | None = None
        self._conn: http.client.HTTPConnection | None = None
        self._rest = KeepAliveSpectatorClient(api.host, api.port, SPECTATOR_KEY)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name="spectator-sse")
        self._thread.start()
        self.connected_event.wait(timeout=5.0)

    def stop(self) -> None:
        self.stop_event.set()
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self._rest.close()

    def _run(self) -> None:
        while not self.stop_event.is_set() and not self.finished_event.is_set():
            try:
                conn = http.client.HTTPConnection(self.api.host, self.api.port, timeout=30.0)
                self._conn = conn
                conn.request(
                    "GET",
                    "/stream",
                    headers={
                        "X-Api-Key": SPECTATOR_KEY,
                        "Accept": "text/event-stream",
                        "Cache-Control": "no-cache",
                    },
                )
                resp = conn.getresponse()
                if resp.status != 200:
                    time.sleep(0.5)
                    continue
                self.connected_event.set()

                event_name = ""
                data_lines: list[str] = []
                while not self.stop_event.is_set():
                    raw_line = resp.fp.readline()
                    if not raw_line:
                        break
                    line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                    if line == "":
                        if data_lines:
                            self._handle_event(event_name, "\n".join(data_lines))
                        event_name = ""
                        data_lines = []
                    elif line.startswith("event:"):
                        event_name = line[6:].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[5:].lstrip())
            except Exception:
                if not self.stop_event.is_set() and not self.finished_event.is_set():
                    time.sleep(0.3)
            finally:
                if self._conn is not None:
                    try:
                        self._conn.close()
                    except Exception:
                        pass
                    self._conn = None

    def _handle_event(self, event_name: str, data_str: str) -> None:
        if event_name != "tick":
            return
        try:
            payload = json.loads(data_str)
        except json.JSONDecodeError:
            return

        tick = int(payload.get("tick", 0))
        phase = str(payload.get("phase", ""))
        leaderboard = payload.get("leaderboard") or []
        self.last_phase = phase

        if phase == "FINISHED":
            for entry in leaderboard:
                self.final_leaderboard[entry["teamName"]] = entry

        if tick > self.last_logged_tick and phase in ("PLAYING", "FINISHED"):
            self._log_tick(tick, phase, leaderboard)
            self.last_logged_tick = tick
            self.ticks_logged += 1

        if phase == "FINISHED":
            self.finished_event.set()

    def _log_tick(self, tick: int, phase: str, leaderboard: list[dict[str, Any]]) -> None:
        # Fetch full store state once per tick via Spectator key (sees prices, ratings, financials)
        state = self._rest.get_json("/game/state") or {}
        stores = state.get("stores") or []

        team_stores: dict[str, list[dict[str, Any]]] = {name: [] for name in self.assignments_by_name}
        store_rows: list[list[Any]] = []

        for st in stores:
            owner = st.get("owner")
            if not owner or owner not in team_stores:
                continue
            store_id = st.get("id")
            rating = st.get("rating")
            pricing_list = st.get("pricing") or []
            price = pricing_list[0].get("price") if pricing_list else ""
            financials = st.get("financials") or {}
            store_rev = financials.get("totalRevenue", "")

            inv_qty: int | str = ""
            shelf_cap: int | str = ""
            if self.collect_store_detail and store_id is not None:
                detail = self._rest.get_json(f"/stores/{store_id}") or {}
                shelf_cap = detail.get("shelfCapacity", "")
                inv_items = detail.get("inventory") or []
                inv_qty = sum(int(i.get("quantity", 0)) for i in inv_items)

            rec = {
                "rating": float(rating) if rating is not None else 0.0,
                "price": int(price) if price != "" else None,
                "inv": int(inv_qty) if inv_qty != "" else None,
            }
            team_stores[owner].append(rec)

            if self.stores_writer is not None:
                seat = self.assignments_by_name[owner]
                store_rows.append(
                    [
                        self.run_id,
                        self.game_index,
                        self.game_id,
                        self.matchup_label,
                        tick,
                        store_id,
                        st.get("name", ""),
                        owner,
                        seat.spec.bot_type,
                        seat.spec.strategy,
                        f"{float(rating):.6f}" if rating is not None else "",
                        price,
                        inv_qty,
                        shelf_cap,
                        store_rev,
                    ]
                )

        tick_rows: list[list[Any]] = []
        for entry in leaderboard:
            team_name = entry.get("teamName", "")
            seat = self.assignments_by_name.get(team_name)
            if seat is None:
                continue
            owned = team_stores.get(team_name, [])
            avg_rating = (
                f"{sum(s['rating'] for s in owned) / len(owned):.6f}" if owned else ""
            )
            priced = [s["price"] for s in owned if s["price"] is not None]
            avg_price = f"{sum(priced) / len(priced):.2f}" if priced else ""
            invs = [s["inv"] for s in owned if s["inv"] is not None]
            total_inv = sum(invs) if invs else (0 if self.collect_store_detail else "")
            tick_rows.append(
                [
                    self.run_id,
                    self.game_index,
                    self.game_id,
                    self.matchup_label,
                    tick,
                    phase,
                    seat.seat_index,
                    team_name,
                    seat.spec.bot_type,
                    seat.spec.strategy,
                    entry.get("score", ""),
                    entry.get("balance", ""),
                    entry.get("totalRevenue", ""),
                    len(owned),
                    avg_rating,
                    avg_price,
                    total_inv,
                    entry.get("classificationStatus") or "",
                ]
            )

        with self.csv_lock:
            self.ticks_writer.writerows(tick_rows)
            if self.stores_writer is not None and store_rows:
                self.stores_writer.writerows(store_rows)


def find_go_main_pkg(bot_dir: Path) -> str:
    """Detect the main package path inside a Go bot directory without modifying it."""
    candidates = [
        bot_dir / "cmd" / "bot",
        bot_dir / "cmd" / "spicebot",
    ]
    for cand in candidates:
        if cand.is_dir() and any(cand.glob("*.go")):
            return "./" + cand.relative_to(bot_dir).as_posix()
    cmd_dir = bot_dir / "cmd"
    if cmd_dir.is_dir():
        subdirs = [d for d in sorted(cmd_dir.iterdir()) if d.is_dir() and any(d.glob("*.go"))]
        if subdirs:
            return "./" + subdirs[0].relative_to(bot_dir).as_posix()
    if any(bot_dir.glob("*.go")):
        return "."
    raise FileNotFoundError(f"Could not find a Go main package in {bot_dir}")


def build_go_bot(bot_dir: Path, out_bin: Path) -> Path:
    if not bot_dir.is_dir():
        raise FileNotFoundError(f"Bot directory not found: {bot_dir}")
    pkg = find_go_main_pkg(bot_dir)
    out_bin.parent.mkdir(parents=True, exist_ok=True)
    print(f"[build] Building {bot_dir.name} ({pkg}) -> {out_bin}", flush=True)
    res = subprocess.run(
        ["go", "build", "-o", str(out_bin), pkg],
        cwd=str(bot_dir),
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"go build failed for {bot_dir} ({pkg}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return out_bin


def start_local_server(repo_root: Path, api: ApiClient, log_path: Path) -> subprocess.Popen[Any]:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_file = open(log_path, "w", encoding="utf-8")
    print(f"[server] Starting local game-server (logs: {log_path})...", flush=True)
    proc = subprocess.Popen(
        ["mvn", "spring-boot:run", "-Dspring-boot.run.profiles=local"],
        cwd=str(repo_root / "game-server"),
        stdout=log_file,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    deadline = time.time() + 120.0
    while time.time() < deadline:
        if proc.poll() is not None:
            log_file.close()
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
            raise RuntimeError(f"game-server exited early (code {proc.returncode}):\n{tail}")
        if api.is_healthy():
            print("[server] Local game-server is healthy.", flush=True)
            return proc
        time.sleep(1.0)
    stop_process_group(proc)
    raise TimeoutError("Timed out waiting for local game-server /health")


def stop_process_group(proc: subprocess.Popen[Any] | None, timeout: float = 8.0) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            proc.wait(timeout=3.0)
        except Exception:
            pass


def resolve_team_ids(api: ApiClient) -> list[tuple[int, str, str]]:
    """Map README team names + keys to live DB team IDs from GET /admin/teams."""
    status, teams = api.request("GET", "/admin/teams", admin=True)
    if status != 200 or not isinstance(teams, list):
        raise RuntimeError(f"GET /admin/teams failed: HTTP {status} {teams}")
    by_name = {t["name"]: int(t["id"]) for t in teams}
    resolved: list[tuple[int, str, str]] = []
    for name, key in README_TEAMS:
        if name not in by_name:
            raise RuntimeError(f"Expected seeded team '{name}' not found in /admin/teams: {list(by_name)}")
        resolved.append((by_name[name], name, key))
    return resolved


def cancel_active_games(api: ApiClient) -> None:
    """Ensure no CREATED/AUCTION/PLAYING game blocks initGame."""
    status, games = api.request("GET", "/admin/games", admin=True)
    if status == 200 and isinstance(games, list):
        for g in games:
            if g.get("status") in ("CREATED", "AUCTION", "PLAYING"):
                gid = g["id"]
                api.request("POST", f"/admin/game/{gid}/cancel", admin=True)
    # Also ensure live state is reset to LOBBY if stuck in FINISHED
    st_code, st_body = api.request("GET", "/admin/status", admin=True)
    if st_code == 200 and isinstance(st_body, dict) and st_body.get("phase") != "LOBBY":
        api.request("POST", "/admin/reset", admin=True)


def parse_lineup(lineup_str: str) -> list[BotSpec]:
    items = [s.strip() for s in lineup_str.split(",") if s.strip()]
    if len(items) != 8:
        raise ValueError(f"--lineup must specify exactly 8 bots, got {len(items)}: {items}")
    specs: list[BotSpec] = []
    for item in items:
        low = item.lower()
        if low in ("playbot", "playbot-fixed"):
            specs.append(BotSpec("playbot", "", "playbot-fixed"))
        elif low.startswith("spicebot:"):
            strat = item.split(":", 1)[1].strip()
            specs.append(BotSpec("spicebot", strat, f"spicebot:{strat}"))
        elif low == "spicebot":
            specs.append(BotSpec("spicebot", "A", "spicebot:A"))
        else:
            raise ValueError(f"Unknown bot token in --lineup: '{item}' (use playbot or spicebot:<A|B|C>)")
    return specs


def build_matchups(args: argparse.Namespace) -> list[tuple[str, list[BotSpec]]]:
    """Return list of (matchup_label, base_8_bot_lineup) to run for args.games each."""
    if args.lineup:
        return [("lineup", parse_lineup(args.lineup))]
    if args.strategies:
        strategies = [s.strip() for s in args.strategies.split(",") if s.strip()]
        ours_count = args.ours_count
        if not (1 <= ours_count <= 8):
            raise ValueError("--ours-count must be between 1 and 8")
        matchups: list[tuple[str, list[BotSpec]]] = []
        for strat in strategies:
            lineup = [BotSpec("spicebot", strat, f"spicebot:{strat}") for _ in range(ours_count)]
            lineup += [BotSpec("playbot", "", "playbot-fixed") for _ in range(8 - ours_count)]
            matchups.append((f"strategy_{strat}", lineup))
        return matchups
    # Default: 8x playbot-fixed sparring test
    return [("sparring_8x_playbot", [BotSpec("playbot", "", "playbot-fixed") for _ in range(8)])]


def rotate_lineup(base_lineup: list[BotSpec], shift: int) -> list[BotSpec]:
    """Rotate seat assignments so our bot(s) occupy seat (i + shift) % 8."""
    n = len(base_lineup)
    shift = shift % n
    if shift == 0:
        return list(base_lineup)
    return base_lineup[-shift:] + base_lineup[:-shift]


def launch_bot(
    seat: SeatAssignment,
    server_url: str,
    playbot_bin: Path | None,
    spicebot_bin: Path | None,
    playbot_extra: list[str],
    spicebot_extra: list[str],
    default_playbot_dur: int,
    log_path: Path,
) -> tuple[subprocess.Popen[Any], Any]:
    if seat.spec.bot_type == "playbot":
        assert playbot_bin is not None
        cmd = [str(playbot_bin), "--server", server_url, "--api-key", seat.api_key]
        if "--contract-dur" not in playbot_extra and not any(
            a.startswith("--contract-dur=") for a in playbot_extra
        ):
            cmd += ["--contract-dur", str(default_playbot_dur)]
        cmd += playbot_extra
    elif seat.spec.bot_type == "spicebot":
        assert spicebot_bin is not None
        cmd = [
            str(spicebot_bin),
            "--server",
            server_url,
            "--api-key",
            seat.api_key,
            f"--strategy={seat.spec.strategy}",
        ] + spicebot_extra
    else:
        raise ValueError(f"Unsupported bot_type: {seat.spec.bot_type}")

    log_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        cmd,
        stdout=fh,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return proc, fh


def wait_for_lobby_ready(
    api: ApiClient,
    assignments: list[SeatAssignment],
    bot_procs: list[tuple[SeatAssignment, subprocess.Popen[Any], Path]],
    timeout_s: float = 30.0,
) -> None:
    expected = {a.team_name for a in assignments}
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        # Check for early bot crashes
        for seat, proc, log_path in bot_procs:
            if proc.poll() is not None:
                tail = log_path.read_text(encoding="utf-8", errors="replace")[-1500:]
                raise RuntimeError(
                    f"Bot {seat.spec.label} ({seat.team_name}) exited early (code {proc.returncode}) "
                    f"during LOBBY:\n{tail}"
                )
        status, body = api.request("GET", "/admin/lobby", admin=True)
        if status == 200 and isinstance(body, dict):
            teams = body.get("teams") or []
            ready = {
                (t.get("name") or t.get("teamName"))
                for t in teams
                if (t.get("name") or t.get("teamName")) in expected
                and t.get("connected")
                and t.get("active")
            }
            if ready == expected:
                return
        time.sleep(0.25)
    status, body = api.request("GET", "/admin/lobby", admin=True)
    raise TimeoutError(f"Timed out waiting for all 8 bots to connect in LOBBY. Last /admin/lobby: {body}")


def run_single_game(
    *,
    api: ApiClient,
    args: argparse.Namespace,
    run_id: str,
    game_index: int,
    matchup_label: str,
    assignments: list[SeatAssignment],
    playbot_bin: Path | None,
    spicebot_bin: Path | None,
    playbot_extra: list[str],
    spicebot_extra: list[str],
    scores_writer: csv.writer,
    ticks_writer: csv.writer,
    stores_writer: csv.writer | None,
    csv_lock: threading.Lock,
    bot_logs_dir: Path,
) -> list[dict[str, Any]]:
    cancel_active_games(api)

    init_body: dict[str, Any] = {
        "name": f"tournament-{run_id}-{matchup_label}-g{game_index}",
        "tickIntervalMs": args.tick_ms,
        "playingTicks": args.playing_ticks,
        "auctionRoundDurationSeconds": args.auction_round_seconds,
        "startingBalance": args.starting_balance,
        "participatingTeamIds": [a.team_id for a in assignments],
        "mapId": args.map_id,
        "auctionStrategy": args.auction_strategy,
    }
    status, init_resp = api.request("POST", "/admin/game/init", body=init_body, admin=True)
    if status not in (200, 201) or not isinstance(init_resp, dict) or "gameId" not in init_resp:
        raise RuntimeError(f"POST /admin/game/init failed: HTTP {status} {init_resp}")
    game_id = int(init_resp["gameId"])

    status, pub_resp = api.request("POST", f"/admin/game/{game_id}/publish", admin=True)
    if status != 200:
        raise RuntimeError(f"POST /admin/game/{game_id}/publish failed: HTTP {status} {pub_resp}")

    default_playbot_dur = min(20, max(2, math.floor(args.playing_ticks * 0.1)))
    assignments_by_name = {a.team_name: a for a in assignments}

    ours_seats = [f"{a.team_name}({a.spec.label})" for a in assignments if a.spec.bot_type == "spicebot"]
    seat_summary = ", ".join(ours_seats) if ours_seats else "8x playbot-fixed"
    print(
        f"[game {game_index}] id={game_id} matchup={matchup_label} "
        f"ticks={args.playing_ticks}x{args.tick_ms}ms auction={args.auction_round_seconds}s "
        f"seats=[{seat_summary}]",
        flush=True,
    )

    bot_procs: list[tuple[SeatAssignment, subprocess.Popen[Any], Path]] = []
    bot_files: list[Any] = []
    spectator: SpectatorTickLogger | None = None
    t0 = time.time()
    try:
        for seat in assignments:
            safe_team = seat.team_name.replace(" ", "_")
            log_path = bot_logs_dir / f"g{game_index:03d}_id{game_id}_{safe_team}_{seat.spec.bot_type}.log"
            proc, fh = launch_bot(
                seat=seat,
                server_url=args.server,
                playbot_bin=playbot_bin,
                spicebot_bin=spicebot_bin,
                playbot_extra=playbot_extra,
                spicebot_extra=spicebot_extra,
                default_playbot_dur=default_playbot_dur,
                log_path=log_path,
            )
            bot_procs.append((seat, proc, log_path))
            bot_files.append(fh)

        wait_for_lobby_ready(api, assignments, bot_procs, timeout_s=30.0)

        spectator = SpectatorTickLogger(
            api=api,
            run_id=run_id,
            game_index=game_index,
            game_id=game_id,
            matchup_label=matchup_label,
            assignments_by_name=assignments_by_name,
            ticks_writer=ticks_writer,
            stores_writer=stores_writer,
            csv_lock=csv_lock,
            collect_store_detail=not args.skip_store_detail,
        )
        spectator.start()

        status, auc_resp = api.request("POST", f"/admin/game/{game_id}/start-auction", admin=True)
        if status != 200:
            raise RuntimeError(f"POST /admin/game/{game_id}/start-auction failed: HTTP {status} {auc_resp}")

        # Wait for game completion (SSE event + admin status watchdog)
        deadline = time.time() + args.game_timeout
        last_progress = time.time()
        while time.time() < deadline:
            if spectator.finished_event.wait(timeout=2.0):
                break
            st_code, gstatus = api.request("GET", f"/admin/game/{game_id}/status", admin=True)
            if st_code == 200 and isinstance(gstatus, dict):
                gst = gstatus.get("status")
                if gst in ("FINISHED", "CANCELLED"):
                    # Give SSE a short grace period to flush final tick
                    spectator.finished_event.wait(timeout=2.0)
                    break
                if time.time() - last_progress >= 20.0:
                    print(
                        f"  ... game {game_index} (id={game_id}) status={gst} "
                        f"tick={spectator.last_logged_tick}/{args.playing_ticks}",
                        flush=True,
                    )
                    last_progress = time.time()
        else:
            api.request("POST", f"/admin/game/{game_id}/cancel", admin=True)
            raise TimeoutError(f"Game {game_id} timed out after {args.game_timeout}s")

        elapsed = time.time() - t0
        # Give bots a moment to exit cleanly on FINISHED
        end_wait = time.time() + 5.0
        for _, proc, _ in bot_procs:
            rem = max(0.0, end_wait - time.time())
            try:
                proc.wait(timeout=rem)
            except subprocess.TimeoutExpired:
                pass

        # Fetch authoritative archived results + final leaderboard classifications
        res_code, res_body = api.request("GET", f"/admin/game/{game_id}/results", admin=True)
        if res_code != 200 or not isinstance(res_body, dict) or not res_body.get("resultsAvailable"):
            raise RuntimeError(f"GET /admin/game/{game_id}/results failed: HTTP {res_code} {res_body}")

        lb_code, lb_body = api.request("GET", "/leaderboard", api_key=SPECTATOR_KEY)
        class_by_team: dict[str, str] = {}
        if lb_code == 200 and isinstance(lb_body, list):
            for row in lb_body:
                class_by_team[row["teamName"]] = row.get("classificationStatus") or ""
        for tname, row in spectator.final_leaderboard.items():
            if tname not in class_by_team or not class_by_team[tname]:
                class_by_team[tname] = row.get("classificationStatus") or ""

        standings = res_body.get("standings") or []
        game_records: list[dict[str, Any]] = []
        score_rows: list[list[Any]] = []
        for s in standings:
            tname = s["teamName"]
            seat = assignments_by_name[tname]
            cls = class_by_team.get(tname, "")
            rec = {
                "run_id": run_id,
                "game_index": game_index,
                "game_id": game_id,
                "matchup_label": matchup_label,
                "seat_index": seat.seat_index,
                "team_name": tname,
                "bot_type": seat.spec.bot_type,
                "bot_strategy": seat.spec.strategy,
                "bot_label": seat.spec.label,
                "rank": int(s["rank"]),
                "score": int(s["finalScore"]),
                "balance": int(s["balance"]),
                "total_revenue": int(s["totalRevenue"]),
                "inventory_value": int(s["inventoryValue"]),
                "contract_refund_value": int(s["contractRefundValue"]),
                "owned_stores": int(s["ownedStores"]),
                "classification": cls,
                "ticks_logged": spectator.ticks_logged,
                "duration_s": round(elapsed, 2),
            }
            game_records.append(rec)
            score_rows.append(
                [
                    rec["run_id"],
                    rec["game_index"],
                    rec["game_id"],
                    rec["matchup_label"],
                    rec["seat_index"],
                    rec["team_name"],
                    rec["bot_type"],
                    rec["bot_strategy"],
                    rec["rank"],
                    rec["score"],
                    rec["balance"],
                    rec["total_revenue"],
                    rec["inventory_value"],
                    rec["contract_refund_value"],
                    rec["owned_stores"],
                    rec["classification"],
                    rec["ticks_logged"],
                    rec["duration_s"],
                ]
            )

        with csv_lock:
            scores_writer.writerows(score_rows)

        # Print per-game leaderboard
        print(
            f"  [done] game {game_index} (id={game_id}) in {elapsed:.1f}s "
            f"(ticks_logged={spectator.ticks_logged}/{args.playing_ticks})",
            flush=True,
        )
        for r in game_records:
            cls_tag = f" [{r['classification']}]" if r["classification"] else ""
            print(
                f"    #{r['rank']} {r['team_name']:12s} ({r['bot_label']:13s}) "
                f"score={r['score']:8d} bal={r['balance']:8d} rev={r['total_revenue']:8d} "
                f"inv={r['inventory_value']:6d} ref={r['contract_refund_value']:6d} "
                f"stores={r['owned_stores']}{cls_tag}",
                flush=True,
            )
        return game_records
    finally:
        if spectator is not None:
            spectator.stop()
        for _, proc, _ in bot_procs:
            stop_process_group(proc, timeout=3.0)
        for fh in bot_files:
            try:
                fh.close()
            except Exception:
                pass


def format_summary(all_records: list[dict[str, Any]]) -> str:
    """Build a summary grouped by (matchup_label, bot_label)."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in all_records:
        groups.setdefault((r["matchup_label"], r["bot_label"]), []).append(r)

    lines = [
        "=== TOURNAMENT SUMMARY ===",
        f"{'Matchup':20s} {'Bot':14s} {'N':>4s} {'MeanScore':>10s} {'Std':>8s} "
        f"{'Min':>9s} {'Max':>9s} {'MeanRank':>8s} {'Wins':>6s} {'DNQ':>4s} {'MeanStores':>10s}",
    ]
    for (matchup, bot_label), rows in sorted(groups.items()):
        scores = [r["score"] for r in rows]
        ranks = [r["rank"] for r in rows]
        stores = [r["owned_stores"] for r in rows]
        wins = sum(1 for r in rows if r["rank"] == 1)
        dnqs = sum(1 for r in rows if r["classification"] == "DNQ")
        mean_s = statistics.mean(scores)
        std_s = statistics.stdev(scores) if len(scores) > 1 else 0.0
        lines.append(
            f"{matchup:20s} {bot_label:14s} {len(rows):4d} {mean_s:10.1f} {std_s:8.1f} "
            f"{min(scores):9d} {max(scores):9d} {statistics.mean(ranks):8.2f} "
            f"{wins:3d}/{len(rows):<2d} {dnqs:4d} {statistics.mean(stores):10.2f}"
        )
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Spice Rush local tournament runner")
    p.add_argument("--server", default="http://localhost:8080", help="Game server base URL")
    p.add_argument("--admin-secret", default="changeme-local", help="Admin secret header value")
    p.add_argument(
        "--no-start-server",
        action="store_true",
        help="Do not auto-start mvn spring-boot:run if server is down",
    )
    p.add_argument("--playing-ticks", type=int, default=500, help="playingTicks per game (default: 500)")
    p.add_argument("--tick-ms", type=int, default=500, help="tickIntervalMs per game (default: 500)")
    p.add_argument(
        "--auction-round-seconds",
        type=int,
        default=2,
        help="auctionRoundDurationSeconds (default: 2)",
    )
    p.add_argument("--starting-balance", type=int, default=100000, help="Starting cash per team")
    p.add_argument(
        "--auction-strategy",
        default="SEQUENTIAL",
        choices=["SEQUENTIAL", "ZONE_PARALLEL"],
        help="Auction strategy",
    )
    p.add_argument("--map-id", type=int, default=None, help="Optional mapId (default: Default map)")
    p.add_argument("--games", type=int, default=5, help="Games to run per matchup/strategy (default: 5)")
    p.add_argument(
        "--strategies",
        default="",
        help="Comma-separated spicebot strategies to test 1-vs-7 against playbot-fixed, e.g. A,B,C",
    )
    p.add_argument(
        "--ours-count",
        type=int,
        default=1,
        help="Number of spicebot seats per game when --strategies is set (default: 1)",
    )
    p.add_argument(
        "--lineup",
        default="",
        help="Explicit 8-bot lineup rotated each game, e.g. spicebot:A,spicebot:B,playbot,...",
    )
    p.add_argument("--playbot-dir", default="playbot-fixed", help="Sparring bot dir relative to repo root")
    p.add_argument("--spicebot-dir", default="spicebot", help="Our bot dir relative to repo root")
    p.add_argument("--playbot-args", default="", help="Extra CLI flags passed to playbot-fixed")
    p.add_argument("--spicebot-args", default="", help="Extra CLI flags passed to spicebot")
    p.add_argument("--out-dir", default="tools/results", help="Base output directory for CSVs and logs")
    p.add_argument("--run-id", default="", help="Optional run identifier (default: UTC timestamp)")
    p.add_argument(
        "--skip-store-detail",
        action="store_true",
        help="Skip per-store GET /stores/{id} inventory reads each tick (faster, omits stores_ticks.csv)",
    )
    p.add_argument("--game-timeout", type=float, default=0.0, help="Per-game timeout in seconds (0 = auto)")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    repo_root = Path(__file__).resolve().parent.parent
    run_id = args.run_id or dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = (repo_root / args.out_dir / run_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    bot_logs_dir = out_dir / "bot_logs"

    if args.game_timeout <= 0:
        est_play_s = (args.playing_ticks * args.tick_ms) / 1000.0
        est_auc_s = 24 * args.auction_round_seconds
        args.game_timeout = max(120.0, est_play_s * 2.0 + est_auc_s * 2.0 + 90.0)

    matchups = build_matchups(args)
    needs_playbot = any(s.bot_type == "playbot" for _, lineup in matchups for s in lineup)
    needs_spicebot = any(s.bot_type == "spicebot" for _, lineup in matchups for s in lineup)

    bin_dir = Path("/tmp/spice-tournament-bin")
    playbot_bin = (
        build_go_bot(repo_root / args.playbot_dir, bin_dir / "playbot-fixed")
        if needs_playbot
        else None
    )
    spicebot_bin = (
        build_go_bot(repo_root / args.spicebot_dir, bin_dir / "spicebot")
        if needs_spicebot
        else None
    )

    playbot_extra = shlex.split(args.playbot_args)
    spicebot_extra = shlex.split(args.spicebot_args)

    api = ApiClient(args.server, args.admin_secret)
    server_proc: subprocess.Popen[Any] | None = None
    if not api.is_healthy():
        if args.no_start_server:
            raise RuntimeError(f"Game server at {args.server} is not healthy and --no-start-server was set")
        server_proc = start_local_server(repo_root, api, out_dir / "game-server.log")
    else:
        print(f"[server] Using running game-server at {args.server}", flush=True)

    scores_path = out_dir / "scores.csv"
    ticks_path = out_dir / "ticks.csv"
    stores_path = out_dir / "stores_ticks.csv"
    summary_path = out_dir / "summary.txt"

    all_records: list[dict[str, Any]] = []
    csv_lock = threading.Lock()

    try:
        resolved_teams = resolve_team_ids(api)
        with (
            open(scores_path, "w", newline="", encoding="utf-8") as sf,
            open(ticks_path, "w", newline="", encoding="utf-8") as tf,
        ):
            stf = (
                open(stores_path, "w", newline="", encoding="utf-8")
                if not args.skip_store_detail
                else None
            )
            try:
                scores_writer = csv.writer(sf)
                ticks_writer = csv.writer(tf)
                stores_writer = csv.writer(stf) if stf is not None else None

                scores_writer.writerow(
                    [
                        "run_id",
                        "game_index",
                        "game_id",
                        "matchup_label",
                        "seat_index",
                        "team_name",
                        "bot_type",
                        "bot_strategy",
                        "rank",
                        "score",
                        "balance",
                        "total_revenue",
                        "inventory_value",
                        "contract_refund_value",
                        "owned_stores",
                        "classification",
                        "ticks_logged",
                        "duration_s",
                    ]
                )
                ticks_writer.writerow(
                    [
                        "run_id",
                        "game_index",
                        "game_id",
                        "matchup_label",
                        "tick",
                        "phase",
                        "seat_index",
                        "team_name",
                        "bot_type",
                        "bot_strategy",
                        "score",
                        "balance",
                        "total_revenue",
                        "owned_stores",
                        "avg_rating",
                        "avg_price",
                        "total_inventory",
                        "classification",
                    ]
                )
                if stores_writer is not None:
                    stores_writer.writerow(
                        [
                            "run_id",
                            "game_index",
                            "game_id",
                            "matchup_label",
                            "tick",
                            "store_id",
                            "store_name",
                            "owner_team",
                            "bot_type",
                            "bot_strategy",
                            "rating",
                            "price",
                            "inventory",
                            "shelf_capacity",
                            "total_revenue",
                        ]
                    )

                game_counter = 0
                for matchup_label, base_lineup in matchups:
                    for g in range(args.games):
                        game_counter += 1
                        rotated = rotate_lineup(base_lineup, g)
                        assignments = [
                            SeatAssignment(
                                seat_index=i,
                                team_id=resolved_teams[i][0],
                                team_name=resolved_teams[i][1],
                                api_key=resolved_teams[i][2],
                                spec=rotated[i],
                            )
                            for i in range(8)
                        ]
                        recs = run_single_game(
                            api=api,
                            args=args,
                            run_id=run_id,
                            game_index=game_counter,
                            matchup_label=matchup_label,
                            assignments=assignments,
                            playbot_bin=playbot_bin,
                            spicebot_bin=spicebot_bin,
                            playbot_extra=playbot_extra,
                            spicebot_extra=spicebot_extra,
                            scores_writer=scores_writer,
                            ticks_writer=ticks_writer,
                            stores_writer=stores_writer,
                            csv_lock=csv_lock,
                            bot_logs_dir=bot_logs_dir,
                        )
                        all_records.extend(recs)
                        sf.flush()
                        tf.flush()
                        if stf is not None:
                            stf.flush()
            finally:
                if stf is not None:
                    stf.close()

        summary = format_summary(all_records)
        print("\n" + summary, flush=True)
        summary_path.write_text(summary + "\n", encoding="utf-8")
        print(f"\n[output] Saved results to: {out_dir}", flush=True)
        print(f"  scores:  {scores_path}")
        print(f"  ticks:   {ticks_path}")
        if not args.skip_store_detail:
            print(f"  stores:  {stores_path}")
        return 0
    finally:
        if server_proc is not None:
            print("[server] Stopping local game-server started by harness...", flush=True)
            stop_process_group(server_proc)


if __name__ == "__main__":
    sys.exit(main())
