#!/usr/bin/env python3
"""Local tournament harness for The Spice Rush.

Starts (or reuses) 1..N local game-server instances, builds Go bots
(playbot-fixed and spicebot) once into /tmp, rotates seats across N games,
spreads games across parallel servers, logs per-game scores (including persona
and params_hash) plus per-tick telemetry to CSV via Spectator SSE + REST, and
prints a summary table.

Run inside WSL (Python 3 stdlib only, zero pip dependencies):
    python3 tools/tournament.py --games 2 --playing-ticks 500 --tick-ms 500
    python3 tools/tournament.py --servers 4 --games 4 --playing-ticks 60 \
      --lineup spicebot:C,spicebot:persona=shark,spicebot:persona=sniper,spicebot:persona=hoarder,spicebot:persona=warrior,playbot,playbot,playbot
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import hashlib
import http.client
import io
import json
import math
import os
import queue
import re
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
import uuid
import zipfile
from dataclasses import dataclass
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

_PARAMS_HASH_RE = re.compile(r"msg=\"?params\"?.*\bhash=([0-9a-fA-F]{6,64})")
_LEGACY_FALLBACK_WARNED = False
_LEGACY_WARN_LOCK = threading.Lock()


@dataclass(frozen=True)
class BotSpec:
    bot_type: str  # "playbot" or "spicebot"
    strategy: str  # "" for playbot, "A"/"B"/"C" for spicebot
    label: str  # human-readable label e.g. "playbot-fixed", "spicebot:C", "spicebot:persona=shark"
    persona: str = ""  # e.g. "shark", "sniper", "hoarder", "warrior"
    params_path: str = ""  # path to Params JSON file
    candidate_id: str = ""  # optional tag used by tools/tune.py
    executable: Path | None = None  # prebuilt Spicebot from another checkout


@dataclass(frozen=True)
class SpicebotCapabilities:
    has_persona: bool = False
    has_params: bool = False
    has_memory: bool = False


@dataclass
class SeatAssignment:
    seat_index: int
    team_id: int
    team_name: str
    api_key: str
    spec: BotSpec
    memory_path: str = ""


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
        ticks_writer: csv.writer | None,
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
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"spectator-sse-{self.api.port}")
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
            if self.ticks_writer is not None:
                self._log_tick(tick, phase, leaderboard)
            self.last_logged_tick = tick
            self.ticks_logged += 1

        if phase == "FINISHED":
            self.finished_event.set()

    def _log_tick(self, tick: int, phase: str, leaderboard: list[dict[str, Any]]) -> None:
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
            avg_rating = f"{sum(s['rating'] for s in owned) / len(owned):.6f}" if owned else ""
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
            assert self.ticks_writer is not None
            self.ticks_writer.writerows(tick_rows)
            if self.stores_writer is not None and store_rows:
                self.stores_writer.writerows(store_rows)


def build_server_urls(base_url: str, count: int) -> list[str]:
    """Generate N consecutive local server URLs starting at base_url's port."""
    if count < 1:
        raise ValueError(f"--servers must be >= 1, got {count}")
    parsed = urllib.parse.urlparse(base_url.rstrip("/"))
    scheme = parsed.scheme or "http"
    host = parsed.hostname or "localhost"
    base_port = parsed.port or (443 if scheme == "https" else 8080)
    return [f"{scheme}://{host}:{base_port + i}" for i in range(count)]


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


def detect_spicebot_flags(spicebot_bin: Path | None) -> SpicebotCapabilities:
    """Inspect `spicebot -h` once to check whether --persona, --params, and --memory are supported."""
    if spicebot_bin is None or not spicebot_bin.is_file():
        return SpicebotCapabilities()
    res = subprocess.run([str(spicebot_bin), "-h"], capture_output=True, text=True)
    help_text = (res.stdout or "") + "\n" + (res.stderr or "")
    has_persona = bool(re.search(r"(^|\s)-{1,2}persona\b", help_text))
    has_params = bool(re.search(r"(^|\s)-{1,2}params\b", help_text))
    has_memory = bool(re.search(r"(^|\s)-{1,2}memory\b", help_text))
    return SpicebotCapabilities(has_persona=has_persona, has_params=has_params, has_memory=has_memory)


