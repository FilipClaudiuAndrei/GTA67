# Status: competition prep (2026-12-05 09:40 Bucharest)

## Done
- night1 tuning, report PDF, best.json = p2_r021 (commit 240e25b).
- Antigravity night work committed (afeb1dd..a89ad3e), 9 full games without crashes.
- A/B/C check: tied, keep C.
- Organizers' repo (github.com/lmarsanu/SpiceRush) added as remote `organizers` and merged (ea63c37): /game/state zones[].storeIds.
- Ancusi picked approach **B**. Done in a 20-min slot (tests pass, `go vet` + `go test -race`):
  - Item 5: spicebot reads zones[].storeIds; exact store count per zone in maxBidFloat (falls back to the estimate when absent).
  - Item 2: endgameDur = min(D, T-t+1) (contract delivers on tick T, refunded after); taperBuffer shrinks TargetBuffer to 0 over the last D ticks.
  - Tests: spicebot/internal/strategy/prep_test.go.
  - Files written to the PC but NOT committed yet (Ancusi to run `git add spicebot && git commit`).
- Team walkthrough PDF (Romanian): project files reports/spicebot-walkthrough.pdf.

## Next (approach B)
1. Item 1: auction timing (event-driven bids, avoid 500 ms cooldown dead zone, final shot before deadline). Biggest gain; today's test game showed BID_TOO_LOW races.
2. Items 3 (supplier capacity) and 4 (ratios, contract limit).
3. Test game with best.json after the changes.
4. Memory test, tuning run 2 on PC, compete.sh rehearsal.

## Blocked
- Nothing.
