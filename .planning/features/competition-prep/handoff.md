# Handoff: spicebot competition prep (2026-12-05 17:00 Bucharest)
Read AGENTS.md + spicebot/COMPETE.md first. Previous handoff: 2026-12-05-1535-handoff.md.

## Done since 15:35 (all on spicebot-local on Ancusi's PC, local commits; Ancusi pushes)
- league2-cmp report (6 games): two-phase best (mean rank 4.8, 0 collapses). Report: /mnt/project-files/reports/2026-12-05-league2-cmp-report.md
- competition.json = two-phase-fix (0f3d7ea).
- LEAK (server code + logs): every contract starts QUEUED; the queue activates highest offeredPrice first and only if the WHOLE qty fits; 20 bots rush the cheapest suppliers, so 30-55% of orders get stuck. Our bot cancels stuck ones (20% penalty); a queued contract that expires refunds 0.
- New flags (all default off), tests in internal/strategy/supply_stuck_test.go:
  SupStuckMemory, SupStuckAfter, SupEffectivePick, SupQueueAware (anti-queue.json);
  SupPremiumAdapt/SupPremiumMax (anti-queue-adapt.json);
  SupFreeShare, AucKeepWon, AucReserveDurFrac (anti-queue-reserve.json);
  SupBufferAdapt, SupCashAdapt, PosAdapt/PosChaseCut (adaptive.json = all of the above + 4 dials).
  Fix 95449f0: SupFreeShare claims the supplier per tick (was 1-unit order spam); all suppliers contested while stuck rate > 15%.
- tools/league_report.py <run dir>: per-version mean rank, top-3, collapses, stuck/sub.
- COMPETE.md: between-games playbook (switch competition.json between games, same --memory).

## Running
- League night2d on the PC (3 servers, 20 seats, comp40, 500 ticks, 170 games), started ~16:50.
  Lineup: adaptive x3, competition x3, anti-queue x3, anti-queue-reserve x3, anti-queue-adapt x2, combo x2, shark, sniper, naive, playbot.
  Key comparison: adaptive vs anti-queue-reserve (only the dials differ); all vs competition.
- Ancusi wants an update every 2 h. Morning: winner = best mean rank with no collapses (tie within 0.5 -> simpler) -> cp to params/competition.json, commit, Ancusi pushes, rehearsal with compete.sh + fresh memory folder.

## Open
- Brainstorm thread "Decide competition auction strategy" has the finding; no answer yet.
- Colleague (Claudiu?) may run an AI improvement loop on his own branch (prompt given in thread).
