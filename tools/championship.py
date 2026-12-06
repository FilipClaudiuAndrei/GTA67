#!/usr/bin/env python3
"""Run five local championship scenarios with two prebuilt finalists."""

import argparse
import csv
import hashlib
import json
import statistics
import subprocess
import sys
from pathlib import Path

import tournament

ROOT = Path(__file__).resolve().parents[1]
COMP = "spicebot:params=spicebot/params/competition.json"
COMBO = "spicebot:params=spicebot/params/combo.json"
SCENARIOS = {
    "head-to-head": f"{COMP}*8,{COMBO}*6,naive*2,playbot*2",
    "auction": f"spicebot:persona=shark*7,spicebot:persona=sniper*5,{COMP}*4,playbot*2",
    "pricing": f"spicebot:persona=warrior*12,{COMP}*4,playbot*2",
    "mixed": f"spicebot:persona=shark*3,spicebot:persona=sniper*3,spicebot:persona=hoarder*3,spicebot:persona=warrior*3,{COMP}*2,naive*2,playbot*2",
}


def section(name, rows, expected_games):
    head_to_head = {}
    groups = {}
    for row in rows:
        group = row["bot_label"]
        record = (int(row["rank"]), int(row["score"]))
        groups.setdefault(group, []).append(record)
        if group in ("claudiu", "anca"):
            game = (row["run_id"], row["game_index"])
            if group in head_to_head.setdefault(game, {}):
                raise ValueError(f"Duplicate finalist {group} in {game}")
            head_to_head[game][group] = record[0]
    counts = {}
    for row in rows:
        key = (row["run_id"], row["game_index"])
        counts.setdefault(key, set()).add(row["seat_index"])
    if (
        len(rows) != expected_games * 20 or len(counts) != expected_games
        or any(len(seats) != 20 for seats in counts.values())
        or len(head_to_head) != expected_games
        or any(set(game) != {"claudiu", "anca"} for game in head_to_head.values())
    ):
        raise ValueError(f"{name} requires {expected_games} full games with both finalists")
    claudiu = sum(game["claudiu"] < game["anca"] for game in head_to_head.values())
    anca = sum(game["anca"] < game["claudiu"] for game in head_to_head.values())
    lines = [
        f"## {name}",
        "",
        f"Head-to-head results by rank in {expected_games} games. "
        f"Claudiu {claudiu}, Anca {anca}, ties {expected_games - claudiu - anca}.",
        "",
        "| Bot | Entries | Wins | Top 3 | Mean rank | Median score | Collapses |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for bot, records in sorted(groups.items()):
        ranks, scores = zip(*records)
        lines.append(
            f"| {bot} | {len(records)} | {ranks.count(1)} | "
            f"{sum(rank <= 3 for rank in ranks)} | {statistics.mean(ranks):.2f} | "
            f"{statistics.median(scores):,.0f} | {sum(score < 1000 for score in scores)} |"
        )
    return "\n".join(lines)


def saved_matches(out, scenario, games):
    matches = {}
    for folder in sorted(out.iterdir()):
        if folder.name != scenario and not folder.name.startswith(scenario + "-retry-"):
            continue
        path = folder / "scores.csv"
        if not path.is_file():
            continue
        by_game = {}
        with path.open(newline="", encoding="utf-8") as file:
            for row in csv.DictReader(file):
                if row.get("ticks_logged") == "500":
                    by_game.setdefault(int(row["game_index"]), []).append(row)
        for game, rows in by_game.items():
            if 1 <= game <= games and len(rows) == 20 and len({row["seat_index"] for row in rows}) == 20:
                matches.setdefault(game, rows)
    return matches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--claudiu", nargs=2, required=True, metavar=("BINARY", "PRESET"))
    parser.add_argument("--anca", nargs=2, required=True, metavar=("BINARY", "PRESET"))
    parser.add_argument("--held-out-map", required=True, type=Path, action="append",
                        help="Held-out map ZIP, repeat for up to five maps")
    parser.add_argument("--server-jar", required=True, type=Path)
    parser.add_argument("--server", default="http://127.0.0.1:18850")
    parser.add_argument("--servers", type=int, default=4)
    parser.add_argument("--games-per-scenario", type=int, default=7)
    parser.add_argument("--resume", action="store_true", help="Preserve and reuse completed games")
    parser.add_argument("--smoke", action="store_true", help="Run one full-size game")
    args = parser.parse_args()
    if args.games_per_scenario < 1:
        parser.error("--games-per-scenario must be positive")
    if not args.run_id or not args.run_id.replace("-", "_").isidentifier():
        parser.error("Use a run ID made of letters, numbers, underscores or hyphens")
    alternate_maps = [path.resolve() for path in args.held_out_map]
    if len(set(alternate_maps)) != len(alternate_maps) or len(alternate_maps) > 5:
        parser.error("Provide one to five distinct held-out maps")
    if any(not path.is_file() or path.name == "comp40.zip" for path in alternate_maps):
        parser.error("Provide held-out map ZIPs other than comp40.zip")
    main_map = ROOT / "tools/maps/comp40.zip"
    runs = [(name, name, lineup, main_map, args.games_per_scenario) for name, lineup in SCENARIOS.items()]
    games_per_map, extra_games = divmod(args.games_per_scenario, len(alternate_maps))
    for index, map_file in enumerate(alternate_maps):
        games = games_per_map + (index < extra_games)
        if games:
            runs.append((f"held-out-{index + 1}", "held-out", SCENARIOS["mixed"], map_file, games))
    if args.smoke:
        runs = [("smoke", "smoke", SCENARIOS["head-to-head"], main_map, 1)]
    finalists = []
    inputs = {}
    for label in ("claudiu", "anca"):
        binary, preset = (Path(p).resolve() for p in getattr(args, label))
        finalists += ["--external-spicebot", label, str(binary), str(preset)]
        inputs[label] = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (binary, preset)}
    out = ROOT / "tools/results" / args.run_id
    manifest = out / "finalists.json"
    if args.resume:
        if not manifest.is_file() or json.loads(manifest.read_text(encoding="utf-8")) != inputs:
            parser.error("Resume requires the original finalists and unchanged presets")
    else:
        out.mkdir(parents=True, exist_ok=False)
        manifest.write_text(json.dumps(inputs, indent=2) + "\n", encoding="utf-8")
    scenario_rows = {}
    scenario_counts = {}
    for name, scenario, opponents, map_file, games in runs:
        tournament.parse_lineup(opponents, expected_seats=18)
        parts = opponents.split(",")
        midpoint = len(parts) // 2
        lineup = ",".join(["@claudiu", *parts[:midpoint], "@anca", *parts[midpoint:]])
        existing = saved_matches(out, name, games)
        missing = [g for g in range(1, games + 1) if g not in existing]
        attempt = name
        retry = 1
        while (out / attempt).exists():
            attempt = f"{name}-retry-{retry:03}"
            retry += 1
        if missing:
            print(f"{name}: retaining {len(existing)} games, running {missing}", flush=True)
            subprocess.run(
                [
                    sys.executable, "-B", "tools/loop_runner.py", "--out-dir", str(out), "--run-id", attempt,
                    "--server", args.server, "--servers", str(min(len(missing), args.servers)),
                    "--server-jar", str(args.server_jar.resolve()), "--map-file", str(map_file),
                    "--games", str(games), "--seats", "20", "--playing-ticks", "500",
                    "--tick-ms", "500", "--auction-round-seconds", "2", "--game-timeout", "1800",
                    "--skip-store-detail", "--playbot-dir", "playbot",
                    "--spicebot-args=--playing-ticks=500", "--lineup", lineup, *finalists,
                    "--game-numbers", *map(str, missing),
                ],
                cwd=ROOT, check=True,
            )
        matches = saved_matches(out, name, games)
        if len(matches) != games:
            raise ValueError(f"{name}: expected {games} completed games, found {len(matches)}")
        for rows in matches.values():
            scenario_rows.setdefault(scenario, []).extend(rows)
        scenario_counts[scenario] = scenario_counts.get(scenario, 0) + games
    combined = [row for rows in scenario_rows.values() for row in rows]
    sections = [section("Overall", combined, sum(scenario_counts.values()))]
    sections.extend(section(name, rows, scenario_counts[name]) for name, rows in scenario_rows.items())
    (out / "championship.md").write_text("\n\n".join(sections) + "\n", encoding="utf-8")
    print(out / "championship.md")


if __name__ == "__main__":
    main()
