# clod-long | Claudiu

Uses the full eligible duration in quiet markets, subject to cash and endgame limits.

## Implementation

Uses priceStore in internal/strategy/pricing.go and orderStock in internal/strategy/supply.go. Tests live in pricing_adaptive_test.go and supply_strategy_test.go.

## Parameters

[params/clod-long.json](../params/clod-long.json) inherits the combo settings with these differences. Omitted keys use Go defaults.

| Flag | Type | Value | Effect |
|---|---|---|---|
| SupQuietDuration | ratio | 0 | Quiet duration fraction |

## Results

Three local 500-tick games, two copies per game. Each cell gives final net worth and server rank out of 20.

| Map | Copy 1 | Copy 2 |
|---|---:|---:|
| A | 227,002 (#3) | 194,211 (#5) |
| B | 258,196 (#3) | 92 (#10) |
| C | 270,593 (#10) | 231,715 (#11) |

## Local smoke test

From spicebot in WSL, run the following with the local server running. The smoke test uses the local map and a smaller roster.

```bash
TICKS=500 AUCTION_SEC=2 scripts/run-local-game.sh clod-long.json combo.json best.json naive
```

## Full comparison | 5 December 2026

Each map ran once on commit 8653f7c with two copies of each preset and two unmodified organizer playbots. Every game used 100,000 credits, 40 stores, 10 overlapping zones, 20 randomized seats, sequential 2-second auctions and 500 ticks at a requested 500 ms. Three isolated servers ran concurrently. Map C logged slow ticks. The real competition maps and timing may differ. No prior-game memory was loaded.

A, B and C used seeds 217?219, respectively. Total supplier capacities were 4,917, 2,239 and 3,555 units per tick. List prices ranged from 17?25, 22?26 and 11?17. Both reference bots connected but acquired zero stores in every match. Their unchanged cash is excluded from the strategy comparison. All 18 Spicebots got two stores each, leaving four unowned each time.

Scores are average final net worth across two copies per map. Overall averages use six entries per preset. Low counts finishes under 1,000.

| Preset | A | B | C | Overall | Mean rank | Low |
|---|---:|---:|---:|---:|---:|---:|
| two-phase | 554,650 | 156,092 | 457,378 | 389,373 | 4.7 | 1/6 |
| auction-v2 | 54 | 86 | 757,138 | 252,426 | 10.0 | 4/6 |
| combo | 78,026 | 139,814 | 431,946 | 216,596 | 9.3 | 2/6 |
| clod-pricing | 44 | 59 | 644,322 | 214,808 | 12.7 | 4/6 |
| clod-long | 210,606 | 129,144 | 251,154 | 196,968 | 7.0 | 1/6 |
| clod-supply | 98,650 | 110,424 | 175,652 | 128,242 | 9.7 | 2/6 |
| clod-shelf | 78,708 | 90,764 | 160,830 | 110,100 | 10.7 | 2/6 |
| best | 58 | 67 | 228,340 | 76,155 | 14.7 | 4/6 |
| clod-quiet | 80 | 55 | 32 | 56 | 15.7 | 6/6 |

## What to test next

1. Use two-phase as the baseline. It won A and B, but its second copy on B finished with 88. Equal-rating customer reach averaged 395 per two-phase seat versus 303 for combo. Store quality and auction timing confound the comparison. Repeat the same maps with rotated seats and longer auctions before changing production defaults.
2. Protect working capital. Across all variants 26 of 54 entries finished below 1,000. Combo logged 1,448 of 5,502 orders within 200 ms of the same store and supplier placing a previous order. The loop recalculates CashForStock on the remaining cash after each submission. Test one team-wide allowance per tick, allocate it across stores in proportion to forecast shortage, and reserve enough for a minimum refill. Both stores received orders in every smart seat. The logs cannot establish whether the second store was starved at a particular tick.
3. Keep queue access in the next trial. Both copies of clod-quiet collapsed on every map. Isolate the effect by toggling only SupRushPremium and preserving QueueOverbid. No contract-limit error appeared.
4. Compare longer contracts with combo on matched stores. Long had one low finish versus two for combo, with lower mean wealth. Strict shelf reservation had the lowest mean final rating (0.69). Test shorter inventory lookahead before enabling it.
5. Strengthen the control group. The reference bots acquired zero stores, so these games measure trading against Spicebots. Include more varied auction personas and confirm that the reference bots win stores in a separate control match.
