# Spice Rush: what we know for the competition (2026-12-05 11:25)

## Confirmed by Ancusi
- 20 teams, 40 outposts (stores) per map.
- Starting cash: 100,000.
- 3 games, each on a different map; ~500 ticks, ~20 min each; SEQUENTIAL auction (one store per round).
- Opponents are real bots written by other teams.

## From the server code (organizers' repo github.com/lmarsanu/SpiceRush)
- Default auctionMaxStoresPerTeam = 2 → 20 x 2 = 40 = exactly the store count (if the organizers keep it). NOT confirmed.
- Score = cash + inventory (at cheapest supplier price) + contract refunds. Stores are worth 0 at the end, so auction money is pure cost.
- Contracts are paid up front; first delivery at t+2. Supplier capacity is shared by all teams; queued contracts activate by highest offeredPrice.
- Customers split by store rating within each zone. Rating = fulfilment term (target 0.8) + price vs zone average (only with 2+ sellers).
- /game/state gives zones[].storeIds (which stores serve each zone).

## Verified live on local game-server (2026-12-05, Antigravity)
- **`GET /leaderboard` during AUCTION (with a normal team API key): YES** — returns `HTTP 200` with every participating team's live `balance` (and `score` = `balance`), updated immediately as soon as each auction round closes (verified: after Team Alpha won round 1 for 7,500, Team Beta's key immediately read `Team Alpha: balance=92500` and `100000` for the other 7 teams while still in `AUCTION`).
- **`GET /game/state` during AUCTION: YES** — returns `auctionSettings.maxStoresPerTeam` (`2`), along with `startingBalance`, `roundDurationSeconds`, `pollIntervalMs`, `bidCooldownMs`, `minBid`, and `maxBid`.
- *Note for local testing:* rebuild `game-server/target/retail-sim-0.0.1-SNAPSHOT.jar` (`mvn -q -DskipTests package`) after merging `organizers/main` so the JAR includes `zones[].storeIds`.

## Our bot today (spicebot, branch spicebot-local, pushed to team fork)
- Strategy C + params/best.json (tuned on 8 teams / 24 stores, Default map only).
- Local test (200 ticks, 8 teams): ~880k from 100k start; shark persona 1.36M.
- Tuning gains are small; store luck dominates; auction timing is the strongest lever.

## Open questions
- Does the 2-stores cap stay? Auction round length? Bid cooldown?
- Are rival prices visible? Do demand settings (d, k) change?

## Ideas on the table
1. "Patience bid": pay big only for top stores, take the rest cheap late (cap 2 x 20 teams = 40 stores).
2. Pay the premium over the expected leftover store, never more; always keep cash for the first stock.
3. Auction timing (event-driven, last shot before the deadline).
4. Marginal store value (monopoly bonus, avoid self-cannibalisation).
5. Lock cheap suppliers early (offer above list).
6. 20-team / 40-store local tests; random map generator; realistic opponent bots.
7. Analyse night1 logs: profit per store vs zone population and rivals → how much a top store is worth.