def start_local_server(
    repo_root: Path,
    api: ApiClient,
    log_path: Path,
    *,
    server_jar: Path | None = None,
) -> tuple[subprocess.Popen[Any], Any]:
    """Launch one local game-server on api.port without waiting for /health yet."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_file = open(log_path, "w", encoding="utf-8")
    port = api.port
    env = os.environ.copy()
    # Set BOTH server.port and management.server.port (application.yml hardcodes management.server.port: 8080)
    env["SERVER_PORT"] = str(port)
    env["MANAGEMENT_SERVER_PORT"] = str(port)

    if server_jar is not None:
        cmd = [
            "java",
            "-jar",
            str(server_jar),
            "--spring.profiles.active=local",
            f"--server.port={port}",
            f"--management.server.port={port}",
        ]
        cwd = str(repo_root)
    else:
        cmd = [
            "mvn",
            "spring-boot:run",
            "-Dspring-boot.run.profiles=local",
            f"-Dspring-boot.run.arguments=--server.port={port} --management.server.port={port}",
        ]
        cwd = str(repo_root / "game-server")

    print(f"[server:{port}] Starting local game-server ({'jar' if server_jar else 'mvn'}, logs: {log_path})...", flush=True)
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return proc, log_file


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


@dataclass
class ServerSlot:
    api: ApiClient
    resolved_teams: list[tuple[int, str, str]]
    map_id: int | None = None


def load_map_zip_bytes(path: Path) -> tuple[bytes, str]:
    """Read a map ZIP (or pack a directory of map YAMLs into a ZIP) and return (zip_bytes, map_name)."""
    required = ("map.yaml", "stores.yaml", "zones.yaml", "suppliers.yaml")
    if path.is_dir():
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for fname in required:
                f = path / fname
                if not f.is_file():
                    raise FileNotFoundError(f"Map directory {path} missing {fname}")
                zf.writestr(fname, f.read_bytes())
            for opt in ("generation.json", "outline.json", "stores-geo.json", "zones-geo.json"):
                f = path / opt
                if f.is_file():
                    zf.writestr(opt, f.read_bytes())
        raw = buf.getvalue()
    elif path.is_file():
        raw = path.read_bytes()
    else:
        raise FileNotFoundError(f"Map path not found: {path}")

    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        names = set(zf.namelist())
        missing = [r for r in required if r not in names]
        if missing:
            raise ValueError(f"Map archive {path} missing required files: {missing}")
        map_yaml = zf.read("map.yaml").decode("utf-8", errors="replace")

    map_name = ""
    for line in map_yaml.splitlines():
        m = re.match(r"^\s*name\s*:\s*(.+?)\s*$", line)
        if m:
            map_name = m.group(1).strip().strip('"').strip("'")
            break
    if not map_name:
        raise ValueError(f"Map archive {path}: map.yaml must contain a non-blank 'name'")
    return raw, map_name


def encode_multipart_file(field_name: str, filename: str, content: bytes) -> tuple[bytes, str]:
    """Encode a single file field as multipart/form-data using stdlib only."""
    boundary = f"----SpiceRushBoundary{uuid.uuid4().hex}"
    header = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
        f"Content-Type: application/zip\r\n\r\n"
    ).encode("utf-8")
    footer = f"\r\n--{boundary}--\r\n".encode("utf-8")
    return header + content + footer, f"multipart/form-data; boundary={boundary}"


def upload_map_file(api: ApiClient, map_path: Path) -> int:
    """Upload a map ZIP (or YAML dir) to POST /admin/map/upload and return its mapId.

    If a map with the same name is already uploaded on this server, reuses its mapId.
    """
    raw, map_name = load_map_zip_bytes(map_path)
    st_code, existing = api.request("GET", "/admin/maps", admin=True)
    if st_code == 200 and isinstance(existing, list):
        for m in existing:
            if m.get("name") == map_name and "id" in m:
                print(f"[map:{api.port}] Reusing existing map '{map_name}' (mapId={m['id']})", flush=True)
                return int(m["id"])

    filename = map_path.name if map_path.name.endswith(".zip") else f"{map_path.name}.zip"
    body, content_type = encode_multipart_file("file", filename, raw)
    url = f"{api.base_url}/admin/map/upload"
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "X-Admin-Secret": api.admin_secret,
            "Content-Type": content_type,
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30.0) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
            map_id = int(parsed["mapId"])
            print(f"[map:{api.port}] Uploaded '{map_name}' from {map_path.name} -> mapId={map_id}", flush=True)
            return map_id
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"POST /admin/map/upload failed on {api.base_url}: HTTP {e.code} {err_body}") from e


class ServerPool:
    """Manages 1..N independent local game-server instances on ports 8080..8080+N-1."""

    def __init__(
        self,
        repo_root: Path,
        base_url: str,
        admin_secret: str,
        count: int,
        log_dir: Path,
        *,
        auto_start: bool = True,
        server_jar: Path | None = None,
        map_file: Path | None = None,
        seats: int = 8,
    ) -> None:
        self.repo_root = repo_root
        self.urls = build_server_urls(base_url, count)
        self.admin_secret = admin_secret
        self.log_dir = log_dir
        self.auto_start = auto_start
        self.server_jar = server_jar
        self.map_file = map_file
        self.seats = seats
        self._procs: list[tuple[subprocess.Popen[Any], Any, Path, ApiClient]] = []
        self._queue: queue.Queue[ServerSlot] = queue.Queue()

    def start(self) -> None:
        apis = [ApiClient(u, self.admin_secret) for u in self.urls]
        to_wait: list[tuple[subprocess.Popen[Any], Any, Path, ApiClient]] = []

        for api in apis:
            if api.is_healthy():
                print(f"[server:{api.port}] Using already-running game-server at {api.base_url}", flush=True)
                continue
            if not self.auto_start:
                raise RuntimeError(
                    f"Game server at {api.base_url} is not healthy and --no-start-server was set"
                )
            log_path = self.log_dir / f"game-server-{api.port}.log"
            proc, fh = start_local_server(self.repo_root, api, log_path, server_jar=self.server_jar)
            entry = (proc, fh, log_path, api)
            self._procs.append(entry)
            to_wait.append(entry)

        if to_wait:
            deadline = time.time() + 180.0
            pending = list(to_wait)
            while pending and time.time() < deadline:
                still_pending = []
                for proc, fh, log_path, api in pending:
                    if proc.poll() is not None:
                        tail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
                        self.stop()
                        raise RuntimeError(
                            f"game-server on port {api.port} exited early (code {proc.returncode}):\n{tail}"
                        )
                    if api.is_healthy():
                        print(f"[server:{api.port}] Healthy.", flush=True)
                    else:
                        still_pending.append((proc, fh, log_path, api))
                pending = still_pending
                if pending:
                    time.sleep(1.0)
            if pending:
                ports = [p[3].port for p in pending]
                self.stop()
                raise TimeoutError(f"Timed out waiting for local game-servers on ports {ports}")

        for api in apis:
            resolved = ensure_teams(api, self.seats)
            uploaded_map_id = upload_map_file(api, self.map_file) if self.map_file is not None else None
            self._queue.put(ServerSlot(api=api, resolved_teams=resolved, map_id=uploaded_map_id))

    def acquire(self) -> ServerSlot:
        return self._queue.get()

    def release(self, slot: ServerSlot) -> None:
        self._queue.put(slot)

    def stop(self) -> None:
        if not self._procs:
            return
        print(f"[server] Stopping {len(self._procs)} local game-server(s)...", flush=True)
        for proc, fh, _, _ in self._procs:
            stop_process_group(proc)
            try:
                fh.close()
            except Exception:
                pass
        self._procs.clear()


def ensure_teams(
    api: ApiClient,
    count: int = 8,
    *,
    key_cache_path: Path | None = None,
) -> list[tuple[int, str, str]]:
    """Ensure `count` player teams exist on the local server and return [(id, name, api_key), ...].

    Uses the 8 seeded README teams for seats 0..7 and creates extra `House 09..House N` teams
    via POST /admin/teams/named-bulk when count > 8. Keys for dynamically created houses are
    cached only in /tmp (never inside the git repo) and reset via admin API if stale.
    """
    if count < 1:
        raise ValueError(f"count must be >= 1, got {count}")
    status, teams = api.request("GET", "/admin/teams", admin=True)
    if status != 200 or not isinstance(teams, list):
        raise RuntimeError(f"GET /admin/teams failed on {api.base_url}: HTTP {status} {teams}")
    by_name = {t["name"]: int(t["id"]) for t in teams}

    resolved: list[tuple[int, str, str]] = []
    for name, key in README_TEAMS[: min(count, len(README_TEAMS))]:
        if name not in by_name:
            raise RuntimeError(f"Expected seeded team '{name}' not found in /admin/teams: {list(by_name)}")
        resolved.append((by_name[name], name, key))

    if count <= len(README_TEAMS):
        return resolved

    cache_file = key_cache_path or Path(f"/tmp/spice-local-keys-{api.port}.json")
    cached_keys: dict[str, str] = {}
    if cache_file.is_file():
        try:
            raw_cache = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(raw_cache, dict):
                cached_keys = {str(k): str(v) for k, v in raw_cache.items()}
        except (OSError, json.JSONDecodeError):
            cached_keys = {}

    extra_names = [f"House {i:02d}" for i in range(len(README_TEAMS) + 1, count + 1)]
    missing_names = [nm for nm in extra_names if nm not in by_name]
    created_by_name: dict[str, tuple[int, str]] = {}

    if missing_names:
        # Admin named-bulk supports up to 30 names per batch
        for start in range(0, len(missing_names), 30):
            batch = missing_names[start : start + 30]
            st_b, resp_b = api.request("POST", "/admin/teams/named-bulk", body={"names": batch}, admin=True)
            if st_b not in (200, 201) or not isinstance(resp_b, list):
                raise RuntimeError(
                    f"POST /admin/teams/named-bulk failed on {api.base_url}: HTTP {st_b} {resp_b}"
                )
            for item in resp_b:
                nm = str(item["name"])
                tid = int(item["id"])
                key = str(item["apiKey"])
                by_name[nm] = tid
                created_by_name[nm] = (tid, key)
                cached_keys[nm] = key

    cache_dirty = bool(created_by_name)
    for nm in extra_names:
        if nm in created_by_name:
            tid, key = created_by_name[nm]
            resolved.append((tid, nm, key))
            continue
        tid = by_name[nm]
        key = cached_keys.get(nm, "")
        valid = False
        if key:
            st_me, _ = api.request("GET", "/teams/me", api_key=key)
            valid = st_me == 200
        if not valid:
            st_r, resp_r = api.request("POST", f"/admin/teams/{tid}/reset-key", admin=True)
            if st_r != 200 or not isinstance(resp_r, dict) or "apiKey" not in resp_r:
                raise RuntimeError(
                    f"POST /admin/teams/{tid}/reset-key failed on {api.base_url}: HTTP {st_r} {resp_r}"
                )
            key = str(resp_r["apiKey"])
            cached_keys[nm] = key
            cache_dirty = True
        resolved.append((tid, nm, key))

    if cache_dirty:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(cached_keys, indent=2) + "\n", encoding="utf-8")
            os.chmod(cache_file, 0o600)
        except OSError:
            pass

    return resolved


def resolve_team_ids(api: ApiClient) -> list[tuple[int, str, str]]:
    """Map README team names + keys to live DB team IDs from GET /admin/teams."""
    return ensure_teams(api, len(README_TEAMS))


def cancel_active_games(api: ApiClient) -> None:
    """Ensure no CREATED/AUCTION/PLAYING game blocks initGame."""
    status, games = api.request("GET", "/admin/games", admin=True)
    if status == 200 and isinstance(games, list):
        for g in games:
            if g.get("status") in ("CREATED", "AUCTION", "PLAYING"):
                gid = g["id"]
                api.request("POST", f"/admin/game/{gid}/cancel", admin=True)
    st_code, st_body = api.request("GET", "/admin/status", admin=True)
    if st_code == 200 and isinstance(st_body, dict) and st_body.get("phase") != "LOBBY":
        api.request("POST", "/admin/reset", admin=True)


def parse_bot_token(token: str) -> BotSpec:
    """Parse one seat token.

    Supported forms:
      - playbot | playbot-fixed
      - spicebot | spicebot:A | spicebot:B | spicebot:C
      - spicebot:persona=shark|sniper|hoarder|warrior|...
      - spicebot:params=/path/to/params.json
      - spicebot:C:persona=shark | spicebot:C:params=path.json
    """
    raw = token.strip()
    low = raw.lower()
    if low in ("playbot", "playbot-fixed"):
        return BotSpec(bot_type="playbot", strategy="", label="playbot-fixed")
    if low == "naive":
        return BotSpec(bot_type="spicebot", strategy="naive", label="spicebot:naive")
    if low == "spicebot":
        return BotSpec(bot_type="spicebot", strategy="C", label="spicebot:C")
    if not low.startswith("spicebot:"):
        raise ValueError(
            f"Unknown bot token '{raw}' (use playbot, spicebot:C, spicebot:persona=<name>, or spicebot:params=<path>)"
        )

    rest = raw[len("spicebot:") :]
    # Split parts while preserving Windows/URL colons inside params=... if any
    strategy = "C"
    persona = ""
    params_path = ""

    # Tokenize key=val or bare strategy (A/B/C/naive)
    if rest.startswith("params=") and ":persona=" not in rest and ":strategy=" not in rest:
        params_path = rest[len("params=") :].strip()
    else:
        parts = rest.split(":")
        i = 0
        while i < len(parts):
            part = parts[i].strip()
            if part.startswith("persona="):
                persona = part[len("persona=") :].strip()
            elif part.startswith("strategy="):
                strategy = part[len("strategy=") :].strip()
            elif part.startswith("params="):
                # Re-join remainder if Windows drive letter had a colon like C:\...
                val = part[len("params=") :]
                if len(val) == 1 and val.isalpha() and i + 1 < len(parts):
                    val = val + ":" + parts[i + 1]
                    i += 1
                params_path = val.strip()
            elif part in ("A", "B", "C", "naive"):
                strategy = part
            elif part:
                raise ValueError(f"Unrecognized spicebot qualifier '{part}' in '{raw}'")
            i += 1

    label_parts = []
    if persona:
        label_parts.append(f"persona={persona}")
    if params_path:
        label_parts.append(f"params={Path(params_path).name}")
    if not label_parts:
        label_parts.append(strategy)
    label = "spicebot:" + ":".join(label_parts)
    return BotSpec(
        bot_type="spicebot",
        strategy=strategy,
        label=label,
        persona=persona,
        params_path=params_path,
    )


def parse_lineup(
    lineup_str: str, expected_seats: int | None = None,
    external: dict[str, BotSpec] | None = None,
) -> list[BotSpec]:
    """Parse a comma-separated bot lineup (supports optional `*N` repeat suffix, e.g. `playbot*3`)."""
    raw_items = [s.strip() for s in lineup_str.split(",") if s.strip()]
    specs: list[BotSpec] = []
    for item in raw_items:
        m = re.match(r"^(.+?)\*(\d+)$", item)
        if m:
            tok, rep = m.group(1).strip(), int(m.group(2))
            if rep < 1:
                raise ValueError(f"Repeat count must be >= 1 in '{item}'")
        else:
            tok, rep = item, 1
        spec = (external or {}).get(tok)
        specs.extend([spec if spec is not None else parse_bot_token(tok)] * rep)
    if expected_seats is not None:
        if len(specs) != expected_seats:
            raise ValueError(f"--lineup must specify exactly {expected_seats} bots, got {len(specs)}: {raw_items}")
    elif len(specs) < 2:
        raise ValueError(f"--lineup must specify at least 2 bots, got {len(specs)}: {raw_items}")
    return specs


def preset_sparring20(focus_bot: str = "spicebot:C") -> list[BotSpec]:
    """Balanced 20-seat sparring lineup: focus + playbot-fixed + personas + naive + spicebot copies."""
    lineup = (
        f"{focus_bot},"
        "spicebot:C*4,"
        "spicebot:persona=shark*3,"
        "spicebot:persona=sniper*3,"
        "spicebot:persona=hoarder*2,"
        "spicebot:persona=warrior*2,"
        "naive*2,"
        "playbot*3"
    )
    return parse_lineup(lineup, expected_seats=20)


def preset_league2(repo_root: Path | None = None) -> list[BotSpec]:
    """20-seat League Run 2 comparison lineup (all 5 params contenders x2 + 10 sparring bots)."""
    params_dir = (repo_root / "spicebot" / "params") if repo_root is not None else Path("spicebot/params")
    contenders = ["best.json", "auction-v2.json", "combo.json", "two-phase.json", "clod-supply.json"]
    parts = [f"spicebot:params={params_dir / name}*2" for name in contenders]
    parts += [
        "spicebot:persona=shark*2",
        "spicebot:persona=sniper*2",
        "spicebot:persona=hoarder",
        "spicebot:persona=warrior",
        "naive*2",
        "playbot*2",
    ]
    return parse_lineup(",".join(parts), expected_seats=20)


def build_matchups(args: argparse.Namespace, repo_root: Path | None = None) -> list[tuple[str, list[BotSpec]]]:
    """Return list of (matchup_label, base_N_bot_lineup) to run for args.games each."""
    seats = getattr(args, "seats", 8)
    preset = getattr(args, "preset", "")
    if args.lineup:
        external = {}
        for label, executable, preset_path in getattr(args, "external_spicebot", []):
            binary = Path(executable).resolve()
            preset_file = Path(preset_path).resolve()
            if not label.isidentifier() or f"@{label}" in external:
                raise ValueError(f"Invalid or duplicate external bot label: {label}")
            if not binary.is_file() or not preset_file.is_file():
                raise ValueError(f"Missing executable or preset for {label}")
            if not detect_spicebot_flags(binary).has_params:
                raise ValueError(f"{label} must support --params")
            external[f"@{label}"] = BotSpec(
                "spicebot", "C", label, params_path=str(preset_file),
                candidate_id=label, executable=binary,
            )
        specs = parse_lineup(args.lineup, external=external)
        return [("lineup", specs)]
    if preset == "sparring20":
        return [("sparring20", preset_sparring20())]
    if preset == "league2":
        return [("league2", preset_league2(repo_root))]
    if args.strategies:
        strategies = [s.strip() for s in args.strategies.split(",") if s.strip()]
        ours_count = args.ours_count
        if not (1 <= ours_count <= seats):
            raise ValueError(f"--ours-count must be between 1 and {seats}")
        matchups: list[tuple[str, list[BotSpec]]] = []
        for strat in strategies:
            lineup = [BotSpec("spicebot", strat, f"spicebot:{strat}") for _ in range(ours_count)]
            lineup += [BotSpec("playbot", "", "playbot-fixed") for _ in range(seats - ours_count)]
            matchups.append((f"strategy_{strat}", lineup))
        return matchups
    return [(f"sparring_{seats}x_playbot", [BotSpec("playbot", "", "playbot-fixed") for _ in range(seats)])]


def rotate_lineup(base_lineup: list[BotSpec], shift: int) -> list[BotSpec]:
    """Rotate seat assignments so seat i moves to (i + shift) % N."""
    n = len(base_lineup)
    shift = shift % n
    if shift == 0:
        return list(base_lineup)
    return base_lineup[-shift:] + base_lineup[:-shift]


def build_game_schedule(
    matchups: list[tuple[str, list[BotSpec]]],
    games: int,
    *,
    rotate: bool = True,
) -> list[tuple[int, str, list[BotSpec]]]:
    """Build the ordered (game_index, matchup_label, seat_specs) schedule."""
    tasks: list[tuple[int, str, list[BotSpec]]] = []
    game_counter = 0
    for matchup_label, base_lineup in matchups:
        for g in range(games):
            game_counter += 1
            lineup = rotate_lineup(base_lineup, g) if rotate else list(base_lineup)
            tasks.append((game_counter, matchup_label, lineup))
    return tasks


def seat_memory_path(memory_dir: Path | None, seat_index: int, spec: BotSpec) -> str:
    """Return a unique per-seat --memory file path for non-naive spicebot seats."""
    if memory_dir is None or spec.bot_type != "spicebot" or spec.strategy == "naive":
        return ""
    return str(memory_dir / f"seat_{seat_index:02d}.json")


def _warn_legacy_once(reason: str) -> None:
    global _LEGACY_FALLBACK_WARNED
    with _LEGACY_WARN_LOCK:
        if not _LEGACY_FALLBACK_WARNED:
            print(f"[WARN] {reason}", flush=True)
            _LEGACY_FALLBACK_WARNED = True


def _legacy_flags_from_params(params_path: str) -> list[str]:
    """Translate overlapping Params fields to pre-Task-1 spicebot CLI flags when --params is absent."""
    try:
        data = json.loads(Path(params_path).read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    mapping = {
        "Undercut": "--undercut",
        "CashForStock": "--cash-for-stock",
        "SnipeMs": "--snipe-ms",
        "EndgameTicks": "--endgame-ticks",
        "InitDuration": "--init-duration",
    }
    flags: list[str] = []
    for k, flag in mapping.items():
        if k in data and data[k] is not None:
            flags += [flag, str(data[k])]
    return flags


def build_bot_command(
    *,
    seat: SeatAssignment,
    server_url: str,
    playbot_bin: Path | None,
    spicebot_bin: Path | None,
    playbot_extra: list[str],
    spicebot_extra: list[str],
    default_playbot_dur: int,
    spicebot_caps: SpicebotCapabilities | None = None,
) -> list[str]:
    if seat.spec.bot_type == "playbot":
        assert playbot_bin is not None
        cmd = [str(playbot_bin), "--server", server_url, "--api-key", seat.api_key]
        if "--contract-dur" not in playbot_extra and not any(
            a.startswith("--contract-dur=") for a in playbot_extra
        ):
            cmd += ["--contract-dur", str(default_playbot_dur)]
        cmd += playbot_extra
        return cmd

    if seat.spec.bot_type == "spicebot":
        if seat.spec.executable is not None:
            spicebot_bin = seat.spec.executable
            spicebot_caps = SpicebotCapabilities(has_params=True)
        assert spicebot_bin is not None
        caps = spicebot_caps or SpicebotCapabilities(has_persona=True, has_params=True, has_memory=True)
        cmd = [
            str(spicebot_bin),
            "--server",
            server_url,
            "--api-key",
            seat.api_key,
            f"--strategy={seat.spec.strategy or 'C'}",
        ]
        if seat.spec.strategy == "naive" and "--contract-dur" not in spicebot_extra and not any(
            a.startswith("--contract-dur=") for a in spicebot_extra
        ):
            cmd += ["--contract-dur", str(default_playbot_dur)]
        if seat.spec.persona:
            if caps.has_persona:
                cmd += ["--persona", seat.spec.persona]
            else:
                _warn_legacy_once(
                    "spicebot binary does not expose --persona yet; running default strategy C until Claude merges Task 3"
                )
        if seat.spec.params_path:
            if caps.has_params:
                cmd += ["--params", seat.spec.params_path]
            else:
                _warn_legacy_once(
                    "spicebot binary does not expose --params yet; mapping overlapping fields to legacy CLI flags until Claude merges Task 1"
                )
                cmd += _legacy_flags_from_params(seat.spec.params_path)
        if (
            seat.memory_path
            and seat.spec.strategy != "naive"
            and caps.has_memory
            and "--memory" not in spicebot_extra
            and not any(a.startswith("--memory=") for a in spicebot_extra)
        ):
            cmd += ["--memory", seat.memory_path]
        cmd += spicebot_extra
        return cmd

    raise ValueError(f"Unsupported bot_type: {seat.spec.bot_type}")


def extract_params_hash(log_path: Path, params_path: str = "") -> str:
    """Extract `hash=<8 hex>` from spicebot's startup `msg=params` log line."""
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
        m = _PARAMS_HASH_RE.search(text)
        if m:
            return m.group(1)
    except Exception:
        pass
    # Fallback when running against pre-Task-1 binary that doesn't log msg=params yet
    if params_path:
        try:
            raw = json.loads(Path(params_path).read_text(encoding="utf-8"))
            canon = json.dumps(raw, sort_keys=True, separators=(",", ":")).encode("utf-8")
            return hashlib.sha256(canon).hexdigest()[:8]
        except Exception:
            pass
    return ""


