import csv
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import argparse
import subprocess

parser = argparse.ArgumentParser(description="Summarize an existing tournament, or run a fresh one with tournament.py arguments after --.")
parser.add_argument("run_id", help="Directory name under tools/results")
parser.add_argument("--compare", nargs=2, metavar=("NEW", "OLD"))
argv = sys.argv[1:]
split = argv.index("--") if "--" in argv else len(argv)
args = parser.parse_args(argv[:split])
root = Path(__file__).resolve().parents[1]
run = root / "tools/results" / args.run_id
if run.name != args.run_id or args.run_id in ("", ".", ".."):
    parser.error("Use a plain run ID")
if split < len(argv):
    extra = argv[split+1:]
    if run.exists() or any(a.split("=")[0] in ("--out-dir", "--run-id") for a in extra):
        parser.error("Choose a fresh ID and omit --out-dir and --run-id")
    subprocess.run([sys.executable, "tools/loop_runner.py", "--run-id", args.run_id, *extra], cwd=root, check=True)
if not (run / "scores.csv").is_file():
    parser.error(f"Missing scores in {run}")
lines = []
def report(*items):
    lines.append(" ".join(map(str, items)))

logs = {(int(m[1]), m[2]): p for p in (run / "bot_logs").glob("*.log")
        if (m := re.match(r"g(\d+)_p\d+_id\d+_(.+)_(?:playbot|spicebot)$", p.stem))}
rows = list(csv.DictReader((run / "scores.csv").open(newline="", encoding="utf-8")))
groups = defaultdict(list)
metrics = defaultdict(list)
by_game = defaultdict(lambda: defaultdict(list))
for row in rows:
    rank = int(row["rank"])
    team = row["team_name"]
    score = int(row["score"])
    path = logs.get((int(row["game_index"]), team.replace(" ", "_")))
    if not path:
        parser.error(f"Missing bot log for {team} in game {row['game_index']}")
    log = path.read_text(encoding="utf-8", errors="replace")
    preset = re.search(r'\bfile=(?:")?[^\r\n]*?[/\\]([^/\\\s"]+\.json)', log)
    if preset:
        group = preset[1]
    else:
        group = row["persona"] or row["bot_strategy"] or row["bot_type"]
    groups[group].append((rank, score))
    by_game[group][int(row["game_index"])].append(rank)
    bids = []
    seen_bid = None
    for line in log.splitlines():
        if 'msg="auction: bid"' in line:
            seen_bid = int(re.search(r' amount=(\d+)', line)[1])
        elif 'msg="auction: bid failed"' in line:
            seen_bid = None
        elif 'msg="auction: closed"' in line:
            if re.search(r' winner="?'+re.escape(team)+r'(?:"| )', line) and seen_bid is not None:
                bids.append(seen_bid)
            seen_bid = None
    contracts = [(int(q), int(d), int(p)) for q,d,p in re.findall(r'contracts: submitted[^\n]*? qty=(\d+) dur=(\d+) price=(\d+)', log)]
    orders = len(contracts)
    tiny = sum(q < 5 for q,d,p in contracts)
    queued = len(re.findall(r'msg="contracts: submitted"[^\n]* queued=true', log))
    stuck = len(set(re.findall(r'msg="contracts: stuck in queue"[^\n]* contract=(\d+)', log)))
    price_sets = [int(x) for x in re.findall(r'msg="pricing: set"[^\n]* price=(\d+)', log)]
    empty = sum(x == 1000000 for x in price_sets)
    prices = [x for x in price_sets if x != 1000000]
    status_empty = len(re.findall(r'msg=status[^\n]* inv=0\b', log))
    status_count = log.count("msg=status")
    if preset:
        for key in ("top3" if rank <= 3 else "other presets", group):
            metrics[key].append((bids, orders, queued, stuck, empty, status_empty, status_count, prices, tiny, contracts))
report("games:", len({r["game_index"] for r in rows}), "rows:", len(rows))
report("| Preset | Entries | Mean rank | Top 3 | Score below 1,000 | Mean score |")
report("| --- | ---: | ---: | ---: | ---: | ---: |")
for group, scores in sorted(groups.items(), key=lambda pair: statistics.mean(x[0] for x in pair[1])):
    n = len(scores)
    report(f"| {group} | {n} | {statistics.mean(x[0] for x in scores):.2f} | {sum(r <= 3 for r, _ in scores)}/{n} | {sum(s < 1000 for _, s in scores)} | {statistics.mean(s for _, s in scores):,.0f} |")
for name, group in metrics.items():
    bids = [b for x in group for b in x[0]]
    prices = [p for x in group for p in x[7]]
    contracts = [c for x in group for c in x[9]]
    report(name, "tracked bids", len(bids), "median paid proxy", statistics.median(bids) if bids else None,
          "mean orders/queued/stuck/pause", [round(statistics.mean(x[i] for x in group), 2) for i in range(1,5)],
          "empty snapshots", sum(x[5] for x in group), "/", sum(x[6] for x in group),
          "median quoted price", statistics.median(prices) if prices else None,
          "tiny orders", sum(x[8] for x in group), "/", sum(x[1] for x in group),
          "median duration", statistics.median(d for q,d,p in contracts) if contracts else None,
          "median upfront cost", statistics.median(q*d*p for q,d,p in contracts) if contracts else None)
if args.compare:
    if set(args.compare) - by_game.keys():
        parser.error("Unknown preset. Available: " + ", ".join(by_game))
    new, old = (by_game[n] for n in args.compare)
    results = [statistics.mean(new[g]) - statistics.mean(old[g]) for g in sorted(new.keys() & old.keys())]
    report("paired games, new ranks better/tied/worse", sum(x<0 for x in results),sum(x==0 for x in results),sum(x>0 for x in results))

if not rows:
    parser.error("Empty scores.csv")
for name in ("top3", "other presets"):
    samples = metrics.get(name, [])
    snapshots = sum(x[6] for x in samples)
    orders = sum(x[1] for x in samples)
    if snapshots and orders:
        report(f"- {name}: empty inventory in {sum(x[5] for x in samples)/snapshots:.1%} of snapshots, queued at submission {sum(x[2] for x in samples)/orders:.1%} of orders.")
output = run / "summary.md"
output.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(output.read_text(encoding="utf-8"))
