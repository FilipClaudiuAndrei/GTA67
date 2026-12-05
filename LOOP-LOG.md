# Spicebot experiment log

Branch `feat/claudiu-loop` starts at `b0f2f92` from `origin/spicebot-local`.

## Protocol

- Each batch uses `tools/tournament.py`, 10 games, 20 seats, Grand Basin 40 (`comp40.zip`), 500 ticks, 500 ms per tick, 2 seconds per auction round, and the runner's default lineup rotation. Five isolated local servers run in parallel. Each game starts with empty bot memory.
- The initial candidate is `anti-queue-reserve.json`. The branch has no `adaptive.json`, so the adaptive comparison uses `anti-queue-adapt.json`. In the first batch these two presets and `competition.json` have three seats each. `combo.json` has two. Sparring fills the other nine seats with two sharks, two snipers, one hoarder, one warrior, one naive Spicebot, and two organizer playbots. Subsequent comparisons put three copies of the previous candidate into sparring seats while retaining the other comparison presets.
- A collapse means final net worth below 1,000. Top-three rate uses the server's final rank across all 20 seats. Keep an improvement only if it lowers the mean rank against the previous candidate in the same batch and has no more collapses.
- Raw files are under `tools/results/loopN/`. This Windows run uses a local compatibility wrapper for executable paths and process startup. Store detail polling is disabled. Empty-stock observations come from bot logs and are samples of inventory, not counts of lost sales. Auction prices are inferred from the last successful bid before a logged win when available. Queued and stuck orders are separate log measures.

## Batch 1 | loop1 | Baseline

All 10 games finished with 200 seats and 500 ticks logged per game. Wall time was 19m 32s. Some servers ran slower than the requested 500 ms interval.

| Preset | Entries | Mean rank | Top 3 | Collapses | Mean score |
| --- | ---: | ---: | ---: | ---: | ---: |
| anti-queue-reserve | 30 | 5.57 | 12/30 | 0 | 1,256,118 |
| competition | 30 | 7.13 | 5/30 | 1 | 1,016,895 |
| shark | 20 | 7.55 | 6/20 | 4 | 1,167,539 |
| sniper | 20 | 8.75 | 6/20 | 4 | 942,321 |
| combo | 20 | 8.80 | 1/20 | 2 | 823,818 |
| hoarder | 10 | 11.30 | 0/10 | 0 | 365,682 |
| playbot | 20 | 12.00 | 0/20 | 0 | 100,000 |
| naive | 10 | 14.00 | 0/10 | 0 | 86,002 |
| warrior | 10 | 17.60 | 0/10 | 8 | 21,842 |
| anti-queue-adapt | 30 | 17.77 | 0/30 | 30 | 78 |

Among the four JSON presets, top-three finishers had empty inventory in 169 of 882 status samples (19%), versus 2,908 of 4,506 (65%) for the other finishers. Both groups had a median inferred winning bid of 5 and a median quoted selling price of 40, excluding the deliberate 1,000,000 pause price. The top-three bots averaged 1,283 logged submissions against 1,005 for the other presets, and 441 versus 333 instrumented stuck contracts. Stuck logging is conditional on `SupStuckMemory`, so those counts are influenced by preset choice. Zero submissions used the deliberate full-supplier queue path. That field does not say whether a normal submission got stuck afterward.

The starting candidate averaged rank 5.57 with no collapses. Keep it as the control. It sent 29,971 of its 44,791 orders (67%) for fewer than five units. The next batch tests `SupMinSplitFrac`, which defaults to zero. `clod-min-split.json` sets it to 0.1 so a split order must cover at least 10% of the store's initial replenishment need for that tick. A better supplier can fill that minimum, or the bot can leave the small remainder for a later tick. The focused test covers supplier selection and the small remainder. Both Go vet and race tests passed.

Decision pending for `clod-min-split`. Batch 2 pairs three copies against three copies of the previous candidate and retains the competition, adaptive and combo counts. The remaining six seats are shark, sniper, hoarder, naive and two playbots.

## Batch 2 | First attempt

The five games in the first wave exceeded the runner's 750-second timeout. The remaining five were cancelled to free the servers for a clean retry. The first restart attached to servers that were still shutting down and lost its connections. Exclude `tools/results/loop2/` and `tools/results/loop2-retry/` from comparisons.

