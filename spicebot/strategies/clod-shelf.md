# clod-shelf | Claudiu

Reserves room for every possible outstanding delivery even if sales stop.

## Implementation

Uses priceStore in internal/strategy/pricing.go and orderStock in internal/strategy/supply.go. Tests live in pricing_adaptive_test.go and supply_strategy_test.go.

## Parameters

[params/clod-shelf.json](../params/clod-shelf.json) inherits the combo settings with these differences. Omitted keys use Go defaults.

| Flag | Type | Value | Effect |
|---|---|---|---|
| SupProtectShelf | bool | true | Reserve shelf space |

## Results

Three local 500-tick games, two copies per game. Each cell gives final net worth and server rank out of 20.

| Map | Copy 1 | Copy 2 |
|---|---:|---:|
| A | 157,340 (#6) | 77 (#11) |
| B | 181,469 (#5) | 58 (#17) |
| C | 185,435 (#12) | 136,224 (#13) |

## Local smoke test

From spicebot in WSL, run the following with the local server running. The smoke test uses the local map and a smaller roster.

```bash
TICKS=500 AUCTION_SEC=2 scripts/run-local-game.sh clod-shelf.json combo.json best.json naive
```
