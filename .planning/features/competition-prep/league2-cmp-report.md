# league2-cmp: what the test games teach (2026-12-05, 6 games)

Setup: Ancusi's PC, comp40 map (40 stores), 20 seats, 500 ticks, 6 games, max 2 stores/team.
Per game: best, auction-v2, combo, two-phase, clod-supply (2 seats each) + personas (shark, sniper, hoarder, warrior) + naive/playbot.
two-phase-fix was not in this run (it started before the fix).

| Preset | Games | Mean rank | Avg score | Worst | Top 5 | Wins |
|---|---|---|---|---|---|---|
| **two-phase** | 12 | **4.8** | **1,585k** | 944k | 7 | 3 |
| combo | 12 | 6.3 | 1,328k | 764k | 4 | 1 |
| clod-supply | 12 | 6.5 | 1,380k | 114k | 6 | 1 |
| best (was competition.json) | 12 | 7.8 | 1,143k | **1k** | 6 | 0 |
| auction-v2 | 12 | 8.4 | 1,030k | **0k** | 4 | 0 |
| shark | 12 | 10.1 | 885k | 0k | 3 | 1 |
| sniper | 12 | 12.3 | 683k | 0k | 0 | 0 |
| naive / playbot | 24 | 15.5 | 55k | | 0 | 0 |
| hoarder / warrior | 12 | 16-19 | ~0-80k | | 0 | 0 |

## What we learn
1. **two-phase is the clear winner** (same as Claudiu's 3-map run: mean rank 4.7 there). It won 3 of 6 games, took 1st+2nd in game 6, and never fell below 944k.
2. **It is the only "safe" preset**: 0 collapses in 12 seats. best and auction-v2 each collapsed once to ~0, shark twice, sniper 4 times. Safe top placement is Ancusi's stated goal.
3. **Which part helps** (presets differ by flag groups):
   - supply flags (Sup*): best -> clod-supply = +1.3 ranks, the biggest single gain.
   - two-phase auction rule: combo -> two-phase = +1.5 ranks.
   - pricing (Prc*) and auction-v2 alone: no clear gain in 6 games.
4. **Collapses keep the same shape**: high revenue (hoarder 3.3M avg revenue) but score near 0. Cash is spent on prepaid/queued contracts, not lost on sales. The cash fix (SupTickBudget + SupOverflowCancel) targets exactly this; in cloud tests two-phase-fix had 0/8 collapses and +13k avg vs two-phase.
5. Luck is still large (two-phase ranks 1 to 10). 6 games are enough to pick a preset, not to tune decimals.

## Done
- `spicebot/params/competition.json` = **two-phase-fix** (two-phase + cash fix). Committed on the PC: 0f3d7ea (spicebot-local, not pushed).

## Open
- Run two-phase-fix vs two-phase head to head at 500 ticks/20 seats (tonight's league).
- Ideas for next work: see the brainstorm thread.
