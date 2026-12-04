# Handoff: overnight tuning of spicebot

## Goal
Find the best spicebot settings overnight. Morning report at about 7 AM Bucharest with the best settings and the exact competition command.

## Plan (times Bucharest, UTC+2)
1. **22:00–02:00 random search.** 200-tick games, 5 s auction rounds, against sparring bots (naive + personas).
2. **02:00–06:00 league.** Top champions play each other. 4 of 5 challengers are tweaks of a champion (1–3 fields changed by ±10–20%), 1 of 5 is random.
3. **06:00 final check.** Top 3 at 500 ticks with 10 s rounds.
4. **Morning.** Report (best params, results per mix, league table, competition command). Copy results into the user's repo (laptop must be open). Commit locally, no push.

## Where it runs
The cloud container of the original thread (4 CPUs, 15 GB, so 2 servers, roughly 250–300 games). Its files are lost if that session ends, so a new thread may have to set this up again:
- server jar: build `game-server` with `mvn -q package -DskipTests`, use `target/retail-sim-0.0.1-SNAPSHOT.jar`.
- a folder with `tools/`, plus `spicebot`, `playbot-fixed` and `game-server` next to it.
- The container clock is **UTC**, and tune.py reads HH:MM in local time. So 02:00 Bucharest = `00:00`, 06:00 = `04:00`.

## Command
```
python3 tools/tune.py --space tools/space.json --run-id night1 \
  --ticks 200 --auction-sec 5 --final-ticks 500 --final-auction-sec 10 --final-games 3 \
  --servers 2 --server-jar <jar> --league-at 00:00 --until 04:00
```
- Run in 2-hour background chunks. Rerun the same command with the same `--run-id` to resume.
- Do NOT pass `--memory` during tuning (known bug: merged profiles keep "unknown" labels).
- The game server has died on its own once. tune.py checks /health; check it after each chunk.

## Done when
- `out/night1/best.json` and `report.md` exist, the final check covered the top 3, and Ancusi got the report with the competition command.

## Open questions and risks
- The runner has not had a cloud dry run yet (the user skipped it to save time). The first chunk is the test, so check its output after about 10 minutes.
- Will organizers turn rival price visibility on? If yes, add real-price reading (small change in the price reader).
- Only the Default map is tested. The other maps are parked.
- Deferred minor bugs: data race on s.world/s.balance; MeanJump inflated; no range checks in params.Load (PriceAtCost could slip into a params file).
