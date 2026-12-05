# Status: overnight tuning (2026-12-04 19:40 Bucharest)

## Done
- spicebot features (params, personas, profiler, store choice, price reader, queue jump, demand estimate, memory). Device commit 169e949.
- Code review fixes (6 issues, all tested). In the cloud copy only (commit 05bb4d4). **Not yet on the device.**
- Antigravity: estimator + memory (a7d1dd7) and runner tools/ (e7e635a), 7/7 tests, 17-game dry run on their PC OK.
- Cloud copy of space.json has 3 more params (SharkAvoid 0.3–1.0, Picky 0.4–1.0, PriceStep 0.01–0.08) and SnipeFrac min 0. Not on the device.

## Baseline (500 ticks, 10 s rounds, before tuning)
- v1: C 1.65M (1st), old bot 1.41M / 1.35M / 1.09M. C seats also got 1.28M and 0.20M (store luck).
- v2: **sniper 2.84M (1st)**, shark 2.00M, C 1.82M, shark 1.79M, C 1.54M, hoarder 0.20M, warriors ~0.
- v3: **sniper 2.21M (1st)**, C 1.72M / 1.65M, shark 1.42M, C 1.39M / 1.09M, hoarder 0.27M, warrior ~0.
- So late bidding (sniper) wins. Tuning should find this; cloud space.json now lets SnipeFrac go down to 0 (was 0.1), like the sniper persona.

## Next
1. Sync review fixes + space.json additions to the device and commit locally.
2. Start the night run at 22:00 Bucharest (command in handoff.md).
3. Morning report.

## 2026-12-05 morning
- night1 done on Ancusi's PC: 375 games (308 search, 58 league until the PC slept at 03:54, 9 final). Report: night1-report.pdf.
- Chosen: p2_r021 -> spicebot/params/best.json (best league record, steadiest in final). Backup: p2_r026 (tuner's final pick) -> spicebot/params/backup-r026.json.
- Finding: tuned bots only ~0.3-0.5 rank better than default C vs strong bots; luck dominates. Next gains are code (auction timing, endgame, supplier capacity). Antigravity fixes ran 9 full games without crashes.
- Organizers' storeIds change not on team origin/main yet (b5efca4).
- Next: Ancusi picks approach A/B/C from the report; memory test; tuning run 2; compete.sh rehearsal.