def launch_bot(
    *,
    seat: SeatAssignment,
    server_url: str,
    playbot_bin: Path | None,
    spicebot_bin: Path | None,
    playbot_extra: list[str],
    spicebot_extra: list[str],
    default_playbot_dur: int,
    log_path: Path,
    spicebot_caps: SpicebotCapabilities,
) -> tuple[subprocess.Popen[Any], Any]:
    cmd = build_bot_command(
        seat=seat,
        server_url=server_url,
        playbot_bin=playbot_bin,
        spicebot_bin=spicebot_bin,
        playbot_extra=playbot_extra,
        spicebot_extra=spicebot_extra,
        default_playbot_dur=default_playbot_dur,
        spicebot_caps=spicebot_caps,
    )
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
        for seat, proc, log_path in bot_procs:
            if proc.poll() is not None:
                tail = log_path.read_text(encoding="utf-8", errors="replace")[-1500:]
                raise RuntimeError(
                    f"Bot {seat.spec.label} ({seat.team_name}) exited early (code {proc.returncode}) "
                    f"during LOBBY on {api.base_url}:\n{tail}"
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
    raise TimeoutError(
        f"Timed out waiting for all {len(assignments)} bots to connect in LOBBY on {api.base_url}. Last /admin/lobby: {body}"
    )


SCORES_HEADER = [
    "run_id",
    "game_index",
    "game_id",
    "matchup_label",
    "seat_index",
    "team_name",
    "bot_type",
    "bot_strategy",
    "persona",
    "params_hash",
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
    "bot_label",
    "candidate_id",
]

TICKS_HEADER = [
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

STORES_HEADER = [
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


def run_single_game(
    *,
    api: ApiClient,
    playing_ticks: int,
    tick_ms: int,
    auction_round_seconds: int,
    starting_balance: int,
    auction_strategy: str,
    map_id: int | None,
    game_timeout: float,
    run_id: str,
    game_index: int,
    matchup_label: str,
    assignments: list[SeatAssignment],
    playbot_bin: Path | None,
    spicebot_bin: Path | None,
    spicebot_caps: SpicebotCapabilities,
    playbot_extra: list[str],
    spicebot_extra: list[str],
    scores_writer: csv.writer | None,
    ticks_writer: csv.writer | None,
    stores_writer: csv.writer | None,
    csv_lock: threading.Lock,
    bot_logs_dir: Path,
    collect_store_detail: bool = True,
    verbose: bool = True,
) -> list[dict[str, Any]]:
    cancel_active_games(api)

    init_body: dict[str, Any] = {
        "name": f"tournament-{run_id}-{matchup_label}-g{game_index}",
        "tickIntervalMs": tick_ms,
        "playingTicks": playing_ticks,
        "auctionRoundDurationSeconds": auction_round_seconds,
        "startingBalance": starting_balance,
        "participatingTeamIds": [a.team_id for a in assignments],
        "mapId": map_id,
        "auctionStrategy": auction_strategy,
    }
    status, init_resp = api.request("POST", "/admin/game/init", body=init_body, admin=True)
    if status not in (200, 201) or not isinstance(init_resp, dict) or "gameId" not in init_resp:
        raise RuntimeError(f"POST /admin/game/init failed on {api.base_url}: HTTP {status} {init_resp}")
    game_id = int(init_resp["gameId"])

    status, pub_resp = api.request("POST", f"/admin/game/{game_id}/publish", admin=True)
    if status != 200:
        raise RuntimeError(f"POST /admin/game/{game_id}/publish failed on {api.base_url}: HTTP {status} {pub_resp}")

    default_playbot_dur = min(20, max(2, math.floor(playing_ticks * 0.1)))
    assignments_by_name = {a.team_name: a for a in assignments}

    ours_seats = [f"{a.team_name}({a.spec.label})" for a in assignments if a.spec.bot_type == "spicebot"]
    if len(ours_seats) > 8:
        seat_summary = f"{len(ours_seats)} spicebots + {len(assignments) - len(ours_seats)} playbots ({len(assignments)} seats)"
    else:
        seat_summary = ", ".join(ours_seats) if ours_seats else f"{len(assignments)}x playbot-fixed"
    if verbose:
        print(
            f"[game {game_index} @:{api.port}] id={game_id} matchup={matchup_label} "
            f"ticks={playing_ticks}x{tick_ms}ms auction={auction_round_seconds}s "
            f"seats=[{seat_summary}]",
            flush=True,
        )

    bot_procs: list[tuple[SeatAssignment, subprocess.Popen[Any], Path]] = []
    bot_files: list[Any] = []
    log_by_team: dict[str, Path] = {}
    spectator: SpectatorTickLogger | None = None
    t0 = time.time()
    try:
        for seat in assignments:
            safe_team = seat.team_name.replace(" ", "_")
            log_path = bot_logs_dir / f"g{game_index:03d}_p{api.port}_id{game_id}_{safe_team}_{seat.spec.bot_type}.log"
            log_by_team[seat.team_name] = log_path
            proc, fh = launch_bot(
                seat=seat,
                server_url=api.base_url,
                playbot_bin=playbot_bin,
                spicebot_bin=spicebot_bin,
                playbot_extra=playbot_extra,
                spicebot_extra=spicebot_extra,
                default_playbot_dur=default_playbot_dur,
                log_path=log_path,
                spicebot_caps=spicebot_caps,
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
            collect_store_detail=collect_store_detail,
        )
        spectator.start()

        status, auc_resp = api.request("POST", f"/admin/game/{game_id}/start-auction", admin=True)
        if status != 200:
            raise RuntimeError(
                f"POST /admin/game/{game_id}/start-auction failed on {api.base_url}: HTTP {status} {auc_resp}"
            )

        deadline = time.time() + game_timeout
        last_progress = time.time()
        while time.time() < deadline:
            if spectator.finished_event.wait(timeout=2.0):
                break
            st_code, gstatus = api.request("GET", f"/admin/game/{game_id}/status", admin=True)
            if st_code == 200 and isinstance(gstatus, dict):
                gst = gstatus.get("status")
                if gst in ("FINISHED", "CANCELLED"):
                    spectator.finished_event.wait(timeout=2.0)
                    break
                if verbose and time.time() - last_progress >= 25.0:
                    print(
                        f"  ... game {game_index} (@:{api.port} id={game_id}) status={gst} "
                        f"tick={spectator.last_logged_tick}/{playing_ticks}",
                        flush=True,
                    )
                    last_progress = time.time()
        else:
            api.request("POST", f"/admin/game/{game_id}/cancel", admin=True)
            raise TimeoutError(f"Game {game_id} on {api.base_url} timed out after {game_timeout}s")

        elapsed = time.time() - t0
        end_wait = time.time() + 5.0
        for _, proc, _ in bot_procs:
            rem = max(0.0, end_wait - time.time())
            try:
                proc.wait(timeout=rem)
            except subprocess.TimeoutExpired:
                pass
        # Flush bot log handles before parsing params_hash
        for fh in bot_files:
            try:
                fh.flush()
            except Exception:
                pass

        res_code, res_body = api.request("GET", f"/admin/game/{game_id}/results", admin=True)
        if res_code != 200 or not isinstance(res_body, dict) or not res_body.get("resultsAvailable"):
            raise RuntimeError(f"GET /admin/game/{game_id}/results failed on {api.base_url}: HTTP {res_code} {res_body}")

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
            params_hash = (
                extract_params_hash(log_by_team[tname], seat.spec.params_path)
                if seat.spec.bot_type == "spicebot"
                else ""
            )
            rec = {
                "run_id": run_id,
                "game_index": game_index,
                "game_id": game_id,
                "server_port": api.port,
                "matchup_label": matchup_label,
                "seat_index": seat.seat_index,
                "team_name": tname,
                "bot_type": seat.spec.bot_type,
                "bot_strategy": seat.spec.strategy,
                "persona": seat.spec.persona,
                "params_hash": params_hash,
                "bot_label": seat.spec.label,
                "candidate_id": seat.spec.candidate_id,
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
                    rec["persona"],
                    rec["params_hash"],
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
                    rec["bot_label"],
                    rec["candidate_id"],
                ]
            )

        if scores_writer is not None:
            with csv_lock:
                scores_writer.writerows(score_rows)

        if verbose:
            print(
                f"  [done] game {game_index} (@:{api.port} id={game_id}) in {elapsed:.1f}s "
                f"(ticks_logged={spectator.ticks_logged}/{playing_ticks})",
                flush=True,
            )
            for r in game_records:
                cls_tag = f" [{r['classification']}]" if r["classification"] else ""
                ph_tag = f" hash={r['params_hash']}" if r["params_hash"] else ""
                print(
                    f"    #{r['rank']} {r['team_name']:12s} ({r['bot_label']:24s}) "
                    f"score={r['score']:8d} bal={r['balance']:8d} rev={r['total_revenue']:8d} "
                    f"inv={r['inventory_value']:6d} ref={r['contract_refund_value']:6d} "
                    f"stores={r['owned_stores']}{ph_tag}{cls_tag}",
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
        f"{'Matchup':20s} {'Bot':24s} {'N':>4s} {'MeanScore':>10s} {'Std':>8s} "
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
            f"{matchup:20s} {bot_label:24s} {len(rows):4d} {mean_s:10.1f} {std_s:8.1f} "
            f"{min(scores):9d} {max(scores):9d} {statistics.mean(ranks):8.2f} "
            f"{wins:3d}/{len(rows):<2d} {dnqs:4d} {statistics.mean(stores):10.2f}"
        )
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Spice Rush local tournament runner")
    p.add_argument("--server", default="http://localhost:8080", help="Base game server URL")
    p.add_argument("--servers", type=int, default=1, help="Number of parallel local servers on ports 8080..8080+N-1")
    p.add_argument("--server-jar", default="", help="Path to prebuilt game-server JAR (used instead of mvn)")
    p.add_argument("--admin-secret", default="changeme-local", help="Admin secret header value")
    p.add_argument(
        "--no-start-server",
        action="store_true",
        help="Do not auto-start game-server instances if ports are down",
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
    p.add_argument(
        "--map-file",
        default="",
        help="Optional path to a map ZIP (or YAML folder) to upload via POST /admin/map/upload",
    )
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
    p.add_argument("--seats", type=int, default=8, help="Number of player seats per game (default: 8; supports up to 30, e.g. 20)")
    p.add_argument(
        "--preset",
        default="",
        choices=["", "sparring20", "league2"],
        help="Optional built-in lineup preset (sparring20 or league2 for 20-seat strategy comparison)",
    )
    p.add_argument(
        "--lineup",
        default="",
        help="Explicit bot lineup rotated each game (supports *N repeats, e.g. spicebot:C*5,spicebot:persona=shark*3,playbot*3,...)",
    )
    p.add_argument(
        "--memory-dir",
        default="",
        help="Optional directory giving each non-naive spicebot seat its OWN --memory <dir>/seat_XX.json file (pair with --no-rotate --servers 1 for 3-game memory tests)",
    )
    p.add_argument(
        "--no-rotate",
        action="store_true",
        help="Keep seat-to-team assignments fixed across games (needed for consecutive multi-game --memory tests)",
    )
    p.add_argument("--playbot-dir", default="playbot-fixed", help="Sparring bot dir relative to repo root")
    p.add_argument("--spicebot-dir", default="spicebot", help="Our bot dir relative to repo root")
    p.add_argument(
        "--external-spicebot", nargs=3, action="append", default=[],
        metavar=("LABEL", "BINARY", "PRESET"),
        help="Register a prebuilt Spicebot for @LABEL seats in --lineup",
    )
    p.add_argument("--playbot-args", default="", help="Extra CLI flags passed to playbot-fixed")
    p.add_argument("--spicebot-args", default="", help="Extra CLI flags passed to spicebot")
    p.add_argument("--out-dir", default="tools/results", help="Base output directory for CSVs and logs")
    p.add_argument("--run-id", default="", help="Optional run identifier (default: timestamp)")
    p.add_argument("--game-numbers", type=int, nargs="+", help="Run selected game numbers for one lineup")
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

    matchups = build_matchups(args, repo_root=repo_root)
    memory_dir: Path | None = None
    if args.memory_dir:
        mp = Path(args.memory_dir)
        memory_dir = mp.resolve() if mp.is_absolute() else (repo_root / mp).resolve()
        memory_dir.mkdir(parents=True, exist_ok=True)
        if args.servers > 1:
            print(
                "[WARN] --memory-dir with --servers > 1 may race on per-seat memory files; "
                "use --servers 1 --no-rotate for consecutive multi-game memory tests.",
                flush=True,
            )
    max_seats = max(len(lineup) for _, lineup in matchups)
    if args.game_timeout <= 0:
        est_play_s = (args.playing_ticks * args.tick_ms) / 1000.0
        est_stores = max(24, max_seats * 2)
        est_auc_s = est_stores * args.auction_round_seconds
        args.game_timeout = max(120.0, est_play_s * 2.0 + est_auc_s * 2.0 + 90.0)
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
    spicebot_caps = detect_spicebot_flags(spicebot_bin) if needs_spicebot else SpicebotCapabilities()

    playbot_extra = shlex.split(args.playbot_args)
    spicebot_extra = shlex.split(args.spicebot_args)
    server_jar = Path(args.server_jar).resolve() if args.server_jar else None
    map_file = (
        (repo_root / args.map_file).resolve()
        if args.map_file and not Path(args.map_file).is_absolute()
        else (Path(args.map_file).resolve() if args.map_file else None)
    )

    pool = ServerPool(
        repo_root=repo_root,
        base_url=args.server,
        admin_secret=args.admin_secret,
        count=args.servers,
        log_dir=out_dir,
        auto_start=not args.no_start_server,
        server_jar=server_jar,
        map_file=map_file,
        seats=max_seats,
    )
    pool.start()

    scores_path = out_dir / "scores.csv"
    ticks_path = out_dir / "ticks.csv"
    stores_path = out_dir / "stores_ticks.csv"
    summary_path = out_dir / "summary.txt"

    all_records: list[dict[str, Any]] = []
    csv_lock = threading.Lock()
    t_wall_start = time.time()

    try:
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

                scores_writer.writerow(SCORES_HEADER)
                ticks_writer.writerow(TICKS_HEADER)
                if stores_writer is not None:
                    stores_writer.writerow(STORES_HEADER)

                tasks = build_game_schedule(matchups, args.games, rotate=not args.no_rotate)
                if args.game_numbers:
                    if len(matchups) != 1 or not set(args.game_numbers) <= set(range(1, args.games + 1)):
                        raise ValueError("--game-numbers requires one lineup and numbers within --games")
                    tasks = [task for task in tasks if task[0] in args.game_numbers]

                def _worker(task: tuple[int, str, list[BotSpec]]) -> list[dict[str, Any]]:
                    g_idx, m_label, rotated = task
                    slot = pool.acquire()
                    try:
                        assignments = [
                            SeatAssignment(
                                seat_index=i,
                                team_id=slot.resolved_teams[i][0],
                                team_name=slot.resolved_teams[i][1],
                                api_key=slot.resolved_teams[i][2],
                                spec=rotated[i],
                                memory_path=seat_memory_path(memory_dir, i, rotated[i]),
                            )
                            for i in range(len(rotated))
                        ]
                        recs = run_single_game(
                            api=slot.api,
                            playing_ticks=args.playing_ticks,
                            tick_ms=args.tick_ms,
                            auction_round_seconds=args.auction_round_seconds,
                            starting_balance=args.starting_balance,
                            auction_strategy=args.auction_strategy,
                            map_id=slot.map_id if slot.map_id is not None else args.map_id,
                            game_timeout=args.game_timeout,
                            run_id=run_id,
                            game_index=g_idx,
                            matchup_label=m_label,
                            assignments=assignments,
                            playbot_bin=playbot_bin,
                            spicebot_bin=spicebot_bin,
                            spicebot_caps=spicebot_caps,
                            playbot_extra=playbot_extra,
                            spicebot_extra=spicebot_extra,
                            scores_writer=scores_writer,
                            ticks_writer=ticks_writer,
                            stores_writer=stores_writer,
                            csv_lock=csv_lock,
                            bot_logs_dir=bot_logs_dir,
                            collect_store_detail=not args.skip_store_detail,
                        )
                        with csv_lock:
                            sf.flush()
                            tf.flush()
                            if stf is not None:
                                stf.flush()
                        return recs
                    finally:
                        pool.release(slot)

                if args.servers == 1:
                    for task in tasks:
                        all_records.extend(_worker(task))
                else:
                    with concurrent.futures.ThreadPoolExecutor(max_workers=args.servers) as ex:
                        futs = [ex.submit(_worker, task) for task in tasks]
                        for fut in concurrent.futures.as_completed(futs):
                            all_records.extend(fut.result())
            finally:
                if stf is not None:
                    stf.close()

        wall_s = time.time() - t_wall_start
        games_per_hr = (len(tasks) / wall_s) * 3600.0 if wall_s > 0 else 0.0
        summary = format_summary(all_records)
        summary += f"\n\nWall time: {wall_s:.1f}s across {len(tasks)} games on {args.servers} server(s) ({games_per_hr:.1f} games/hr)"
        print("\n" + summary, flush=True)
        summary_path.write_text(summary + "\n", encoding="utf-8")
        print(f"\n[output] Saved results to: {out_dir}", flush=True)
        print(f"  scores:  {scores_path}")
        print(f"  ticks:   {ticks_path}")
        if not args.skip_store_detail:
            print(f"  stores:  {stores_path}")
        return 0
    finally:
        pool.stop()


if __name__ == "__main__":
    sys.exit(main())
