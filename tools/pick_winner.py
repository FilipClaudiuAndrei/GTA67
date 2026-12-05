#!/usr/bin/env python3
"""Print the params file of the best version in a tournament run:
lowest mean rank among params-file versions with no collapse (score < 100k);
if every version collapsed at least once, fewest collapses first.
Usage: python3 tools/pick_winner.py tools/results/<run_id> [spicebot/params]"""
import csv, collections, glob, os, re, sys

run = sys.argv[1]
params_dir = sys.argv[2] if len(sys.argv) > 2 else "spicebot/params"
hash2file = {}
for f in glob.glob(os.path.join(run, "bot_logs", "*.log")):
    with open(f, errors="ignore") as fh:
        m = re.search(r"msg=params hash=(\w+) file=(\S*)", fh.read(20000))
    if m and m.group(2).strip('"'):
        hash2file[m.group(1)] = os.path.basename(m.group(2).strip('"'))
rows = collections.defaultdict(list)
with open(os.path.join(run, "scores.csv")) as fh:
    for r in csv.DictReader(fh):
        name = hash2file.get(r["params_hash"].strip())
        if name:
            rows[name].append((int(r["rank"]), int(float(r["score"]))))
best = min(rows.items(), key=lambda kv: (sum(s < 100000 for _, s in kv[1]), sum(a for a, _ in kv[1]) / len(kv[1])))
for name, v in sorted(rows.items(), key=lambda kv: sum(a for a, _ in kv[1]) / len(kv[1])):
    print(f"# {name}: n={len(v)} meanRank={sum(a for a,_ in v)/len(v):.2f} collapses={sum(s<100000 for _,s in v)}", file=sys.stderr)
print(os.path.join(params_dir, best[0]))