The clean retry is `loop2-final`. Reproduce the comparison on Linux from the repository root with a prebuilt local game-server JAR.

```bash
python3 tools/tournament.py --run-id loop2-final --server http://127.0.0.1:18810 \
  --servers 4 --game-timeout 1800 --map-file tools/maps/comp40.zip \
  --seats 20 --games 10 --playing-ticks 500 --tick-ms 500 --auction-round-seconds 2 \
  --playbot-dir playbot --spicebot-args=--playing-ticks=500 --skip-store-detail \
  --server-jar game-server/target/retail-sim-0.0.1-SNAPSHOT.jar \
  --lineup 'spicebot:params=spicebot/params/clod-min-split.json,spicebot:params=spicebot/params/anti-queue-reserve.json,spicebot:params=spicebot/params/clod-min-split.json,spicebot:params=spicebot/params/anti-queue-reserve.json,spicebot:params=spicebot/params/clod-min-split.json,spicebot:params=spicebot/params/anti-queue-reserve.json,spicebot:params=spicebot/params/competition.json*3,spicebot:params=spicebot/params/anti-queue-adapt.json*3,spicebot:params=spicebot/params/combo.json*2,spicebot:persona=shark,spicebot:persona=sniper,spicebot:persona=hoarder,naive,playbot*2'
```

The baseline remains selected until there is a completed head-to-head batch.

## Batch 2 | loop2-final | Minimum split size

All 10 games finished with 200 seats and 500 ticks logged per game. Wall time was 24m 23s.

| Preset | Entries | Mean rank | Top 3 | Collapses | Mean score |
| --- | ---: | ---: | ---: | ---: | ---: |
| shark | 10 | 2.70 | 9/10 | 0 | 1,946,998 |
| sniper | 10 | 3.00 | 9/10 | 1 | 1,789,861 |
| competition | 30 | 6.97 | 2/30 | 0 | 865,210 |
| combo | 20 | 7.55 | 1/20 | 0 | 838,172 |
| anti-queue-reserve | 30 | 9.23 | 5/30 | 7 | 769,244 |
| clod-min-split | 30 | 11.73 | 3/30 | 13 | 428,467 |
| playbot | 20 | 11.80 | 0/20 | 0 | 100,000 |
| hoarder | 10 | 12.60 | 0/10 | 0 | 275,297 |
| naive | 10 | 13.80 | 0/10 | 0 | 86,833 |
| anti-queue-adapt | 30 | 17.80 | 1/30 | 29 | 84,274 |

**Dropped.** Minimum split size improved mean rank in three games and worsened it in seven. It reduced orders from 44,249 to 15,610 and instrumented stuck contracts from 26,507 to 10,015, but empty inventory samples rose from 44% to 46%, and six additional entries collapsed. The successful baseline remains `anti-queue-reserve.json`. The rejected code and preset are available in commit `0d6761a`.

Among JSON presets, top-three finishers logged fewer empty inventory samples (114/581, 20% versus 3,712/6,186, 60%). Median inferred auction spend per tracked win was 4 versus 5, and median quoted price was 39 versus 40. They averaged 340 instrumented stuck contracts against 353 for the others. Both candidates paid a median of 5 for their tracked wins. The submissions log showed no deliberate full-supplier queue orders in either group. Both original playbots acquired no stores in all games.

Next candidate `clod-short-contested.json` changes only `SupContestedDuration`, which defaults to zero. At 0.5 it halves the prepayment duration when the selected supplier is already contested, rounding up and respecting the three-tick minimum. The candidate tests whether reducing the size of each cash commitment preserves supply access more effectively than filtering out small orders. This can also give up useful secured capacity sooner. The paired test uses the same lineup as above with the new candidate in the three experimental seats.

## Batch 3 | loop3 | Shorter contested contracts

All 10 games finished with 200 seats and 500 ticks logged per game. Wall time was 21m 11s on five servers with a 1,800-second timeout per game.

