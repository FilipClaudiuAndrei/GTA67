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
