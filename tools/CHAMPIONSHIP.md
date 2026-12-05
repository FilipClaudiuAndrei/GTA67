# Local Spicebot championship

Use the chosen preset from Claudiu's branch and the preset Anca selects for her
published branch. Keep Anca's checkout in the sibling folder
`C:\Main\GTA67\anca`. Record the two commit IDs before building. Build each
checkout's `spicebot/./cmd/bot` with `go build` and give the executables distinct
names. Both bots and the server run locally.

Run this command from Claudiu's repository root in PowerShell, substituting the
actual binaries, presets, and held-out maps. Choose maps with at least 40 stores
that neither finalist tuned on. To regenerate the two 40-store variants used in
the first championship, run
`python -B tools/maps/championship_maps.py tools/results/championship-maps`.
The variants change supplier prices and capacity, zone population, and which
stores belong to each zone. Use a fresh run ID for each attempt.

```powershell
python -B tools/championship.py championship1 `
  --claudiu C:/Main/GTA67/bots/claudiu.exe spicebot/params/clod-contested-075.json `
  --anca C:/Main/GTA67/bots/anca.exe C:/Main/GTA67/anca/spicebot/params/competition.json `
  --held-out-map tools/results/championship-maps/tight-basin.zip `
  --held-out-map tools/results/championship-maps/broad-basin.zip `
  --server-jar game-server/target/retail-sim-0.0.1-SNAPSHOT.jar
```

The command runs seven games each against a standard lineup, aggressive auction
bots, aggressive pricing bots, mixed personas, and the mixed lineup on the
held-out map. Repeat `--held-out-map` to split those seven games across multiple
maps. Each game runs with 20 seats and 500 ticks. The two finalists occupy one
seat each and rotate with the lineup. Each game starts with fresh bot processes.
An optional `--smoke` runs one game to check both binaries are wired correctly.
After a stop, rerun with the original inputs and `--resume`. The runner keeps
games with all 20 final scores and 500 logged ticks, and replays any missing
game numbers with their original seat rotation. Retry logs live in separate
directories within the same run.

Look in `tools/results/<run-id>/` for hashes of the binaries and presets, match
logs, scores and the championship report. The report includes wins, top-three
finishes, mean rank, median final score, scores below 1,000, and direct
head-to-head results. For close results, look for patterns across scenarios and
review the individual scores before selecting the base for a combined candidate.

For the combined candidate, compare the best finishers' bids, remaining cash
after auctions, stock coverage, capacity, cancellations, and selling prices.
Promising changes should be isolated and tested against the selected finalist.
Copying a whole persona or combining several untested changes makes attribution
difficult. Keep the best tested finalist available as the fallback.
