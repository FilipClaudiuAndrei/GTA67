# Codex 2: pricing and the rival sheet

Branch: `feat/codex2-pricing`. You own `spicebot/internal/strategy/pricing.go` (`priceStore`, `setPrice`, `priceMult`, `readZonePrice`, `hasRivalPricing`, `rivalZoneAvgPrice`) and a new file `spicebot/internal/learn/rivals.go`.

Read `AGENTS.md` fully first, then `.planning/competition-strategy-design.md` (Romanian, approved design). Work on your own branch from `spicebot-local`. Stay inside the files you own (AGENTS.md table). Hardcode nothing about the map: every number comes from live API data; new tunables go at the END of `Params` in `internal/params/params.go` with your prefix and a default that keeps current behaviour (feature off or identical). TDD: a test for every new pure function. Before each commit: `cd spicebot && go vet ./... && go test -race ./...`. Small commits, clear messages. Do not push unless your human says so. When done, write a short summary (what, flags added, tests, risks) at the end of your prompt file.

## Tasks, in order (each behind a `Prc*` param/flag)
1. **Damped price reaction (gap 4):** `priceMult` steps down on any rating drop. Ignore tiny wobbles, step smaller, and stop chasing down when rating is already high or near game end. Night1 tuning showed low PriceStep ranks better.
2. **Late-game undercut (gap 4):** scale the C-style undercut by the share of our customers that come from shared zones and by remaining game time, so we harvest the rating at the end instead of undercutting.
3. **Solo zones (design 3c):** the price term of rating only applies with 2+ sellers in a zone. Where we are alone in all our zones, price at the profit-max price without undercut.
4. **Rival sheet (design 3c level 2), `internal/learn/rivals.go`:** per rival team, from public data each tick (zone-stats ratings and owners, leaderboard cash/revenue, supplier usedCapacity changes): estimated price aggressiveness (rating trend vs ours in shared zones), heavy buyer (cash drop + capacity jump), stockouts. Pure functions + a struct with JSON tags, so Claude can save it between games (`--memory`). Use it in pricing: do not start a price war with a rival that undercuts but runs out of stock; wait.
5. Keep the shelf rule and the endgame price clear-down working.

Do not touch the auction profiler (`learn/profiler.go`, Claude's). If you need a field from it, read it.

## Git steps (exact)
```
git fetch origin
git checkout -b feat/codex2-pricing origin/spicebot-local   # or, if the branch exists: git checkout feat/codex2-pricing && git merge origin/spicebot-local
# ... work, test, commit ...
git push -u origin feat/codex2-pricing
```
Then open a pull request from `feat/codex2-pricing` into `spicebot-local` on GitHub. Claude reviews it before merge.
## Implementation handoff

The Codex 2 feature branch adds four independent, default-off JSON settings.

- `PrcDamped` ignores small relative rating moves, reduces the response step, and suppresses further inferred cuts at high ratings or near the end. Tune with `PrcNoiseRatio`, `PrcStepScale`, `PrcHighRatingRatio`, and `PrcLateFraction`.
- `PrcScaleUndercut` scales style C's competitive discount by its share of customers in contested zones and the remaining fraction of the game.
- `PrcSolo` uses the profit-price target when zone data confirms there is no rival. Shelf availability, rationing, and final clearance still determine the submitted price.
- `PrcRivalSheet` observes public ratings, leaderboard totals and supplier occupancy each tick. Pricing can wait out a previously aggressive rival showing a likely stockout. The JSON-ready `learn.RivalSheet.Teams` is available for the memory integration.

Rating changes mix pricing and fulfillment effects. Flat team-wide revenue can miss a stockout in one of several stores. Capacity changes are market-wide and do not identify a buyer. Signals are short-lived and require consecutive observations. Performance against competition bots still needs league testing.

Verification: go test ./..., go vet ./..., and go test -race ./... passed on Windows. The race run used a temporary LLVM-MinGW compiler.
