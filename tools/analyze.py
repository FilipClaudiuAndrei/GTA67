#!/usr/bin/env python3
"""Analyze an overnight tuning run (results.jsonl, scores.csv, ticks.csv, candidates/).

Read-only on the run directory; tolerates half-written trailing lines while tune.py
is still writing. Python 3 standard library only.

Usage:
    python3 tools/analyze.py --run tools/results/night1 --out tools/results/night1/analysis
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


MIX_ORDER = [
    "mix_a_naive",
    "mix_b_sparring",
    "mix_c_default",
    "mix_d_aggro",
    "league",
    "final",
]

PER_STRATEGY_HEADER = [
    "bot_type",
    "games",
    "mean_rank",
    "median_rank",
    "win_rate",
    "top3_rate",
    "mean_score",
    "std_score",
    "dnq_rate",
    "mean_stores",
]


@dataclass
class GroupStats:
    bot_type: str
    games: int
    mean_rank: float
    median_rank: float
    win_rate: float
    top3_rate: float
    mean_score: float
    std_score: float
    dnq_rate: float
    mean_stores: float


def normalize_bot_type(seat: dict[str, Any]) -> str:
    cid = str(seat.get("candidate_id") or "").strip()
    if cid:
        return f"cand:{cid}"
    label = str(seat.get("bot_label") or "").strip()
    if label:
        return label
    persona = str(seat.get("persona") or "").strip()
    if persona:
        return f"spicebot:persona={persona}"
    return "unknown"


def mix_bucket(phase: str, mix_name: str) -> str:
    p = (phase or "").strip().lower()
    m = (mix_name or "").strip()
    ml = m.lower()
    if p == "phase2" or ml.startswith("league"):
        return "league"
    if p == "final" or ml.startswith("final"):
        return "final"
    return m or p or "unknown"


def read_results_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    by_key: dict[str, dict[str, Any]] = {}
    ordered: list[dict[str, Any]] = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except json.JSONDecodeError:
                # Tolerate half-written trailing line while tune.py is running.
                continue
            if not isinstance(obj, dict) or not isinstance(obj.get("seats"), list):
                continue
            wk = str(obj.get("work_key") or "")
            if wk:
                by_key[wk] = obj
            else:
                ordered.append(obj)
    if by_key:
        ordered = list(by_key.values()) + ordered
    return ordered


def read_candidates(cand_dir: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not cand_dir.is_dir():
        return out
    for p in sorted(cand_dir.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            out[p.stem] = data
    return out


def read_space(space_path: Path | None) -> list[str]:
    if space_path is None or not space_path.is_file():
        return []
    try:
        data = json.loads(space_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(data, dict):
        return list(data.keys())
    return []


def read_scores_csv(path: Path) -> dict[int, list[dict[str, Any]]]:
    by_game: dict[int, list[dict[str, Any]]] = defaultdict(list)
    if not path.is_file():
        return by_game
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if not row or None in row:
                continue
            try:
                g_idx = int(row["game_index"])
                seat_idx = int(row["seat_index"])
                score = int(row["score"])
            except (KeyError, TypeError, ValueError):
                # Tolerate truncated trailing row.
                continue
            team = (row.get("team_name") or "").strip()
            matchup = (row.get("matchup_label") or "").strip()
            if not team or not matchup:
                continue
            by_game[g_idx].append(
                {
                    "game_index": g_idx,
                    "seat_index": seat_idx,
                    "team_name": team,
                    "score": score,
                    "matchup_label": matchup,
                    "params_hash": (row.get("params_hash") or "").strip(),
                }
            )
    return by_game


def map_game_seats_to_candidates(
    results: list[dict[str, Any]], scores_by_game: dict[int, list[dict[str, Any]]]
) -> dict[tuple[int, int], str]:
    """Return {(game_index, seat_index): candidate_id} for all matched candidate seats."""
    # Index results by (matchup_label, exact seat score signature)
    by_sig: dict[tuple[str, tuple[tuple[int, str, int], ...]], list[dict[str, Any]]] = defaultdict(list)
    by_hash_sig: dict[tuple[str, tuple[tuple[int, str, str], ...]], list[dict[str, Any]]] = defaultdict(list)

    for rec in results:
        matchup = f"{rec.get('phase', '')}:{rec.get('mix_name', '')}"
        seats = rec.get("seats") or []
        try:
            sig = tuple(sorted((int(s["seat_index"]), str(s["team_name"]), int(s["score"])) for s in seats))
            hsig = tuple(
                sorted((int(s["seat_index"]), str(s["team_name"]), str(s.get("params_hash") or "")) for s in seats)
            )
        except (KeyError, TypeError, ValueError):
            continue
        by_sig[(matchup, sig)].append(rec)
        by_hash_sig[(matchup, hsig)].append(rec)

    seat_map: dict[tuple[int, int], str] = {}
    for g_idx, rows in sorted(scores_by_game.items()):
        if not rows:
            continue
        matchup = rows[0]["matchup_label"]
        sig = tuple(sorted((r["seat_index"], r["team_name"], r["score"]) for r in rows))
        matched: dict[str, Any] | None = None
        if by_sig.get((matchup, sig)):
            matched = by_sig[(matchup, sig)].pop(0)
        else:
            hsig = tuple(sorted((r["seat_index"], r["team_name"], r["params_hash"]) for r in rows))
            if by_hash_sig.get((matchup, hsig)):
                matched = by_hash_sig[(matchup, hsig)].pop(0)
        if matched is None:
            continue
        for s in matched.get("seats") or []:
            cid = str(s.get("candidate_id") or "").strip()
            if cid:
                seat_map[(g_idx, int(s["seat_index"]))] = cid
    return seat_map


def compute_stats(bot_type: str, seat_rows: list[dict[str, Any]]) -> GroupStats:
    ranks = [int(r["rank"]) for r in seat_rows]
    scores = [float(r["score"]) for r in seat_rows]
    stores = [int(r.get("owned_stores") or 0) for r in seat_rows]
    n = len(seat_rows)
    dnqs = sum(
        1
        for r in seat_rows
        if str(r.get("classification") or "").strip().upper() == "DNQ" or int(r.get("owned_stores") or 0) == 0
    )
    return GroupStats(
        bot_type=bot_type,
        games=n,
        mean_rank=statistics.mean(ranks),
        median_rank=float(statistics.median(ranks)),
        win_rate=sum(1 for rk in ranks if rk == 1) / n,
        top3_rate=sum(1 for rk in ranks if rk <= 3) / n,
        mean_score=statistics.mean(scores),
        std_score=statistics.stdev(scores) if n >= 2 else 0.0,
        dnq_rate=dnqs / n,
        mean_stores=statistics.mean(stores),
    )


def sort_stats(stats: list[GroupStats]) -> list[GroupStats]:
    return sorted(stats, key=lambda s: (s.mean_rank, -s.mean_score, s.bot_type))


def format_stats_table(stats: list[GroupStats]) -> str:
    lines = [
        "| Bot Type | Games | Mean Rank | Median Rank | Win Rate | Top-3 Rate | Mean Score | Std Score | DNQ Rate | Mean Stores |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in stats:
        lines.append(
            f"| `{s.bot_type}` | {s.games} | {s.mean_rank:.2f} | {s.median_rank:.1f} | "
            f"{s.win_rate * 100:.1f}% | {s.top3_rate * 100:.1f}% | {s.mean_score:,.0f} | "
            f"{s.std_score:,.0f} | {s.dnq_rate * 100:.1f}% | {s.mean_stores:.2f} |"
        )
    return "\n".join(lines) + "\n"


def write_per_strategy(out_dir: Path, stats: list[GroupStats], total_games: int) -> None:
    csv_path = out_dir / "per_strategy.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(PER_STRATEGY_HEADER)
        for s in stats:
            w.writerow(
                [
                    s.bot_type,
                    s.games,
                    f"{s.mean_rank:.4f}",
                    f"{s.median_rank:.2f}",
                    f"{s.win_rate:.4f}",
                    f"{s.top3_rate:.4f}",
                    f"{s.mean_score:.2f}",
                    f"{s.std_score:.2f}",
                    f"{s.dnq_rate:.4f}",
                    f"{s.mean_stores:.4f}",
                ]
            )

    md = [
        "# Per-Strategy Results",
        "",
        f"Total completed games analyzed: **{total_games}** (sorted by mean rank, tie-broken by mean score).",
        "",
        format_stats_table(stats),
    ]
    (out_dir / "per_strategy.md").write_text("\n".join(md), encoding="utf-8")


def write_per_mix(out_dir: Path, by_mix: dict[str, dict[str, list[dict[str, Any]]]]) -> None:
    lines = [
        "# Per-Mix Breakdown",
        "",
        "Stats split by matchup mix (`mix_a`..`mix_d`, `league`, `final`).",
        "",
    ]
    ordered_mixes = [m for m in MIX_ORDER if m in by_mix] + sorted(m for m in by_mix if m not in MIX_ORDER)
    for m in ordered_mixes:
        groups = by_mix[m]
        stats = sort_stats([compute_stats(bt, rows) for bt, rows in groups.items()])
        lines.append(f"## {m}")
        lines.append("")
        lines.append(format_stats_table(stats).rstrip())
        lines.append("")
    (out_dir / "per_mix.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def pearson_r(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    mx = statistics.mean(xs)
    my = statistics.mean(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0.0 or dy == 0.0:
        return None
    return num / (dx * dy)


def split_terciles(pairs: list[tuple[float, float]]) -> tuple[list[tuple[float, float]], list[tuple[float, float]], list[tuple[float, float]]]:
    sp = sorted(pairs, key=lambda x: x[0])
    n = len(sp)
    if n < 3:
        return sp, [], []
    i1 = n // 3
    i2 = (2 * n) // 3
    return sp[:i1], sp[i1:i2], sp[i2:]


def format_tercile(bucket: list[tuple[float, float]]) -> str:
    if not bucket:
        return "—"
    lo = bucket[0][0]
    hi = bucket[-1][0]
    mr = statistics.mean(r for _, r in bucket)
    return f"{mr:.2f} (`{lo:.3g}`–`{hi:.3g}`, n={len(bucket)})"


def write_params_effect(
    out_dir: Path,
    space_keys: list[str],
    candidates: dict[str, dict[str, Any]],
    cand_stats: dict[str, GroupStats],
) -> None:
    # Determine parameter keys: space.json order, plus any extra numeric keys in candidates
    keys = list(space_keys)
    seen = set(keys)
    for cid in sorted(candidates):
        for k, v in sorted(candidates[cid].items()):
            if k not in seen and isinstance(v, (int, float)) and not isinstance(v, bool):
                keys.append(k)
                seen.add(k)

    rows_data: list[tuple[float, str, float | None, str, str, str, int]] = []
    for k in keys:
        pairs: list[tuple[float, float]] = []
        for cid, st in cand_stats.items():
            pdict = candidates.get(cid)
            if not pdict or k not in pdict:
                continue
            val = pdict[k]
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                continue
            pairs.append((float(val), st.mean_rank))
        xs = [p[0] for p in pairs]
        ys = [p[1] for p in pairs]
        r = pearson_r(xs, ys)
        low, mid, high = split_terciles(pairs)
        sort_key = abs(r) if r is not None else -1.0
        rows_data.append((sort_key, k, r, format_tercile(low), format_tercile(mid), format_tercile(high), len(pairs)))

    rows_data.sort(key=lambda x: (-x[0], x[1]))

    lines = [
        "# Parameter Effects on Mean Rank",
        "",
        "Correlation `r` is Pearson correlation between parameter value and candidate **mean rank**.",
        "**Negative `r`** means higher parameter values correlate with **better (lower) rank**; positive `r` means lower values perform better.",
        "Sorted by `|r|` descending.",
        "",
        "| Parameter | N | Corr (`r` vs rank) | Low Tercile (mean rank) | Mid Tercile (mean rank) | High Tercile (mean rank) |",
        "|---|---:|---:|---|---|---|",
    ]
    for _, k, r, lo_s, mid_s, hi_s, n in rows_data:
        r_s = f"{r:+.3f}" if r is not None else "N/A"
        lines.append(f"| `{k}` | {n} | {r_s} | {lo_s} | {mid_s} | {hi_s} |")
    (out_dir / "params_effect.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_timeline_csv(
    out_dir: Path,
    ticks_path: Path,
    seat_map: dict[tuple[int, int], str],
    top5_cands: list[str],
) -> None:
    top_set = set(top5_cands)
    # tick -> cand_id -> list of scores
    sums: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    if ticks_path.is_file() and top_set and seat_map:
        with open(ticks_path, encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if not row or None in row:
                    continue
                try:
                    g_idx = int(row["game_index"])
                    seat_idx = int(row["seat_index"])
                    cid = seat_map.get((g_idx, seat_idx))
                    if cid not in top_set:
                        continue
                    tick = int(row["tick"])
                    score = float(row["score"])
                except (KeyError, TypeError, ValueError):
                    continue
                sums[tick][cid].append(score)

    out_path = out_dir / "timeline.csv"
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["tick"] + top5_cands)
        for tick in sorted(sums):
            row_out: list[Any] = [tick]
            for cid in top5_cands:
                vals = sums[tick].get(cid)
                row_out.append(f"{statistics.mean(vals):.2f}" if vals else "")
            w.writerow(row_out)


def write_top_md(
    out_dir: Path,
    top_stats: list[GroupStats],
    candidates: dict[str, dict[str, Any]],
    space_keys: list[str],
) -> None:
    param_keys = list(space_keys)
    seen = set(param_keys)
    for st in top_stats:
        cid = st.bot_type.removeprefix("cand:")
        for k in sorted(candidates.get(cid, {})):
            if k not in seen:
                param_keys.append(k)
                seen.add(k)

    lines = [
        f"# Top {len(top_stats)} Candidates",
        "",
        "## Performance Summary",
        "",
        format_stats_table(top_stats).rstrip(),
        "",
        "## Parameters",
        "",
    ]
    if param_keys:
        lines.append("| Rank | Candidate | " + " | ".join(f"`{k}`" for k in param_keys) + " |")
        lines.append("|---:|---|" + "|".join("---:" for _ in param_keys) + "|")
        for idx, st in enumerate(top_stats, start=1):
            cid = st.bot_type.removeprefix("cand:")
            pdict = candidates.get(cid, {})
            vals = []
            for k in param_keys:
                v = pdict.get(k)
                if v is None:
                    vals.append("—")
                elif isinstance(v, float):
                    vals.append(f"{v:.4g}")
                else:
                    vals.append(str(v))
            lines.append(f"| #{idx} | `{cid}` | " + " | ".join(vals) + " |")
    else:
        lines.append("*(No candidate parameter files found.)*")

    (out_dir / "top.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def analyze_run(run_dir: Path, out_dir: Path, space_path: Path | None = None) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    if space_path is None:
        default_space = Path(__file__).resolve().parent / "space.json"
        if default_space.is_file():
            space_path = default_space

    results = read_results_jsonl(run_dir / "results.jsonl")
    candidates = read_candidates(run_dir / "candidates")
    space_keys = read_space(space_path)
    scores_by_game = read_scores_csv(run_dir / "scores.csv")

    by_bot: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_mix: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))

    for rec in results:
        mb = mix_bucket(str(rec.get("phase") or ""), str(rec.get("mix_name") or ""))
        for seat in rec.get("seats") or []:
            bt = normalize_bot_type(seat)
            by_bot[bt].append(seat)
            by_mix[mb][bt].append(seat)

    all_stats = sort_stats([compute_stats(bt, rows) for bt, rows in by_bot.items()])
    cand_stats_list = [s for s in all_stats if s.bot_type.startswith("cand:")]
    cand_stats_map = {s.bot_type.removeprefix("cand:"): s for s in cand_stats_list}

    top10 = cand_stats_list[:10]
    top5_ids = [s.bot_type.removeprefix("cand:") for s in cand_stats_list[:5]]

    seat_map = map_game_seats_to_candidates(results, scores_by_game)

    write_per_strategy(out_dir, all_stats, total_games=len(results))
    write_per_mix(out_dir, by_mix)
    write_params_effect(out_dir, space_keys, candidates, cand_stats_map)
    write_timeline_csv(out_dir, run_dir / "ticks.csv", seat_map, top5_ids)
    write_top_md(out_dir, top10, candidates, space_keys)

    return {
        "games": len(results),
        "strategies": len(all_stats),
        "candidates": len(cand_stats_list),
        "matched_candidate_seats": len(seat_map),
        "top5": top5_ids,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze a Spice Rush overnight tuning run.")
    parser.add_argument("--run", required=True, help="Path to tuning run directory (e.g. tools/results/night1)")
    parser.add_argument("--out", required=True, help="Output directory for analysis artifacts")
    parser.add_argument("--space", default=None, help="Path to space.json (default: tools/space.json)")
    args = parser.parse_args(argv)

    run_dir = Path(args.run)
    out_dir = Path(args.out)
    space_path = Path(args.space) if args.space else None

    summary = analyze_run(run_dir=run_dir, out_dir=out_dir, space_path=space_path)
    print(
        f"[analyze] Done: games={summary['games']} strategies={summary['strategies']} "
        f"candidates={summary['candidates']} matched_seats={summary['matched_candidate_seats']} -> {out_dir}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
