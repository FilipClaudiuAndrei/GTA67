# Handoff: competition prep for spicebot (2026-12-05 15:35 Bucharest)

Read `AGENTS.md` first (shared rules, file ownership, server mechanics). This file is the
state of the work; `status.md` is the short checklist.

## Facts (confirmed)
- 20 teams, 40 stores (outposts) per map, **max 2 stores per team** (Ancusi, 15:30), start cash 100,000.
- 3 games, each a different unknown map, ~500 ticks (~20 min). Sequential auction. Real opponent bots.
- Ranking: scores of the 3 games summed, but DNQ (no store) classification groups first: never DNQ.
- Server: score = cash + inventory (cheapest supplier price) + contract refunds; stores worth 0.
  Contracts are paid UP FRONT at submit; deliveries over free shelf space are DISCARDED
  (SimulationEngine.processDelivery), no refund; cancel refunds remaining cost minus penalty %.
- Rule: hardcode nothing about the map. All behaviour behind params flags, default off.

## Team / workflow
- Ancusi decides; speaks Romanian/English, likes short answers. Claude + Antigravity do the work now.
  Claudiu (Codex) may only add `strategies/*.md` + `params/*.json` (+ supply.go) on his own branch
  (e.g. `clod2`), Claude reviews and merges. Ana is done.
- Shared folder on Ancusi's PC: `GTA67`, keep it on `spicebot-local`. Claude commits there via
  device tools (git bundle from cloud -> `.xfer/` -> ff merge); Ancusi pushes (`git push origin spicebot-local`).
  Team repo is public (FilipClaudiuAndrei/GTA67): cloud can `git fetch` read-only.
- Cloud test games: game server dies between turns -> restart jar in the same command; one 20-seat
  300-tick game takes ~5 min.

## Code state (spicebot-local, latest fb42c9c on the PC; GitHub may be behind until Ancusi pushes)
- Auction (Claude): auction v2 flags `Auc*`; two-phase rule `AucTwoPhase` (+ TopFrac/OffTop/SecondMult/SecondLate);
  cross-game price memory `AucMarketMemory` (`<memory>-market.json`, needs >=1 live round).
- Supply (Claudiu `Sup*`), pricing (Ana `Prc*`, learn/rivals.go).
- Cash fix (Claude, 00f43aa): `SupTickBudget` (one stock budget per tick; before, CashForStock was re-applied
  to remaining cash after every order) and `SupOverflowCancel` (0.9: cancel the longest contract when the shelf is 90% full).
- Status log line every 10 ticks (`msg=status`: balance, inv, shelf, active/queued contracts, inflow).
- Restart safety: a bot restarted after the auction does not save memory. Rehearsal passed (compete.sh,
  killed in auction + mid-game, restarted, 3rd/8).
- Params files (`spicebot/params/`): best, auction-v2, combo, two-phase, **two-phase-fix**, clod-supply,
  clod-long/pricing/quiet/shelf, **competition.json (= copy of best.json, MUST be replaced, see below)**.
- Tools (Antigravity): comp40 40-store map, 20 seats (extra teams auto-created), `PRESET=league2`, `MEMORY_DIR`,
  run-local-game.sh seat `ext` (no bot, for compete.sh rehearsals). Runbook: `spicebot/COMPETE.md`.

## What the test games say (20 seats, comp40)
- Claudiu's run (3 maps x 500 ticks, in `strategies/clod-long.md`): two-phase best (mean rank 4.7, avg 389k);
  auction-v2 10.0, combo 9.3, best 14.7 (4/6 near 0), clod-quiet 6/6 near 0. 26 of 54 bots ended < 1,000.
- Claude's cloud games r1, r2 (300 ticks): several best/auction-v2/persona bots ended near 0 despite big sales.
- f1, f2 (two-phase vs two-phase-fix x4 each): fix avg 520k vs 507k, 0/8 fix bots collapsed.
- Cause of collapse (status logs): bots start trading with too little cash (auction + first prepaid orders),
  then bleed on QUEUED contracts cancelled at a penalty. Shelves were mostly EMPTY, not overflowing.
- Single games are mostly luck; trust only multi-game results.

## Running now
- Ancusi's local `tools/results/league2-cmp/` (6 games, 500 ticks, best/auction-v2/combo/two-phase/clod-supply,
  2 each + sparring). Started ~15:12; 3/6 done at 15:27. Read `scores.csv` (params_hash -> preset).

## Next steps
1. Read league2-cmp, write the report (all results above), then set `params/competition.json` to the winner
   (likely two-phase or two-phase-fix). Do NOT leave it on best.json.
2. Brainstorm next steps with the brainstorming thread "Decide competition auction strategy". Candidates:
   no supplier queueing when cash is low; cash reserve after auction (auction leaves enough for first stock);
   second store may use half the reserve (not built); stronger control group in the league.
3. Tonight (after Ancusi's go): league/tuner on the PC with two-phase-fix included; PC must not sleep;
   use relative times (`--league-at +5h`), not clock times.
4. Before game 1: final rehearsal per COMPETE.md with a fresh memory folder.
