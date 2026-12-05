#!/usr/bin/env python3
"""Summarise a tournament run: python3 tools/league_report.py tools/results/<run_id>
Per version (params file or persona): games, mean rank, top-3 rate, avg/worst score,
collapses (score < 100k), and from bot logs: stuck-in-queue lines and dial activity."""
import csv, collections, glob, os, re, sys

run = sys.argv[1]
hash2name = {}
log_of = collections.defaultdict(list)  # name -> bot log paths
for f in glob.glob(os.path.join(run, "bot_logs", "*.log")):
    with open(f, errors="ignore") as fh:
        head = fh.read(20000)
    m = re.search(r"msg=params hash=(\w+) file=(\S*) persona=\"?(\w*)", head)
    if m:
        name = os.path.basename(m.group(2).strip('"')).replace(".json", "") or m.group(3) or "default"
        hash2name[m.group(1)] = name
        log_of[name].append(f)

rows = collections.defaultdict(list)
games = set()
with open(os.path.join(run, "scores.csv")) as fh:
    for r in csv.DictReader(fh):
        games.add(r["game_index"])
        h = r["params_hash"].strip()
        name = hash2name.get(h) or r["persona"] or r["bot_type"] or "?"
        if r["bot_type"] == "spicebot" and r["bot_strategy"] == "naive":
            name = "naive"
        rows[name].append((int(r["rank"]), int(float(r["score"]))))

def logstats(name):
    stuck = sub = chase = safe = 0
    for f in log_of.get(name, []):
        with open(f, errors="ignore") as fh:
            for line in fh:
                if "contracts: submitted" in line: sub += 1
                elif "stuck in queue" in line: stuck += 1
                elif "standing: mode" in line:
                    if "mode=1" in line: chase += 1
                    elif "mode=-1" in line: safe += 1
    return sub, stuck, chase, safe

print(f"run {run}: {len(games)} games")
print(f"{'version':22} {'n':>4} {'meanRank':>8} {'top3':>5} {'avg':>7} {'worst':>7} {'<100k':>5}  stuck/sub   chase/safe switches")
for name, v in sorted(rows.items(), key=lambda kv: sum(a for a, _ in kv[1]) / len(kv[1])):
    rk = [a for a, _ in v]; sc = [b for _, b in v]
    sub, stuck, chase, safe = logstats(name)
    st = f"{stuck}/{sub}" if sub else "-"
    print(f"{name:22} {len(v):4} {sum(rk)/len(rk):8.1f} {sum(r<=3 for r in rk)/len(rk):5.0%} {sum(sc)/len(sc)/1000:6.0f}k {min(sc)/1000:6.0f}k {sum(s<100000 for s in sc):5}  {st:>10}  {chase}/{safe}")
