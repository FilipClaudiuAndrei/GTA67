#!/usr/bin/env python3
"""Overnight resumable parameter tuner & league runner for spicebot.

Phase 1 (until --league-at or --phase1-games):
  Random search over tools/space.json. Each candidate plays 1 rotated seat in
  each of 4 opponent mixes:
    (a) 7 naive playbot-fixed
    (b) shark, shark, sniper, sniper, hoarder, warrior, default spicebot
    (c) 7 default spicebot
    (d) 2 sharks, 1 hoarder, 2 warriors, 2 default spicebot

Phase 2 (League, until --until or --budget-games):
  Top 3 candidates from Phase 1 seed the league. Challengers (4/5 mutated from
  a random champion on 1..3 fields by ±10..20% of range; 1/5 fully random) play
  head-to-head games containing 4 league/challenger bots + 3 sparring bots + 1
  default spicebot. A challenger that beats the worst current league member
  replaces it.

Final validation:
  Top 3 league champions play 3 more games each at --final-ticks (default 500)
  with --final-auction-sec (default 10), then write best.json and report.md.

Resumability:
  Every finished game appends one JSON record to <out_dir>/results.jsonl.
  Restarting with the same --run-id skips all completed work keys.

Python 3 standard library only. Nothing about the map is hardcoded.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import json
import os
import random
import statistics
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tournament  # noqa: E402


@dataclass(frozen=True)
class SeatPlan:
    bot_type: str  # "playbot" or "spicebot"
    strategy: str
    label: str
    persona: str = ""
    params_path: str = ""
    candidate_id: str = ""
    params_dict: dict[str, Any] | None = None

    def to_bot_spec(self) -> tournament.BotSpec:
        return tournament.BotSpec(
            bot_type=self.bot_type,
            strategy=self.strategy,
            label=self.label,
            persona=self.persona,
            params_path=self.params_path,
            candidate_id=self.candidate_id,
        )


@dataclass
class GameJob:
    work_key: str
    phase: str  # "phase1", "phase2", "final"
    mix_name: str
    seat_shift: int
    seat_specs: list[SeatPlan]
    playing_ticks: int
    auction_sec: int
    focus_candidate_id: str
    league_round: int = 0


def default_params(space: dict[str, dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, spec in space.items():
        if "default" in spec:
            val = spec["default"]
        else:
            val = 0.5 * (spec["min"] + spec["max"])
        out[k] = int(round(val)) if spec.get("type") == "int" else round(float(val), 6)
    return out


def clamp_param(val: float, spec: dict[str, Any]) -> Any:
    lo = float(spec["min"])
    hi = float(spec["max"])
    clamped = max(lo, min(hi, float(val)))
    if spec.get("type") == "int":
        return int(round(clamped))
    return round(clamped, 6)


def sample_random_params(space: dict[str, dict[str, Any]], rng: random.Random) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, spec in space.items():
        lo = float(spec["min"])
        hi = float(spec["max"])
        val = rng.uniform(lo, hi)
        out[k] = clamp_param(val, spec)
    return out


def mutate_params(
    base: dict[str, Any], space: dict[str, dict[str, Any]], rng: random.Random
) -> dict[str, Any]:
    """Mutate 1..3 random fields by ±10..20% of their range, clamped to bounds."""
    out = dict(base)
    keys = list(space.keys())
    if not keys:
        return out
    n_change = rng.randint(1, min(3, len(keys)))
    chosen = rng.sample(keys, n_change)
    for k in chosen:
        spec = space[k]
        span = float(spec["max"]) - float(spec["min"])
        if span <= 0:
            continue
        mag = rng.uniform(0.10, 0.20) * span
        sign = -1.0 if rng.random() < 0.5 else 1.0
        cur = float(out[k])
        nxt = clamp_param(cur + sign * mag, spec)
        # If clamped onto the boundary with zero change, flip direction so mutation actually moves
        if abs(float(nxt) - cur) < 1e-12:
            nxt = clamp_param(cur - sign * mag, spec)
        out[k] = nxt
    return out


def objective_key(mean_rank: float, mean_score: float, dnq_rate: float = 0.0) -> tuple[float, float, float]:
    """Lower is better: avoid DNQ first, then minimize mean rank, tie-break by highest mean score."""
    return (round(dnq_rate, 6), round(mean_rank, 6), -round(mean_score, 4))


def parse_deadline(spec: str, now: dt.datetime | None = None) -> dt.datetime:
    """Parse HH:MM (next occurrence), +Nh/+Nm/+Ns, or ISO timestamp into a local datetime."""
    ref = now or dt.datetime.now()
    s = spec.strip()
    if not s:
        return ref
    if s.startswith("+"):
        unit = s[-1].lower()
        val = float(s[1:-1])
        if unit == "h":
            return ref + dt.timedelta(hours=val)
        if unit == "m":
            return ref + dt.timedelta(minutes=val)
        if unit == "s":
            return ref + dt.timedelta(seconds=val)
        raise ValueError(f"Unsupported relative time '{spec}' (use +2h, +30m, +90s)")
    if len(s) == 5 and s[2] == ":":
        hh, mm = int(s[:2]), int(s[3:])
        cand = ref.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if cand <= ref:
            cand += dt.timedelta(days=1)
        return cand
    return dt.datetime.fromisoformat(s)


def _persona_seat(persona: str) -> SeatPlan:
    return SeatPlan(
        bot_type="spicebot",
        strategy="C",
        label=f"spicebot:persona={persona}",
        persona=persona,
    )


def _default_spice_seat(baseline_params_path: str = "") -> SeatPlan:
    if baseline_params_path:
        return SeatPlan(
            bot_type="spicebot",
            strategy="C",
            label=f"spicebot:params={Path(baseline_params_path).name}",
            params_path=baseline_params_path,
        )
    return SeatPlan(bot_type="spicebot", strategy="C", label="spicebot:C")


def _naive_spice_seat() -> SeatPlan:
    return SeatPlan(bot_type="spicebot", strategy="naive", label="spicebot:naive")


def _playbot_seat() -> SeatPlan:
    return SeatPlan(bot_type="playbot", strategy="", label="playbot-fixed")


def _pad_or_trim(base: list[SeatPlan], target: int, filler: list[SeatPlan]) -> list[SeatPlan]:
    out = list(base[:target])
    idx = 0
    while len(out) < target:
        out.append(filler[idx % len(filler)])
        idx += 1
    return out


def _candidate_seat(cand_id: str, params_path: Path, params_dict: dict[str, Any]) -> SeatPlan:
    return SeatPlan(
        bot_type="spicebot",
        strategy="C",
        label=f"cand:{cand_id}",
        params_path=str(params_path),
        candidate_id=cand_id,
        params_dict=params_dict,
    )


def rotate_seats(seats: list[SeatPlan], shift: int) -> list[SeatPlan]:
    n = len(seats)
    s = shift % n
    return list(seats) if s == 0 else seats[-s:] + seats[:-s]


def phase1_mixes(
    cand_seat: SeatPlan,
    *,
    seats: int = 8,
    baseline_params_path: str = "",
) -> list[tuple[str, list[SeatPlan]]]:
    """Four required Phase 1 mixes (supports 8 seats legacy or 20 seats competition scale)."""
    base_sp = _default_spice_seat(baseline_params_path)
    if seats == 8:
        return [
            ("mix_a_naive", [cand_seat] + [_playbot_seat() for _ in range(7)]),
            (
                "mix_b_sparring",
                [
                    cand_seat,
                    _persona_seat("shark"),
                    _persona_seat("shark"),
                    _persona_seat("sniper"),
                    _persona_seat("sniper"),
                    _persona_seat("hoarder"),
                    _persona_seat("warrior"),
                    base_sp,
                ],
            ),
            ("mix_c_default", [cand_seat] + [base_sp for _ in range(7)]),
            (
                "mix_d_aggro",
                [
                    cand_seat,
                    _persona_seat("shark"),
                    _persona_seat("shark"),
                    _persona_seat("hoarder"),
                    _persona_seat("warrior"),
                    _persona_seat("warrior"),
                    base_sp,
                    base_sp,
                ],
            ),
        ]

    # 20-seat (or arbitrary N-seat) mixes featuring playbot-fixed, all 4 personas, naive, and spicebot copies
    mix_a = _pad_or_trim([cand_seat], seats, [_playbot_seat(), _playbot_seat(), _naive_spice_seat()])
    sparring_core = [
        cand_seat,
        _persona_seat("shark"),
        _persona_seat("shark"),
        _persona_seat("shark"),
        _persona_seat("sniper"),
        _persona_seat("sniper"),
        _persona_seat("sniper"),
        _persona_seat("hoarder"),
        _persona_seat("hoarder"),
        _persona_seat("warrior"),
        _persona_seat("warrior"),
        _playbot_seat(),
        _playbot_seat(),
        _playbot_seat(),
        _naive_spice_seat(),
        _naive_spice_seat(),
        base_sp,
        base_sp,
        base_sp,
        base_sp,
    ]
    mix_b = _pad_or_trim(sparring_core, seats, [base_sp, _persona_seat("shark"), _persona_seat("sniper")])
    mix_c = [cand_seat] + [base_sp for _ in range(seats - 1)]
    aggro_core = [
        cand_seat,
        _persona_seat("shark"),
        _persona_seat("shark"),
        _persona_seat("shark"),
        _persona_seat("shark"),
        _persona_seat("shark"),
        _persona_seat("sniper"),
        _persona_seat("sniper"),
        _persona_seat("sniper"),
        _persona_seat("sniper"),
        _persona_seat("hoarder"),
        _persona_seat("hoarder"),
        _persona_seat("hoarder"),
        _persona_seat("warrior"),
        _persona_seat("warrior"),
        _persona_seat("warrior"),
        base_sp,
        base_sp,
        base_sp,
        base_sp,
    ]
    mix_d = _pad_or_trim(aggro_core, seats, [_persona_seat("shark"), _persona_seat("sniper"), base_sp])
    return [
        ("mix_a_naive", mix_a),
        ("mix_b_sparring", mix_b),
        ("mix_c_default", mix_c),
        ("mix_d_aggro", mix_d),
    ]


def league_mixes(
    challenger_seat: SeatPlan,
    champ_seats: list[SeatPlan],
    *,
    seats: int = 8,
    baseline_params_path: str = "",
) -> list[tuple[str, list[SeatPlan]]]:
    """Two league mixes: challenger + top-3 champs + balanced sparring & baseline field."""
    base_sp = _default_spice_seat(baseline_params_path)
    champs = list(champ_seats[:3])
    while len(champs) < 3:
        champs.append(base_sp)
    if seats == 8:
        return [
            (
                "league_m1",
                [challenger_seat]
                + champs
                + [_persona_seat("shark"), _persona_seat("hoarder"), _persona_seat("warrior"), base_sp],
            ),
            (
                "league_m2",
                [challenger_seat]
                + champs
                + [_persona_seat("shark"), _persona_seat("sniper"), _persona_seat("warrior"), base_sp],
            ),
        ]

    m1_fill = [
        _persona_seat("shark"),
        _persona_seat("shark"),
        _persona_seat("shark"),
        _persona_seat("sniper"),
        _persona_seat("sniper"),
        _persona_seat("hoarder"),
        _persona_seat("hoarder"),
        _persona_seat("warrior"),
        _persona_seat("warrior"),
        _playbot_seat(),
        _playbot_seat(),
        _naive_spice_seat(),
        base_sp,
        base_sp,
        base_sp,
        base_sp,
    ]
    m2_fill = [
        _persona_seat("shark"),
        _persona_seat("shark"),
        _persona_seat("sniper"),
        _persona_seat("sniper"),
        _persona_seat("sniper"),
        _persona_seat("hoarder"),
        _persona_seat("hoarder"),
        _persona_seat("warrior"),
        _persona_seat("warrior"),
        _playbot_seat(),
        _naive_spice_seat(),
        base_sp,
        base_sp,
        base_sp,
        base_sp,
        base_sp,
    ]
    return [
        ("league_m1", _pad_or_trim([challenger_seat] + champs + m1_fill, seats, [base_sp])),
        ("league_m2", _pad_or_trim([challenger_seat] + champs + m2_fill, seats, [base_sp])),
    ]


def final_mixes(
    cand_seat: SeatPlan,
    count: int,
    *,
    seats: int = 8,
    baseline_params_path: str = "",
) -> list[tuple[str, list[SeatPlan]]]:
    p1 = dict(phase1_mixes(cand_seat, seats=seats, baseline_params_path=baseline_params_path))
    base = [
        ("final_b_sparring", p1["mix_b_sparring"]),
        ("final_c_default", p1["mix_c_default"]),
        ("final_d_aggro", p1["mix_d_aggro"]),
    ]
    out: list[tuple[str, list[SeatPlan]]] = []
    for i in range(count):
        name, seat_list = base[i % len(base)]
        out.append((f"{name}_g{i + 1}", seat_list))
    return out


def save_candidate_file(cand_dir: Path, cand_id: str, params_dict: dict[str, Any]) -> Path:
    cand_dir.mkdir(parents=True, exist_ok=True)
    path = cand_dir / f"{cand_id}.json"
    if not path.exists():
        path.write_text(json.dumps(params_dict, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def load_completed_results(results_path: Path) -> dict[str, dict[str, Any]]:
    completed: dict[str, dict[str, Any]] = {}
    if not results_path.is_file():
        return completed
    with open(results_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                wk = rec.get("work_key")
                if wk:
                    completed[wk] = rec
            except json.JSONDecodeError:
                continue
    return completed


def append_result(results_path: Path, record: dict[str, Any], lock: threading.Lock) -> None:
    line = json.dumps(record, sort_keys=True) + "\n"
    with lock:
        with open(results_path, "a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass


def summarize_candidate(records: list[dict[str, Any]], cand_id: str) -> dict[str, float]:
    ranks: list[int] = []
    scores: list[int] = []
    dnqs = 0
    for rec in records:
        for seat in rec.get("seats", []):
            if seat.get("candidate_id") == cand_id:
                ranks.append(int(seat["rank"]))
                scores.append(int(seat["score"]))
                if seat.get("classification") == "DNQ":
                    dnqs += 1
    if not ranks:
        return {"n": 0, "mean_rank": 99.0, "mean_score": 0.0, "dnq_rate": 1.0, "wins": 0}
    return {
        "n": len(ranks),
        "mean_rank": statistics.mean(ranks),
        "mean_score": statistics.mean(scores),
        "dnq_rate": dnqs / len(ranks),
        "wins": sum(1 for r in ranks if r == 1),
    }


def write_report(
    *,
    out_dir: Path,
    candidates: dict[str, dict[str, Any]],
    all_game_recs: list[dict[str, Any]],
    league: list[str],
    league_log: list[str],
    best_cand_id: str,
    ticks: int,
    auction_sec: int,
    final_ticks: int,
    final_auction_sec: int,
) -> None:
    lines: list[str] = [
        f"# Spicebot Tuning Report ({out_dir.name})",
        "",
        f"- **Generated:** {dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Search games:** {sum(1 for r in all_game_recs if r['phase'] != 'final')} "
        f"(ticks={ticks}, auction={auction_sec}s)",
        f"- **Final verification games:** {sum(1 for r in all_game_recs if r['phase'] == 'final')} "
        f"(ticks={final_ticks}, auction={final_auction_sec}s)",
        f"- **Winner (`best.json`):** `{best_cand_id}`",
        "",
        "## Best Params (`best.json`)",
        "```json",
        json.dumps(candidates[best_cand_id], indent=2, sort_keys=True),
        "```",
        "",
    ]

    # Phase 1 per-mix tables
    p1_recs = [r for r in all_game_recs if r["phase"] == "phase1"]
    p1_mix_names = sorted({r["mix_name"] for r in p1_recs})
    if p1_recs:
        lines.append("## Phase 1: Random Search — Results by Mix")
        lines.append("")
        for mix in p1_mix_names:
            mix_recs = [r for r in p1_recs if r["mix_name"] == mix]
            cands_in_mix = sorted({r["focus_candidate_id"] for r in mix_recs})
            rows = []
            for cid in cands_in_mix:
                st = summarize_candidate(mix_recs, cid)
                rows.append((objective_key(st["mean_rank"], st["mean_score"], st["dnq_rate"]), cid, st))
            rows.sort(key=lambda x: x[0])
            lines.append(f"### {mix}")
            lines.append("| Candidate | Games | Mean Rank | Mean Score | Wins | DNQ Rate |")
            lines.append("|---|---:|---:|---:|---:|---:|")
            for _, cid, st in rows:
                lines.append(
                    f"| `{cid}` | {st['n']} | {st['mean_rank']:.2f} | {st['mean_score']:.1f} | "
                    f"{st['wins']} | {st['dnq_rate']:.2f} |"
                )
            lines.append("")

        # Phase 1 overall table
        p1_cands = sorted({r["focus_candidate_id"] for r in p1_recs})
        overall = []
        for cid in p1_cands:
            st = summarize_candidate(p1_recs, cid)
            overall.append((objective_key(st["mean_rank"], st["mean_score"], st["dnq_rate"]), cid, st))
        overall.sort(key=lambda x: x[0])
        lines.append("### Phase 1 Overall Standings")
        lines.append("| Rank | Candidate | Games | Mean Rank | Mean Score | Wins | DNQ Rate |")
        lines.append("|---:|---|---:|---:|---:|---:|---:|")
        for idx, (_, cid, st) in enumerate(overall, start=1):
            lines.append(
                f"| {idx} | `{cid}` | {st['n']} | {st['mean_rank']:.2f} | {st['mean_score']:.1f} | "
                f"{st['wins']} | {st['dnq_rate']:.2f} |"
            )
        lines.append("")

    # Phase 2 League standings
    p2_recs = [r for r in all_game_recs if r["phase"] == "phase2"]
    lines.append("## Phase 2: League Standings")
    lines.append("")
    lines.append("| Slot | Candidate | League Games | Mean Rank | Mean Score | Wins | DNQ Rate |")
    lines.append("|---:|---|---:|---:|---:|---:|---:|")
    for idx, cid in enumerate(league, start=1):
        st = summarize_candidate(p2_recs or p1_recs, cid)
        lines.append(
            f"| #{idx} | `{cid}` | {st['n']} | {st['mean_rank']:.2f} | {st['mean_score']:.1f} | "
            f"{st['wins']} | {st['dnq_rate']:.2f} |"
        )
    lines.append("")
    if league_log:
        lines.append("### League Promotion Log")
        for entry in league_log:
            lines.append(f"- {entry}")
        lines.append("")

    # Final validation table
    fin_recs = [r for r in all_game_recs if r["phase"] == "final"]
    if fin_recs:
        lines.append(f"## Final Top-3 Check ({final_ticks} ticks, {final_auction_sec}s auction)")
        lines.append("")
        lines.append("| Rank | Candidate | Games | Mean Rank | Mean Score | Wins | DNQ Rate |")
        lines.append("|---:|---|---:|---:|---:|---:|---:|")
        fin_rows = []
        for cid in league:
            st = summarize_candidate(fin_recs, cid)
            fin_rows.append((objective_key(st["mean_rank"], st["mean_score"], st["dnq_rate"]), cid, st))
        fin_rows.sort(key=lambda x: x[0])
        for idx, (_, cid, st) in enumerate(fin_rows, start=1):
            lines.append(
                f"| {idx} | `{cid}` | {st['n']} | {st['mean_rank']:.2f} | {st['mean_score']:.1f} | "
                f"{st['wins']} | {st['dnq_rate']:.2f} |"
            )
        lines.append("")

    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_tuning(
    *,
    space: dict[str, dict[str, Any]],
    out_dir: Path,
    phase1_deadline: dt.datetime | None = None,
    final_deadline: dt.datetime | None = None,
    phase1_budget_games: int | None = None,
    total_budget_games: int | None = None,
    ticks: int = 200,
    auction_sec: int = 5,
    final_ticks: int = 500,
    final_auction_sec: int = 10,
    final_games_per_champ: int = 3,
    seed: int = 42,
    seats: int = 8,
    seed_params_list: list[dict[str, Any]] | None = None,
    baseline_params_path: str = "",
    game_runner: Callable[[GameJob], list[dict[str, Any]]],
    max_workers: int = 1,
) -> dict[str, Any]:
    """Core resumable Phase 1 + Phase 2 + Final Check tuning engine."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cand_dir = out_dir / "candidates"
    results_path = out_dir / "results.jsonl"
    results_lock = threading.Lock()

    completed = load_completed_results(results_path)
    all_game_recs: list[dict[str, Any]] = list(completed.values())
    if completed:
        print(f"[resume] Loaded {len(completed)} completed game(s) from {results_path}", flush=True)

    rng = random.Random(seed)
    candidates: dict[str, dict[str, Any]] = {}
    cand_paths: dict[str, Path] = {}

    def register_candidate(cand_id: str, params_dict: dict[str, Any]) -> Path:
        # If resuming, prefer already-persisted params JSON on disk so parameters remain identical
        existing = cand_dir / f"{cand_id}.json"
        if existing.is_file():
            loaded = json.loads(existing.read_text(encoding="utf-8"))
            candidates[cand_id] = loaded
            cand_paths[cand_id] = existing
            return existing
        candidates[cand_id] = params_dict
        p = save_candidate_file(cand_dir, cand_id, params_dict)
        cand_paths[cand_id] = p
        return p

    def execute_batch(jobs: list[GameJob]) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        pending: list[GameJob] = []
        for job in jobs:
            if job.work_key in completed:
                results.append(completed[job.work_key])
            else:
                pending.append(job)

        if not pending:
            return results

        def _run_one(job: GameJob) -> dict[str, Any]:
            seats_out = game_runner(job)
            rec = {
                "work_key": job.work_key,
                "phase": job.phase,
                "mix_name": job.mix_name,
                "seat_shift": job.seat_shift,
                "playing_ticks": job.playing_ticks,
                "auction_sec": job.auction_sec,
                "focus_candidate_id": job.focus_candidate_id,
                "league_round": job.league_round,
                "finished_at": dt.datetime.now().isoformat(timespec="seconds"),
                "seats": seats_out,
            }
            append_result(results_path, rec, results_lock)
            with results_lock:
                completed[job.work_key] = rec
                all_game_recs.append(rec)
            return rec

        if max_workers <= 1 or len(pending) == 1:
            for job in pending:
                results.append(_run_one(job))
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(max_workers, len(pending))) as ex:
                futs = [ex.submit(_run_one, job) for job in pending]
                for fut in concurrent.futures.as_completed(futs):
                    results.append(fut.result())
        return results

    def search_games_done() -> int:
        return sum(1 for r in all_game_recs if r["phase"] in ("phase1", "phase2"))

    def phase1_games_done() -> int:
        return sum(1 for r in all_game_recs if r["phase"] == "phase1")

    # ---------------- PHASE 1: Random Search ----------------
    print("[tune] === Phase 1: Random Search ===", flush=True)
    # Count how many Phase 1 candidates were already recorded on disk (for exact resume replay)
    existing_p1_cands = sorted({r["focus_candidate_id"] for r in all_game_recs if r["phase"] == "phase1"})
    p1_cands: list[str] = []
    cand_idx = 0
    while True:
        cand_id = f"p1_c{cand_idx:03d}"
        replaying = cand_id in existing_p1_cands
        p1_done = phase1_games_done()
        total_done = search_games_done()
        if not replaying:
            if phase1_budget_games is not None and p1_done >= phase1_budget_games:
                break
            if total_budget_games is not None and total_done >= total_budget_games:
                break
            if phase1_deadline is not None and dt.datetime.now() >= phase1_deadline and cand_idx >= 3:
                break

        seeds = list(seed_params_list or [])
        if cand_idx < len(seeds):
            params_dict = dict(seeds[cand_idx])
        elif cand_idx == len(seeds) and not seeds:
            params_dict = default_params(space)
        else:
            # keep the first seed's flags (feature switches not in the space), resample only the space
            params_dict = {**(seeds[0] if seeds else {}), **sample_random_params(space, rng)}
        cpath = register_candidate(cand_id, params_dict)
        p1_cands.append(cand_id)

        cand_seat = _candidate_seat(cand_id, cpath, candidates[cand_id])
        mixes = phase1_mixes(cand_seat, seats=seats, baseline_params_path=baseline_params_path)
        jobs: list[GameJob] = []
        new_jobs_planned = 0
        for m_idx, (mix_name, base_seats) in enumerate(mixes):
            shift = (cand_idx * len(mixes) + m_idx) % seats
            wk = f"p1:{cand_id}:{mix_name}:s{shift}"
            if wk not in completed:
                if phase1_budget_games is not None and p1_done + new_jobs_planned >= phase1_budget_games:
                    break
                if total_budget_games is not None and total_done + new_jobs_planned >= total_budget_games:
                    break
                new_jobs_planned += 1
            rotated = rotate_seats(base_seats, shift)
            jobs.append(
                GameJob(
                    work_key=wk,
                    phase="phase1",
                    mix_name=mix_name,
                    seat_shift=shift,
                    seat_specs=rotated,
                    playing_ticks=ticks,
                    auction_sec=auction_sec,
                    focus_candidate_id=cand_id,
                )
            )
        if not jobs:
            break
        recs = execute_batch(jobs)
        st = summarize_candidate(recs, cand_id)
        if not replaying or new_jobs_planned > 0:
            print(
                f"[phase1] {cand_id}: mean_rank={st['mean_rank']:.2f} "
                f"mean_score={st['mean_score']:.1f} wins={st['wins']}/{st['n']} dnq={st['dnq_rate']:.2f}",
                flush=True,
            )
        cand_idx += 1

    # Rank Phase 1 candidates to seed Top-3 League
    p1_recs = [r for r in all_game_recs if r["phase"] == "phase1"]
    p1_ranked = []
    for cid in p1_cands:
        st = summarize_candidate(p1_recs, cid)
        if st["n"] > 0:
            p1_ranked.append((objective_key(st["mean_rank"], st["mean_score"], st["dnq_rate"]), cid, st))
    p1_ranked.sort(key=lambda x: x[0])

    if not p1_ranked:
        cid = "p1_c000"
        register_candidate(cid, default_params(space))
        league = [cid]
    else:
        league = [cid for _, cid, _ in p1_ranked[:3]]

    print(f"[tune] Initial League (top {len(league)}): {league}", flush=True)

    # ---------------- PHASE 2: League ----------------
    print("[tune] === Phase 2: League ===", flush=True)
    existing_p2_rounds = {int(r.get("league_round", 0)) for r in all_game_recs if r["phase"] == "phase2"}
    league_log: list[str] = [f"Initial league from Phase 1: {league}"]
    league_round = 0

    while True:
        next_round = league_round + 1
        replaying = next_round in existing_p2_rounds
        total_done = search_games_done()
        if not replaying:
            if total_budget_games is not None and total_done >= total_budget_games:
                break
            if final_deadline is not None and dt.datetime.now() >= final_deadline:
                break

        league_round = next_round
        chall_id = f"p2_r{league_round:03d}"
        # 4 in 5: mutate a random champion (1..3 fields, ±10..20% of range); 1 in 5: fully random
        is_random = (rng.random() < 0.20) or not league
        if is_random:
            origin = "random"
            chall_params = {**dict((seed_params_list or [{}])[0]), **sample_random_params(space, rng)}
        else:
            parent_id = rng.choice(league)
            origin = f"mutate({parent_id})"
            chall_params = mutate_params(candidates[parent_id], space, rng)

        cpath = register_candidate(chall_id, chall_params)
        chall_seat = _candidate_seat(chall_id, cpath, candidates[chall_id])
        champ_seats = [_candidate_seat(cid, cand_paths[cid], candidates[cid]) for cid in league]

        mixes = league_mixes(chall_seat, champ_seats, seats=seats, baseline_params_path=baseline_params_path)
        jobs = []
        new_jobs_planned = 0
        for m_idx, (mix_name, base_seats) in enumerate(mixes):
            shift = (league_round * 2 + m_idx) % seats
            wk = f"p2:r{league_round:03d}:{chall_id}:{mix_name}:s{shift}"
            if wk not in completed:
                if total_budget_games is not None and total_done + new_jobs_planned >= total_budget_games:
                    break
                new_jobs_planned += 1
            rotated = rotate_seats(base_seats, shift)
            jobs.append(
                GameJob(
                    work_key=wk,
                    phase="phase2",
                    mix_name=mix_name,
                    seat_shift=shift,
                    seat_specs=rotated,
                    playing_ticks=ticks,
                    auction_sec=auction_sec,
                    focus_candidate_id=chall_id,
                    league_round=league_round,
                )
            )
        if not jobs:
            break

        recs = execute_batch(jobs)
        chall_st = summarize_candidate(recs, chall_id)
        chall_obj = objective_key(chall_st["mean_rank"], chall_st["mean_score"], chall_st["dnq_rate"])

        champ_evals = []
        for cid in league:
            cst = summarize_candidate(recs, cid)
            champ_evals.append((objective_key(cst["mean_rank"], cst["mean_score"], cst["dnq_rate"]), cid, cst))
        champ_evals.sort(key=lambda x: x[0])  # best first, worst last
        worst_obj, worst_cid, worst_st = champ_evals[-1]

        if chall_obj < worst_obj:
            msg = (
                f"Round {league_round}: {chall_id} [{origin}] PROMOTED "
                f"(rank={chall_st['mean_rank']:.2f}, score={chall_st['mean_score']:.1f}) "
                f"replacing {worst_cid} (rank={worst_st['mean_rank']:.2f}, score={worst_st['mean_score']:.1f})"
            )
            updated = [(o, c) for o, c, _ in champ_evals[:-1]] + [(chall_obj, chall_id)]
            updated.sort(key=lambda x: x[0])
            league = [c for _, c in updated]
            league_log.append(msg)
            if not replaying or new_jobs_planned > 0:
                print(f"[league] {msg}", flush=True)
        else:
            if not replaying or new_jobs_planned > 0:
                print(
                    f"[league] Round {league_round}: {chall_id} [{origin}] rejected "
                    f"(rank={chall_st['mean_rank']:.2f}, score={chall_st['mean_score']:.1f} "
                    f"vs worst {worst_cid} rank={worst_st['mean_rank']:.2f}, score={worst_st['mean_score']:.1f})",
                    flush=True,
                )

    # ---------------- FINAL CHECK: Top 3 at final_ticks / final_auction_sec ----------------
    best_cand_id = league[0]
    if final_games_per_champ > 0 and league:
        print(
            f"[tune] === Final Top-{len(league)} Check "
            f"({final_games_per_champ} games each, {final_ticks} ticks, {final_auction_sec}s auction) ===",
            flush=True,
        )
        final_jobs: list[GameJob] = []
        for c_idx, cid in enumerate(league):
            cseat = _candidate_seat(cid, cand_paths[cid], candidates[cid])
            for m_idx, (mix_name, base_seats) in enumerate(
                final_mixes(cseat, final_games_per_champ, seats=seats, baseline_params_path=baseline_params_path)
            ):
                shift = (c_idx * final_games_per_champ + m_idx) % seats
                rotated = rotate_seats(base_seats, shift)
                final_jobs.append(
                    GameJob(
                        work_key=f"final:{cid}:{mix_name}:s{shift}",
                        phase="final",
                        mix_name=mix_name,
                        seat_shift=shift,
                        seat_specs=rotated,
                        playing_ticks=final_ticks,
                        auction_sec=final_auction_sec,
                        focus_candidate_id=cid,
                    )
                )
        fin_recs = execute_batch(final_jobs)
        fin_ranked = []
        for cid in league:
            st = summarize_candidate(fin_recs, cid)
            fin_ranked.append((objective_key(st["mean_rank"], st["mean_score"], st["dnq_rate"]), cid, st))
        fin_ranked.sort(key=lambda x: x[0])
        best_cand_id = fin_ranked[0][1]
        for idx, (_, cid, st) in enumerate(fin_ranked, start=1):
            print(
                f"[final] #{idx} {cid}: mean_rank={st['mean_rank']:.2f} "
                f"mean_score={st['mean_score']:.1f} wins={st['wins']}/{st['n']} dnq={st['dnq_rate']:.2f}",
                flush=True,
            )

    best_path = out_dir / "best.json"
    best_path.write_text(
        json.dumps(candidates[best_cand_id], indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    write_report(
        out_dir=out_dir,
        candidates=candidates,
        all_game_recs=all_game_recs,
        league=league,
        league_log=league_log,
        best_cand_id=best_cand_id,
        ticks=ticks,
        auction_sec=auction_sec,
        final_ticks=final_ticks,
        final_auction_sec=final_auction_sec,
    )
    print(f"[tune] Done! Best candidate: {best_cand_id} -> {best_path}", flush=True)
    return {
        "best_candidate_id": best_cand_id,
        "best_params": candidates[best_cand_id],
        "league": league,
        "games_total": len(all_game_recs),
    }


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Overnight resumable tuner & league runner for spicebot")
    p.add_argument("--space", default="tools/space.json", help="Params search space JSON")
    p.add_argument("--out-dir", default="tools/results", help="Base output directory")
    p.add_argument("--run-id", default="", help="Run ID (reuse same ID to resume)")
    p.add_argument("--ticks", type=int, default=200, help="playingTicks during search (default: 200)")
    p.add_argument("--tick-ms", type=int, default=500, help="tickIntervalMs (default: 500)")
    p.add_argument("--auction-sec", type=int, default=5, help="Auction round seconds during search (default: 5)")
    p.add_argument("--final-ticks", type=int, default=500, help="playingTicks for final top-3 check (default: 500)")
    p.add_argument(
        "--final-auction-sec",
        type=int,
        default=10,
        help="Auction round seconds for final top-3 check (default: 10)",
    )
    p.add_argument("--final-games", type=int, default=3, help="Final validation games per top-3 champ (default: 3)")
    p.add_argument("--starting-balance", type=int, default=100000, help="Starting cash per team")
    p.add_argument("--seats", type=int, default=8, help="Player seats per game (default: 8; use 20 for competition scale)")
    p.add_argument("--map-id", type=int, default=None, help="Optional mapId")
    p.add_argument("--map-file", default="", help="Optional map ZIP (or YAML folder) to upload on each server")
    p.add_argument(
        "--seed-params",
        default="",
        help="Optional comma-separated JSON param files to seed Phase 1 (e.g. spicebot/params/best.json,spicebot/params/backup-r026.json)",
    )
    p.add_argument(
        "--baseline-params",
        default="",
        help="Optional JSON params file for baseline spicebot seats in sparring/league mixes (e.g. spicebot/params/best.json)",
    )
    p.add_argument("--server", default="http://localhost:8080", help="Base game server URL")
    p.add_argument("--servers", type=int, default=1, help="Number of parallel local servers")
    p.add_argument("--server-jar", default="", help="Prebuilt game-server JAR path (faster than mvn)")
    p.add_argument("--admin-secret", default="changeme-local", help="Admin secret")
    p.add_argument("--no-start-server", action="store_true", help="Reuse running servers only")
    p.add_argument("--league-at", default="02:00", help="When to switch Phase 1 -> Phase 2 (HH:MM, +Nm, or ISO)")
    p.add_argument("--until", default="06:00", help="When to stop Phase 2 and run final check (HH:MM, +Nm, or ISO)")
    p.add_argument(
        "--budget-games",
        type=int,
        default=0,
        help="Optional max search games (Phase 1 + Phase 2); 0 = time-limited by --until",
    )
    p.add_argument(
        "--phase1-games",
        type=int,
        default=0,
        help="Optional explicit Phase 1 game budget (overrides --league-at)",
    )
    p.add_argument("--seed", type=int, default=42, help="RNG seed for deterministic search & resume")
    p.add_argument("--playbot-dir", default="playbot-fixed", help="Sparring naive bot dir")
    p.add_argument("--spicebot-dir", default="spicebot", help="Spicebot dir")
    p.add_argument("--store-detail", action="store_true", help="Also log per-store inventory CSV (slower)")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    repo_root = Path(__file__).resolve().parent.parent
    space_path = (repo_root / args.space).resolve() if not Path(args.space).is_absolute() else Path(args.space)
    space = json.loads(space_path.read_text(encoding="utf-8"))

    run_id = args.run_id or f"tune_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"
    out_dir = (repo_root / args.out_dir / run_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    bot_logs_dir = out_dir / "bot_logs"

    # Resolve budgets & deadlines
    budget_games: int | None = args.budget_games if args.budget_games > 0 else None
    phase1_budget: int | None = args.phase1_games if args.phase1_games > 0 else None
    if budget_games is not None and phase1_budget is None:
        # When running with an explicit game budget (e.g. dry run), split ~60% Phase 1 / ~40% Phase 2
        phase1_budget = max(12, int(budget_games * 0.6)) if budget_games >= 16 else max(4, budget_games // 2)

    now = dt.datetime.now()
    phase1_deadline = None if phase1_budget is not None else parse_deadline(args.league_at, now)
    final_deadline = None if budget_games is not None else parse_deadline(args.until, now)

    bin_dir = Path("/tmp/spice-tournament-bin")
    playbot_bin = tournament.build_go_bot(repo_root / args.playbot_dir, bin_dir / "playbot-fixed")
    spicebot_bin = tournament.build_go_bot(repo_root / args.spicebot_dir, bin_dir / "spicebot")
    spicebot_caps = tournament.detect_spicebot_flags(spicebot_bin)
    print(
        f"[tune] spicebot capabilities: --persona={spicebot_caps.has_persona}, --params={spicebot_caps.has_params}",
        flush=True,
    )

    server_jar = Path(args.server_jar).resolve() if args.server_jar else None
    map_file = (
        (repo_root / args.map_file).resolve()
        if args.map_file and not Path(args.map_file).is_absolute()
        else (Path(args.map_file).resolve() if args.map_file else None)
    )
    baseline_params_path = ""
    if args.baseline_params:
        bp = (repo_root / args.baseline_params).resolve() if not Path(args.baseline_params).is_absolute() else Path(args.baseline_params).resolve()
        baseline_params_path = str(bp)
    seed_params_list: list[dict[str, Any]] = []
    if args.seed_params:
        for tok in [s.strip() for s in args.seed_params.split(",") if s.strip()]:
            sp = (repo_root / tok).resolve() if not Path(tok).is_absolute() else Path(tok).resolve()
            seed_params_list.append(json.loads(sp.read_text(encoding="utf-8")))

    pool = tournament.ServerPool(
        repo_root=repo_root,
        base_url=args.server,
        admin_secret=args.admin_secret,
        count=args.servers,
        log_dir=out_dir,
        auto_start=not args.no_start_server,
        server_jar=server_jar,
        map_file=map_file,
        seats=args.seats,
    )
    pool.start()

    scores_path = out_dir / "scores.csv"
    ticks_path = out_dir / "ticks.csv"
    csv_lock = threading.Lock()
    game_seq_lock = threading.Lock()
    game_seq = [len(load_completed_results(out_dir / "results.jsonl"))]

    scores_exists = scores_path.is_file() and scores_path.stat().st_size > 0
    ticks_exists = ticks_path.is_file() and ticks_path.stat().st_size > 0

    try:
        with (
            open(scores_path, "a", newline="", encoding="utf-8") as sf,
            open(ticks_path, "a", newline="", encoding="utf-8") as tf,
        ):
            scores_writer = csv.writer(sf)
            ticks_writer = csv.writer(tf)
            if not scores_exists:
                scores_writer.writerow(tournament.SCORES_HEADER)
            if not ticks_exists:
                ticks_writer.writerow(tournament.TICKS_HEADER)

            def live_runner(job: GameJob) -> list[dict[str, Any]]:
                with game_seq_lock:
                    game_seq[0] += 1
                    g_idx = game_seq[0]
                slot = pool.acquire()
                try:
                    assignments = [
                        tournament.SeatAssignment(
                            seat_index=i,
                            team_id=slot.resolved_teams[i][0],
                            team_name=slot.resolved_teams[i][1],
                            api_key=slot.resolved_teams[i][2],
                            spec=job.seat_specs[i].to_bot_spec(),
                        )
                        for i in range(len(job.seat_specs))
                    ]
                    est_play_s = (job.playing_ticks * args.tick_ms) / 1000.0
                    est_stores = max(24, len(job.seat_specs) * 2)
                    est_auc_s = est_stores * job.auction_sec
                    timeout = max(120.0, est_play_s * 2.0 + est_auc_s * 2.0 + 90.0)
                    recs = tournament.run_single_game(
                        api=slot.api,
                        playing_ticks=job.playing_ticks,
                        tick_ms=args.tick_ms,
                        auction_round_seconds=job.auction_sec,
                        starting_balance=args.starting_balance,
                        auction_strategy="SEQUENTIAL",
                        map_id=slot.map_id if slot.map_id is not None else args.map_id,
                        game_timeout=timeout,
                        run_id=run_id,
                        game_index=g_idx,
                        matchup_label=f"{job.phase}:{job.mix_name}",
                        assignments=assignments,
                        playbot_bin=playbot_bin,
                        spicebot_bin=spicebot_bin,
                        spicebot_caps=spicebot_caps,
                        playbot_extra=[],
                        spicebot_extra=[],
                        scores_writer=scores_writer,
                        ticks_writer=ticks_writer,
                        stores_writer=None,
                        csv_lock=csv_lock,
                        bot_logs_dir=bot_logs_dir,
                        collect_store_detail=args.store_detail,
                        verbose=True,
                    )
                    with csv_lock:
                        sf.flush()
                        tf.flush()
                    return [
                        {
                            "seat_index": r["seat_index"],
                            "team_name": r["team_name"],
                            "candidate_id": r["candidate_id"],
                            "bot_label": r["bot_label"],
                            "persona": r["persona"],
                            "params_hash": r["params_hash"],
                            "rank": r["rank"],
                            "score": r["score"],
                            "balance": r["balance"],
                            "owned_stores": r["owned_stores"],
                            "classification": r["classification"],
                        }
                        for r in recs
                    ]
                finally:
                    pool.release(slot)

            run_tuning(
                space=space,
                out_dir=out_dir,
                phase1_deadline=phase1_deadline,
                final_deadline=final_deadline,
                phase1_budget_games=phase1_budget,
                total_budget_games=budget_games,
                ticks=args.ticks,
                auction_sec=args.auction_sec,
                final_ticks=args.final_ticks,
                final_auction_sec=args.final_auction_sec,
                final_games_per_champ=args.final_games,
                seed=args.seed,
                seats=args.seats,
                seed_params_list=seed_params_list or None,
                baseline_params_path=baseline_params_path,
                game_runner=live_runner,
                max_workers=args.servers,
            )
        return 0
    finally:
        pool.stop()


if __name__ == "__main__":
    sys.exit(main())
