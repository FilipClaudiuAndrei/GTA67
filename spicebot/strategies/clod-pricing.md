# clod-pricing | Claudiu

Pairs auction v2 with adaptive pricing and the original supply logic.

## Implementation

Uses priceStore in internal/strategy/pricing.go and orderStock in internal/strategy/supply.go. Tests live in pricing_adaptive_test.go and supply_strategy_test.go.

## Parameters

[params/clod-pricing.json](../params/clod-pricing.json) inherits the combo settings with these differences. Omitted keys use Go defaults.

| Flag | Type | Value | Effect |
|---|---|---|---|
| SupCreditCancelled | bool | default (off) | Capacity credit after cancellation |
| SupSplitOrders | bool | default (off) | Partial supplier orders |
| SupContractBudget | ratio | default (off) | Contract budget fraction |
| SupRushThreshold | ratio | default (off) | Utilization jump threshold |
| SupRushPremium | ratio | default (off) | Offer premium during rushes |
| SupQuietDuration | ratio | default (off) | Quiet duration fraction |
| SupProtectShelf | bool | default (off) | Reserve shelf space |

## Results

Three local 500-tick games, two copies per game. Each cell gives final net worth and server rank out of 20.

| Map | Copy 1 | Copy 2 |
|---|---:|---:|
| A | 46 (#18) | 42 (#19) |
| B | 67 (#13) | 51 (#19) |
| C | 848,749 (#1) | 439,896 (#6) |

## Local smoke test

From spicebot in WSL, run the following with the local server running. The smoke test uses the local map and a smaller roster.

```bash
TICKS=500 AUCTION_SEC=2 scripts/run-local-game.sh clod-pricing.json combo.json best.json naive
```
