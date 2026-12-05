# clod-quiet | Claudiu

Offers supplier list price and skips full suppliers. This changes both queue participation and premium spending.

## Implementation

Uses priceStore in internal/strategy/pricing.go and orderStock in internal/strategy/supply.go. Tests live in pricing_adaptive_test.go and supply_strategy_test.go.

## Parameters

[params/clod-quiet.json](../params/clod-quiet.json) inherits the combo settings with these differences. Omitted keys use Go defaults.

| Flag | Type | Value | Effect |
|---|---|---|---|
| QueueOverbid | ratio | 0 | Overbid when full |
| SupRushPremium | ratio | 0 | Offer premium during rushes |

## Results

Three local 500-tick games, two copies per game. Each cell gives final net worth and server rank out of 20.

| Map | Copy 1 | Copy 2 |
|---|---:|---:|
| A | 84 (#10) | 77 (#11) |
| B | 60 (#14) | 50 (#20) |
| C | 37 (#19) | 26 (#20) |

## Local smoke test

From spicebot in WSL, run the following with the local server running. The smoke test uses the local map and a smaller roster.

```bash
TICKS=500 AUCTION_SEC=2 scripts/run-local-game.sh clod-quiet.json combo.json best.json naive
```