| Preset | Entries | Mean rank | Top 3 | Collapses | Mean score |
| --- | ---: | ---: | ---: | ---: | ---: |
| sniper | 10 | 3.50 | 7/10 | 0 | 1,601,539 |
| shark | 10 | 4.30 | 6/10 | 0 | 1,556,749 |
| competition | 30 | 7.80 | 3/30 | 0 | 782,363 |
| combo | 20 | 8.20 | 1/20 | 0 | 771,456 |
| clod-short-contested | 30 | 8.23 | 6/30 | 5 | 876,016 |
| anti-queue-reserve | 30 | 9.63 | 5/30 | 10 | 796,230 |
| hoarder | 10 | 12.80 | 1/10 | 0 | 263,654 |
| playbot | 20 | 13.30 | 0/20 | 0 | 97,006 |
| naive | 10 | 15.00 | 0/10 | 0 | 85,262 |
| anti-queue-adapt | 30 | 17.53 | 1/30 | 29 | 124,178 |

**Kept as the experiment candidate.** Shorter contested contracts improved mean rank in seven games and worsened it in three. The new candidate improved mean rank by 1.40 and halved collapses relative to the old candidate. The competition preset had a better mean rank and zero collapses in this batch.

Median duration fell from 50 to 25 ticks, and median upfront cost fell from 1,380 to 1,100 credits. The candidate submitted more orders (47,559 versus 40,167) and logged more stuck orders (27,946 versus 24,713). The logged stuck count as a share of submissions fell from 62% to 59%. Empty inventory samples fell from 50% to 44%. The candidates paid a median of 5 credits per tracked auction win and quoted median selling prices of 38 and 40, respectively. Neither logged deliberate full-supplier queue submissions.

Among JSON presets, top-three entries showed empty inventory in 385/781 status samples (49%) versus 3,827/6,067 (63%). Their median winning bid proxy was 5 credits in both groups, and their median quoted selling price was 40 versus 39. They logged more stuck orders per entry (532 versus 456), with instrumentation varying by preset.

The focused unit test, `go vet ./...`, and `go test -race ./...` passed. The loop stopped before Batch 4 as requested. Next idea for a future run is to compare `SupContestedDuration: 0.75` against the kept 0.5 preset under the same lineup. A smaller reduction may retain supplier capacity longer while preserving some cash.

## Batch 4 | loop4 | Longer contested contracts

Ten games completed with 200 seats. The same lineup as Batch 3 compared three copies of each supply preset. The only parameter changed was SupContestedDuration, from 0.50 to 0.75.

| Preset | Entries | Mean rank | Top 3 | Collapses | Mean score |
| --- | ---: | ---: | ---: | ---: | ---: |
| sniper | 10 | 2.60 | 8 | 0 | 1,578,277 |
| shark | 10 | 3.80 | 6 | 0 | 1,444,067 |
| clod-contested-075 | 30 | 7.73 | 6 | 6 | 878,315 |
| competition | 30 | 8.30 | 2 | 2 | 757,537 |
| combo | 20 | 9.80 | 1 | 3 | 725,372 |
| clod-short-contested | 30 | 9.87 | 5 | 6 | 666,696 |
| hoarder | 10 | 10.80 | 1 | 0 | 508,339 |
| playbot | 20 | 13.05 | 0 | 0 | 99,352 |
| naive | 10 | 15.00 | 0 | 0 | 85,092 |
| anti-queue-adapt | 30 | 17.70 | 1 | 29 | 71,198 |

**Keep 0.75 for the championship.** Mean rank improved in seven games, tied in one and worsened in two. Median logged contract duration rose from 25 to 38 ticks. Logged submissions fell from 56,040 to 43,730, and stuck counts fell from 35,463 to 26,366. Empty inventory fell from 587/1,462 snapshots to 548/1,458. Both presets had a median inferred winning bid of 5. Median quoted price rose from 39 to 40. Equal collapse counts leave reliability open.

In Batch 3, the five collapsed entries of the 0.50 preset had median cash of 20,189 at tick 200 against 332,582 in the 25 surviving entries. Their median logged stuck orders were 1,012 against 752. Compare Anca's later queue cancellation with the selected duration before attempting a more aggressive change. Treat the two changes as independent hypotheses.

Go vet and race tests passed. The 0.75 preset uses the existing Go implementation. Original Batch 4 results are under tools/results/loop4.
