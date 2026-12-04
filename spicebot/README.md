# spicebot

Our Spice Rush bot, built on the playbot (with the auction fix from playbot-fixed).
Nothing about the map is hardcoded: stores, zones, suppliers, prices, auction
settings and the contract-length limit are read from the API at runtime.

## Strategies (`--strategy`)

- `A` blue chip: pays up for the stores with the most customers.
- `B` monopolist: bids cheap early, more later, extra for zones where it would be the only seller.
- `C` rating climber (default): balanced bidding, undercuts slightly in shared zones.
- `naive`: the original reference bot, for sparring.

## Run against a server

    go build -o bin/spicebot ./cmd/bot
    bin/spicebot --server http://localhost:8080 --api-key <TEAM_KEY> --strategy C

If the organizers announce the game length, pass `--playing-ticks N`.
Otherwise the bot estimates it from the contract-duration limit.
`go run ./cmd/bot -h` lists every flag.

## Local test games (WSL, with the game server running locally)

    scripts/run-local-game.sh A B C                  # 3 of ours + 5 naive, 200 ticks
    TICKS=100 scripts/run-local-game.sh C C naive    # shorter game
    TICKS=500 LABEL=full scripts/run-local-game.sh A B C

Ticks cannot be faster than 500 ms (server limit), so make games shorter with `TICKS`.
Rough duration: number of stores x `AUCTION_SEC` for the auction, plus `TICKS` x 0.5 s.
Logs and the leaderboard land in `logs/<LABEL>/`.
