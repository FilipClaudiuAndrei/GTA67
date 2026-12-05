#!/usr/bin/env python3
"""Unit tests for tools/tournament.py and tools/tune.py (Python stdlib only)."""

from __future__ import annotations

import json
import random
import tempfile
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tournament  # noqa: E402
import tune  # noqa: E402
import championship  # noqa: E402


class TestChampionshipResume(unittest.TestCase):
    def test_completed_games_survive_an_interrupted_attempt(self) -> None:
        import csv

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for attempt, records in (
                ("pricing", [(1, 20, 500), (2, 19, 500), (3, 20, 499)]),
                ("pricing-retry-001", [(2, 20, 500)]),
                ("auction", [(4, 20, 500)]),
            ):
                folder = root / attempt
                folder.mkdir()
                with (folder / "scores.csv").open("w", newline="", encoding="utf-8") as file:
                    writer = csv.writer(file)
                    writer.writerow(["game_index", "seat_index", "ticks_logged"])
                    for game, seats, ticks in records:
                        writer.writerows((game, seat, ticks) for seat in range(seats))
            self.assertEqual(set(championship.saved_matches(root, "pricing", 7)), {1, 2})


class TestTournamentLineupAndHelpers(unittest.TestCase):
    def test_external_finalists_use_their_own_binary_and_preset(self) -> None:
        binaries = [Path("ours.exe"), Path("anca.exe")]
        specs = {
            f"@{label}": tournament.BotSpec(
                "spicebot", "C", label, params_path=f"{label}.json", executable=binary,
            )
            for label, binary in zip(("claudiu", "anca"), binaries)
        }
        lineup = tournament.parse_lineup("@claudiu,playbot,@anca", 3, external=specs)
        for index, binary in zip((0, 2), binaries):
            spec = lineup[index]
            command = tournament.build_bot_command(
                seat=tournament.SeatAssignment(index, index, "test", "key", spec),
                server_url="http://127.0.0.1:8080",
                playbot_bin=None, spicebot_bin=Path("sparring.exe"),
                playbot_extra=[], spicebot_extra=[], default_playbot_dur=50,
                spicebot_caps=tournament.SpicebotCapabilities(),
            )
            self.assertEqual(command[0], str(binary))
            self.assertEqual(command[-2:], ["--params", f"{spec.label}.json"])

    def test_parse_lineup_all_token_forms(self) -> None:
        lineup_str = (
            "spicebot:C,"
            "spicebot:persona=shark,"
            "spicebot:persona=sniper,"
            "spicebot:persona=hoarder,"
            "spicebot:persona=warrior,"
            "spicebot:params=/tmp/cand1.json,"
            "playbot,"
            "playbot-fixed"
        )
        specs = tournament.parse_lineup(lineup_str)
        self.assertEqual(len(specs), 8)

        self.assertEqual(specs[0].bot_type, "spicebot")
        self.assertEqual(specs[0].strategy, "C")
        self.assertEqual(specs[0].persona, "")
        self.assertEqual(specs[0].params_path, "")

        self.assertEqual(specs[1].bot_type, "spicebot")
        self.assertEqual(specs[1].persona, "shark")
        self.assertEqual(specs[2].persona, "sniper")
        self.assertEqual(specs[3].persona, "hoarder")
        self.assertEqual(specs[4].persona, "warrior")

        self.assertEqual(specs[5].bot_type, "spicebot")
        self.assertEqual(specs[5].params_path, "/tmp/cand1.json")

        self.assertEqual(specs[6].bot_type, "playbot")
        self.assertEqual(specs[7].bot_type, "playbot")

    def test_extract_params_hash_from_log(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "bot.log"
            log_path.write_text(
                'time=2026-12-04T18:00:00Z level=INFO msg="starting spicebot"\n'
                'time=2026-12-04T18:00:00Z level=INFO msg=params persona=shark hash=a1b2c3d4\n',
                encoding="utf-8",
            )
            self.assertEqual(tournament.extract_params_hash(log_path), "a1b2c3d4")

    def test_build_server_urls(self) -> None:
        urls = tournament.build_server_urls("http://localhost:8080", 4)
        self.assertEqual(
            urls,
            [
                "http://localhost:8080",
                "http://localhost:8081",
                "http://localhost:8082",
                "http://localhost:8083",
            ],
        )

    def test_build_spicebot_cmd_with_persona_and_params(self) -> None:
        caps = tournament.SpicebotCapabilities(has_persona=True, has_params=True)
        seat = tournament.SeatAssignment(
            seat_index=0,
            team_id=1,
            team_name="Team Alpha",
            api_key="alpha-key",
            spec=tournament.BotSpec(
                bot_type="spicebot",
                strategy="C",
                label="spicebot:persona=shark",
                persona="shark",
                params_path="/tmp/p.json",
            ),
        )
        cmd = tournament.build_bot_command(
            seat=seat,
            server_url="http://localhost:8081",
            playbot_bin=None,
            spicebot_bin=Path("/tmp/spicebot"),
            playbot_extra=[],
            spicebot_extra=[],
            default_playbot_dur=20,
            spicebot_caps=caps,
        )
        self.assertIn("--persona", cmd)
        self.assertIn("shark", cmd)
        self.assertIn("--params", cmd)
        self.assertIn("/tmp/p.json", cmd)
        self.assertIn("http://localhost:8081", cmd)

    def test_load_map_zip_bytes_and_multipart_upload(self) -> None:
        import zipfile

        maps_dir = Path(__file__).resolve().parent / "maps"
        zips = sorted(maps_dir.glob("*.zip"))
        self.assertGreaterEqual(len(zips), 3, "Expected at least 3 test map zips in tools/maps/")

        required = {"map.yaml", "stores.yaml", "zones.yaml", "suppliers.yaml"}
        for zp in zips:
            raw, map_name = tournament.load_map_zip_bytes(zp)
            self.assertTrue(map_name)
            with zipfile.ZipFile(zp, "r") as zf:
                names = set(zf.namelist())
                self.assertTrue(required.issubset(names), f"{zp.name} missing {required - names}")

        body, content_type = tournament.encode_multipart_file("file", "test.zip", b"PK\x03\x04fake")
        self.assertIn("multipart/form-data; boundary=", content_type)
        self.assertIn(b'name="file"; filename="test.zip"', body)
        self.assertIn(b"PK\x03\x04fake", body)

    def test_comp40_map_structure(self) -> None:
        import re
        import zipfile

        comp40 = Path(__file__).resolve().parent / "maps" / "comp40.zip"
        self.assertTrue(comp40.is_file(), "comp40.zip must exist in tools/maps/")
        with zipfile.ZipFile(comp40, "r") as zf:
            stores_y = zf.read("stores.yaml").decode("utf-8")
            zones_y = zf.read("zones.yaml").decode("utf-8")
            sups_y = zf.read("suppliers.yaml").decode("utf-8")

        store_names = re.findall(r"^\s*-\s*name:\s*(.+?)\s*$", stores_y, flags=re.MULTILINE)
        shelves = [int(x) for x in re.findall(r"^\s*shelfCapacity:\s*(\d+)\s*$", stores_y, flags=re.MULTILINE)]
        self.assertEqual(len(store_names), 40)
        self.assertEqual(len(set(store_names)), 40)
        self.assertGreater(max(shelves) - min(shelves), 300)

        # Verify every zone store exists and several stores sit in 2+ zones
        zone_pops = [int(x) for x in re.findall(r"^\s*population:\s*(\d+)\s*$", zones_y, flags=re.MULTILINE)]
        self.assertGreaterEqual(len(zone_pops), 10)
        self.assertGreater(max(zone_pops) - min(zone_pops), 400)
        memberships: dict[str, int] = {s: 0 for s in store_names}
        for line in zones_y.splitlines():
            m = re.match(r"^\s{6}-\s+(.+?)\s*$", line)
            if m:
                sname = m.group(1)
                self.assertIn(sname, memberships, f"unknown store in zones.yaml: {sname}")
                memberships[sname] += 1
        self.assertTrue(all(v >= 1 for v in memberships.values()), "every store must belong to >=1 zone")
        dual_count = sum(1 for v in memberships.values() if v >= 2)
        self.assertGreaterEqual(dual_count, 5)

        prices = [int(x) for x in re.findall(r"^\s*pricePerUnit:\s*(\d+)\s*$", sups_y, flags=re.MULTILINE)]
        caps = [int(x) for x in re.findall(r"^\s*capacityPerTick:\s*(\d+)\s*$", sups_y, flags=re.MULTILINE)]
        self.assertGreaterEqual(len(prices), 6)
        self.assertGreater(max(prices) - min(prices), 8)
        self.assertGreater(max(caps) - min(caps), 300)

    def test_parse_lineup_20_seats_and_repeat_syntax(self) -> None:
        lineup_str = (
            "spicebot:params=/tmp/best.json,"
            "spicebot:C*4,"
            "spicebot:persona=shark*3,"
            "spicebot:persona=sniper*3,"
            "spicebot:persona=hoarder*2,"
            "spicebot:persona=warrior*2,"
            "naive*2,"
            "playbot*3"
        )
        specs = tournament.parse_lineup(lineup_str, expected_seats=20)
        self.assertEqual(len(specs), 20)
        self.assertEqual(specs[0].params_path, "/tmp/best.json")
        self.assertEqual(sum(1 for s in specs if s.label == "spicebot:C"), 4)
        self.assertEqual(sum(1 for s in specs if s.persona == "shark"), 3)
        self.assertEqual(sum(1 for s in specs if s.persona == "sniper"), 3)
        self.assertEqual(sum(1 for s in specs if s.persona == "hoarder"), 2)
        self.assertEqual(sum(1 for s in specs if s.persona == "warrior"), 2)
        self.assertEqual(sum(1 for s in specs if s.bot_type == "spicebot" and s.strategy == "naive"), 2)
        self.assertEqual(sum(1 for s in specs if s.bot_type == "playbot"), 3)

    def test_ensure_teams_creates_extra_houses_up_to_20(self) -> None:
        class FakeApi:
            base_url = "http://localhost:9999"
            port = 9999

            def __init__(self) -> None:
                self.teams = [
                    {"id": i + 1, "name": name}
                    for i, (name, _) in enumerate(tournament.README_TEAMS)
                ]
                self.teams.append({"id": 99, "name": "Spectator"})
                self.created_batches: list[list[str]] = []

            def request(self, method: str, path: str, *, body=None, admin: bool = False, api_key=None, timeout=15.0):
                if method == "GET" and path == "/admin/teams":
                    return 200, list(self.teams)
                if method == "POST" and path == "/admin/teams/named-bulk":
                    names = list(body["names"])
                    self.created_batches.append(names)
                    out = []
                    for nm in names:
                        tid = 100 + len(self.teams)
                        self.teams.append({"id": tid, "name": nm})
                        out.append({"id": tid, "name": nm, "apiKey": f"key-{nm}"})
                    return 201, out
                raise AssertionError(f"unexpected {method} {path}")

        api = FakeApi()
        with tempfile.TemporaryDirectory() as td:
            resolved = tournament.ensure_teams(api, 20, key_cache_path=Path(td) / "keys.json")
            self.assertEqual(len(resolved), 20)
            self.assertEqual(len(api.created_batches), 1)
            self.assertEqual(len(api.created_batches[0]), 12)
            # Every team has a unique id, name, and non-empty api key
            self.assertEqual(len({t[0] for t in resolved}), 20)
            self.assertEqual(len({t[1] for t in resolved}), 20)
            self.assertTrue(all(t[2] for t in resolved))

    def test_seat_memory_path_and_cmd_flag(self) -> None:
        caps = tournament.SpicebotCapabilities(has_persona=True, has_params=True, has_memory=True)
        mem_dir = Path("/tmp/mem_test_run")

        spec_c = tournament.parse_bot_token("spicebot:params=spicebot/params/two-phase.json")
        spec_naive = tournament.parse_bot_token("naive")
        spec_playbot = tournament.parse_bot_token("playbot")

        self.assertEqual(tournament.seat_memory_path(None, 0, spec_c), "")
        self.assertEqual(tournament.seat_memory_path(mem_dir, 0, spec_c), str(mem_dir / "seat_00.json"))
        self.assertEqual(tournament.seat_memory_path(mem_dir, 3, spec_c), str(mem_dir / "seat_03.json"))
        self.assertEqual(tournament.seat_memory_path(mem_dir, 1, spec_naive), "")
        self.assertEqual(tournament.seat_memory_path(mem_dir, 2, spec_playbot), "")

        seat0 = tournament.SeatAssignment(
            seat_index=0,
            team_id=1,
            team_name="Team Alpha",
            api_key="k0",
            spec=spec_c,
            memory_path=tournament.seat_memory_path(mem_dir, 0, spec_c),
        )
        seat1 = tournament.SeatAssignment(
            seat_index=1,
            team_id=2,
            team_name="Team Beta",
            api_key="k1",
            spec=spec_c,
            memory_path=tournament.seat_memory_path(mem_dir, 1, spec_c),
        )
        cmd0 = tournament.build_bot_command(
            seat=seat0,
            server_url="http://localhost:8080",
            playbot_bin=None,
            spicebot_bin=Path("/tmp/spicebot"),
            playbot_extra=[],
            spicebot_extra=[],
            default_playbot_dur=20,
            spicebot_caps=caps,
        )
        cmd1 = tournament.build_bot_command(
            seat=seat1,
            server_url="http://localhost:8080",
            playbot_bin=None,
            spicebot_bin=Path("/tmp/spicebot"),
            playbot_extra=[],
            spicebot_extra=[],
            default_playbot_dur=20,
            spicebot_caps=caps,
        )
        self.assertIn("--memory", cmd0)
        self.assertIn(str(mem_dir / "seat_00.json"), cmd0)
        self.assertIn("--memory", cmd1)
        self.assertIn(str(mem_dir / "seat_01.json"), cmd1)
        self.assertNotEqual(cmd0[cmd0.index("--memory") + 1], cmd1[cmd1.index("--memory") + 1])

        # Explicit --memory in spicebot_extra should not be duplicated
        cmd_override = tournament.build_bot_command(
            seat=seat0,
            server_url="http://localhost:8080",
            playbot_bin=None,
            spicebot_bin=Path("/tmp/spicebot"),
            playbot_extra=[],
            spicebot_extra=["--memory", "/tmp/custom.json"],
            default_playbot_dur=20,
            spicebot_caps=caps,
        )
        self.assertEqual(cmd_override.count("--memory"), 1)
        self.assertIn("/tmp/custom.json", cmd_override)

    def test_preset_league2_has_20_seats_and_all_contenders(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        specs = tournament.preset_league2(repo_root)
        self.assertEqual(len(specs), 20)
        labels = [s.label for s in specs]
        for fname in ("best.json", "auction-v2.json", "combo.json", "two-phase.json", "clod-supply.json"):
            self.assertEqual(labels.count(f"spicebot:params={fname}"), 2, f"expected 2 copies of {fname}")
        for s in specs:
            if s.params_path:
                self.assertTrue(Path(s.params_path).is_file(), f"missing params file: {s.params_path}")
        for req in (
            "spicebot:persona=shark",
            "spicebot:persona=sniper",
            "spicebot:persona=hoarder",
            "spicebot:persona=warrior",
            "spicebot:naive",
            "playbot-fixed",
        ):
            self.assertIn(req, labels)

    def test_build_game_schedule_rotate_and_no_rotate(self) -> None:
        base = tournament.parse_lineup("spicebot:C,spicebot:persona=shark,naive,playbot")
        rot = tournament.build_game_schedule([("m", base)], games=3, rotate=True)
        fixed = tournament.build_game_schedule([("m", base)], games=3, rotate=False)
        self.assertEqual(len(rot), 3)
        self.assertEqual(len(fixed), 3)
        self.assertNotEqual([s.label for s in rot[0][2]], [s.label for s in rot[1][2]])
        for _, _, lineup in fixed:
            self.assertEqual([s.label for s in lineup], [s.label for s in base])


class TestTuneLogic(unittest.TestCase):
    def setUp(self) -> None:
        self.space = {
            "BidStep": {"min": 0.02, "max": 0.30, "default": 0.10, "type": "float"},
            "Undercut": {"min": 0.00, "max": 0.15, "default": 0.05, "type": "float"},
            "ValueCap": {"min": 0.20, "max": 1.00, "default": 0.50, "type": "float"},
            "CashForStock": {"min": 0.25, "max": 0.90, "default": 0.60, "type": "float"},
        }

    def test_sample_and_mutate_bounds(self) -> None:
        rng = random.Random(123)
        base = tune.default_params(self.space)
        for _ in range(50):
            cand = tune.sample_random_params(self.space, rng)
            for k, spec in self.space.items():
                self.assertGreaterEqual(cand[k], spec["min"])
                self.assertLessEqual(cand[k], spec["max"])

        changed_counts = []
        for _ in range(50):
            mut = tune.mutate_params(base, self.space, rng)
            changed = 0
            for k, spec in self.space.items():
                self.assertGreaterEqual(mut[k], spec["min"])
                self.assertLessEqual(mut[k], spec["max"])
                if abs(mut[k] - base[k]) > 1e-12:
                    changed += 1
                    span = spec["max"] - spec["min"]
                    delta = abs(mut[k] - base[k])
                    self.assertLessEqual(delta, 0.20 * span + 1e-9)
            self.assertGreaterEqual(changed, 1)
            self.assertLessEqual(changed, 3)
            changed_counts.append(changed)
        self.assertTrue(any(c >= 2 for c in changed_counts))

    def test_objective_rank_then_score(self) -> None:
        # Lower mean_rank wins; tie broken by higher mean_score
        k1 = tune.objective_key(mean_rank=2.0, mean_score=100000.0, dnq_rate=0.0)
        k2 = tune.objective_key(mean_rank=2.0, mean_score=120000.0, dnq_rate=0.0)
        k3 = tune.objective_key(mean_rank=1.5, mean_score=90000.0, dnq_rate=0.0)
        self.assertLess(k2, k1)
        self.assertLess(k3, k2)

    def test_fake_quadratic_tuner_phase1_phase2_and_resume(self) -> None:
        # Optimum at BidStep=0.20, Undercut=0.10, ValueCap=0.70, CashForStock=0.50
        optimum = {"BidStep": 0.20, "Undercut": 0.10, "ValueCap": 0.70, "CashForStock": 0.50}

        def score_of(params: dict[str, float]) -> int:
            loss = sum(((params[k] - optimum[k]) / (self.space[k]["max"] - self.space[k]["min"])) ** 2 for k in optimum)
            return int(round(200000 - 100000 * loss))

        eval_calls: list[str] = []

        def fake_runner(job: tune.GameJob) -> list[dict]:
            eval_calls.append(job.work_key)
            # Compute deterministic scores for each seat in lineup
            seat_scores = []
            for idx, seat in enumerate(job.seat_specs):
                if seat.params_dict is not None:
                    sc = score_of(seat.params_dict)
                else:
                    sc = 150000 - idx * 500
                seat_scores.append((idx, seat, sc))
            seat_scores.sort(key=lambda x: -x[2])
            out = []
            for rank, (idx, seat, sc) in enumerate(seat_scores, start=1):
                out.append(
                    {
                        "seat_index": idx,
                        "candidate_id": seat.candidate_id,
                        "bot_label": seat.label,
                        "rank": rank,
                        "score": sc,
                        "classification": "",
                    }
                )
            return out

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "run1"
            space_path = Path(td) / "space.json"
            space_path.write_text(json.dumps(self.space), encoding="utf-8")

            # First run: Phase 1 (3 candidates x 4 mixes = 12 games) + Phase 2 (2 challengers x 2 games = 4 games) + final
            res1 = tune.run_tuning(
                space=self.space,
                out_dir=out_dir,
                phase1_budget_games=12,
                total_budget_games=16,
                final_games_per_champ=2,
                seed=7,
                game_runner=fake_runner,
                max_workers=1,
            )
            self.assertTrue((out_dir / "best.json").is_file())
            self.assertTrue((out_dir / "report.md").is_file())
            self.assertTrue((out_dir / "results.jsonl").is_file())
            self.assertEqual(len(res1["league"]), 3)

            calls_after_run1 = len(eval_calls)
            self.assertGreaterEqual(calls_after_run1, 16)

            # Resume same out_dir with same budget -> 0 new game evaluations and IDENTICAL league!
            res2 = tune.run_tuning(
                space=self.space,
                out_dir=out_dir,
                phase1_budget_games=12,
                total_budget_games=16,
                final_games_per_champ=2,
                seed=7,
                game_runner=fake_runner,
                max_workers=1,
            )
            self.assertEqual(len(eval_calls), calls_after_run1)
            self.assertEqual(res2["league"], res1["league"])
            self.assertEqual(res2["best_candidate_id"], res1["best_candidate_id"])

            # Resume with expanded budget (+2 Phase 2 games) -> runs only the 2 new games (+ any new champ finals)
            res3 = tune.run_tuning(
                space=self.space,
                out_dir=out_dir,
                phase1_budget_games=12,
                total_budget_games=18,
                final_games_per_champ=2,
                seed=7,
                game_runner=fake_runner,
                max_workers=1,
            )
            self.assertGreaterEqual(len(eval_calls), calls_after_run1 + 2)
            self.assertEqual(len(res3["league"]), 3)

    def test_tune_20_seats_mixes_and_seed_params(self) -> None:
        cand = tune.SeatPlan("spicebot", "C", "cand:p1_c000", candidate_id="p1_c000")
        p1 = tune.phase1_mixes(cand, seats=20)
        self.assertEqual(len(p1), 4)
        for name, seats in p1:
            self.assertEqual(len(seats), 20, f"{name} must have 20 seats")
            self.assertEqual(seats[0].candidate_id, "p1_c000")
        # Sparring mix must include playbot-fixed, all 4 personas, naive, and spicebot copies
        sparring_labels = {s.label for s in dict(p1)["mix_b_sparring"]}
        for req in (
            "playbot-fixed",
            "spicebot:persona=shark",
            "spicebot:persona=sniper",
            "spicebot:persona=hoarder",
            "spicebot:persona=warrior",
            "spicebot:naive",
            "spicebot:C",
        ):
            self.assertIn(req, sparring_labels, f"mix_b_sparring missing {req}")

        champs = [tune.SeatPlan("spicebot", "C", f"cand:c{i}", candidate_id=f"c{i}") for i in range(3)]
        lm = tune.league_mixes(cand, champs, seats=20)
        self.assertEqual(len(lm), 2)
        for name, seats in lm:
            self.assertEqual(len(seats), 20, f"{name} must have 20 seats")

        fm = tune.final_mixes(cand, 3, seats=20)
        self.assertEqual(len(fm), 3)
        for name, seats in fm:
            self.assertEqual(len(seats), 20, f"{name} must have 20 seats")

        # Verify run_tuning with seats=20 and seed_params runs cleanly
        seed_p = {"BidStep": 0.20, "Undercut": 0.10, "ValueCap": 0.70, "CashForStock": 0.50}
        seen_seat_counts: list[int] = []

        def fake_runner_20(job: tune.GameJob) -> list[dict]:
            seen_seat_counts.append(len(job.seat_specs))
            return [
                {
                    "seat_index": i,
                    "candidate_id": s.candidate_id,
                    "bot_label": s.label,
                    "rank": i + 1,
                    "score": 500000 - i * 10000,
                    "classification": "",
                }
                for i, s in enumerate(job.seat_specs)
            ]

        with tempfile.TemporaryDirectory() as td:
            res = tune.run_tuning(
                space=self.space,
                out_dir=Path(td) / "run20",
                phase1_budget_games=8,
                total_budget_games=10,
                final_games_per_champ=1,
                seed=11,
                seats=20,
                seed_params_list=[seed_p],
                game_runner=fake_runner_20,
                max_workers=1,
            )
            self.assertTrue(seen_seat_counts and all(c == 20 for c in seen_seat_counts))
            # Seed params must appear as p1_c000
            p0 = json.loads((Path(td) / "run20" / "candidates" / "p1_c000.json").read_text(encoding="utf-8"))
            self.assertAlmostEqual(p0["BidStep"], 0.20)
            self.assertEqual(len(res["league"]), 2)


class TestAnalyze(unittest.TestCase):
    def test_analyze_fake_run_and_truncated_last_lines(self) -> None:
        import csv
        import analyze  # noqa: PLC0415

        space = {
            "BidStep": {"min": 0.02, "max": 0.30, "default": 0.10, "type": "float"},
            "Undercut": {"min": 0.00, "max": 0.15, "default": 0.05, "type": "float"},
        }
        # 6 candidates where higher BidStep strongly correlates with better (lower) rank
        cand_params = {
            "p1_c000": {"BidStep": 0.28, "Undercut": 0.05},
            "p1_c001": {"BidStep": 0.24, "Undercut": 0.08},
            "p1_c002": {"BidStep": 0.18, "Undercut": 0.02},
            "p1_c003": {"BidStep": 0.14, "Undercut": 0.12},
            "p1_c004": {"BidStep": 0.08, "Undercut": 0.04},
            "p1_c005": {"BidStep": 0.03, "Undercut": 0.10},
        }
        cand_ranks = {
            "p1_c000": (1, 900000),
            "p1_c001": (2, 820000),
            "p1_c002": (3, 740000),
            "p1_c003": (4, 650000),
            "p1_c004": (5, 500000),
            "p1_c005": (6, 350000),
        }

        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "fake_run"
            out_dir = run_dir / "analysis"
            cand_dir = run_dir / "candidates"
            cand_dir.mkdir(parents=True)
            space_path = Path(td) / "space.json"
            space_path.write_text(json.dumps(space), encoding="utf-8")

            for cid, pdict in cand_params.items():
                (cand_dir / f"{cid}.json").write_text(json.dumps(pdict), encoding="utf-8")
            # Half-written candidate file should be tolerated
            (cand_dir / "p1_broken.json").write_text('{"BidStep": 0.1', encoding="utf-8")

            results_lines: list[str] = []
            scores_rows: list[list[object]] = []
            ticks_rows: list[list[object]] = []

            game_idx = 0
            for cid, (c_rank, c_score) in cand_ranks.items():
                for mix_name, phase in [("mix_a_naive", "phase1"), ("mix_b_sparring", "phase1")]:
                    game_idx += 1
                    matchup = f"{phase}:{mix_name}"
                    rival_label = "playbot-fixed" if mix_name == "mix_a_naive" else "spicebot:persona=shark"
                    rival_persona = "" if mix_name == "mix_a_naive" else "shark"
                    rival_type = "playbot" if mix_name == "mix_a_naive" else "spicebot"
                    rival_rank = 2 if c_rank == 1 else 1
                    rival_score = 100000 if mix_name == "mix_a_naive" else 700000

                    seats = [
                        {
                            "seat_index": 0,
                            "team_name": "Team Alpha",
                            "bot_label": f"cand:{cid}",
                            "candidate_id": cid,
                            "persona": "",
                            "params_hash": f"h_{cid}",
                            "rank": c_rank,
                            "score": c_score,
                            "balance": c_score,
                            "owned_stores": 2 if cid != "p1_c005" else 0,
                            "classification": "DNQ" if cid == "p1_c005" else "",
                        },
                        {
                            "seat_index": 1,
                            "team_name": "Team Beta",
                            "bot_label": rival_label,
                            "candidate_id": "",
                            "persona": rival_persona,
                            "params_hash": "hriv",
                            "rank": rival_rank,
                            "score": rival_score,
                            "balance": rival_score,
                            "owned_stores": 1,
                            "classification": "",
                        },
                    ]
                    rec = {
                        "work_key": f"{phase}:{cid}:{mix_name}:s0",
                        "phase": phase,
                        "mix_name": mix_name,
                        "focus_candidate_id": cid,
                        "seats": seats,
                    }
                    results_lines.append(json.dumps(rec))

                    for s in seats:
                        bt = "spicebot" if s["candidate_id"] else rival_type
                        bs = "C" if bt == "spicebot" else ""
                        scores_rows.append([
                            "fake_run", game_idx, game_idx, matchup, s["seat_index"], s["team_name"],
                            bt, bs, s["persona"], s["params_hash"], s["rank"], s["score"], s["balance"],
                            s["score"], 0, 0, s["owned_stores"], s["classification"], 2, 10.0,
                        ])
                        for tick in (1, 2):
                            tscore = int(s["score"] * (0.5 * tick))
                            ticks_rows.append([
                                "fake_run", game_idx, game_idx, matchup, tick, "PLAYING",
                                s["seat_index"], s["team_name"], bt, bs, tscore, tscore, tscore,
                                s["owned_stores"], 3.0, 50.0, 0, s["classification"],
                            ])

            # Add one league game too
            game_idx += 1
            league_seats = [
                {
                    "seat_index": 0, "team_name": "Team Alpha", "bot_label": "cand:p1_c000",
                    "candidate_id": "p1_c000", "persona": "", "params_hash": "h_p1_c000",
                    "rank": 1, "score": 920000, "balance": 920000, "owned_stores": 2, "classification": "",
                },
                {
                    "seat_index": 1, "team_name": "Team Beta", "bot_label": "spicebot:C",
                    "candidate_id": "", "persona": "", "params_hash": "hdef",
                    "rank": 2, "score": 800000, "balance": 800000, "owned_stores": 2, "classification": "",
                },
            ]
            results_lines.append(json.dumps({
                "work_key": "p2:r1:p1_c000:league_m1:s0",
                "phase": "phase2",
                "mix_name": "league_m1",
                "focus_candidate_id": "p1_c000",
                "seats": league_seats,
            }))
            for s in league_seats:
                scores_rows.append([
                    "fake_run", game_idx, game_idx, "phase2:league_m1", s["seat_index"], s["team_name"],
                    "spicebot", "C", "", s["params_hash"], s["rank"], s["score"], s["balance"],
                    s["score"], 0, 0, s["owned_stores"], "", 2, 10.0,
                ])
                for tick in (1, 2):
                    tscore = int(s["score"] * (0.5 * tick))
                    ticks_rows.append([
                        "fake_run", game_idx, game_idx, "phase2:league_m1", tick, "PLAYING",
                        s["seat_index"], s["team_name"], "spicebot", "C", tscore, tscore, tscore,
                        s["owned_stores"], 3.0, 50.0, 0, "",
                    ])

            # Append half-written trailing lines to all 3 files to test live-run safety!
            (run_dir / "results.jsonl").write_text(
                "\n".join(results_lines) + '\n{"work_key": "truncated', encoding="utf-8"
            )
            with open(run_dir / "scores.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(tournament.SCORES_HEADER)
                w.writerows(scores_rows)
                f.write("fake_run,999,999,phase1:mix_a_naive,0,Team Al")  # half-written
            with open(run_dir / "ticks.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(tournament.TICKS_HEADER)
                w.writerows(ticks_rows)
                f.write("fake_run,999,999,phase1:mix_a_naive,1,PLAY")  # half-written

            analyze.analyze_run(run_dir=run_dir, out_dir=out_dir, space_path=space_path)

            expected = [
                "per_strategy.csv",
                "per_strategy.md",
                "per_mix.md",
                "params_effect.md",
                "timeline.csv",
                "top.md",
            ]
            for name in expected:
                self.assertTrue((out_dir / name).is_file(), f"missing {name}")

            # Check per_strategy.csv content & DNQ rate for p1_c005
            with open(out_dir / "per_strategy.csv", encoding="utf-8") as f:
                rows = {r["bot_type"]: r for r in csv.DictReader(f)}
            self.assertIn("cand:p1_c000", rows)
            self.assertIn("playbot-fixed", rows)
            self.assertIn("spicebot:persona=shark", rows)
            self.assertIn("spicebot:C", rows)
            self.assertEqual(int(rows["cand:p1_c000"]["games"]), 3)
            self.assertAlmostEqual(float(rows["cand:p1_c000"]["mean_rank"]), 1.0)
            self.assertAlmostEqual(float(rows["cand:p1_c000"]["win_rate"]), 1.0)
            self.assertAlmostEqual(float(rows["cand:p1_c005"]["dnq_rate"]), 1.0)

            # Check per_mix.md splits mixes
            per_mix_md = (out_dir / "per_mix.md").read_text(encoding="utf-8")
            self.assertIn("mix_a_naive", per_mix_md)
            self.assertIn("mix_b_sparring", per_mix_md)
            self.assertIn("league", per_mix_md)

            # Check params_effect.md detects strong negative correlation for BidStep
            pe_md = (out_dir / "params_effect.md").read_text(encoding="utf-8")
            self.assertIn("BidStep", pe_md)
            self.assertIn("Undercut", pe_md)
            self.assertIn("-0.99", pe_md)  # BidStep ~ -1.00 correlation with rank

            # Check timeline.csv has tick + top 5 candidates
            with open(out_dir / "timeline.csv", encoding="utf-8") as f:
                t_rows = list(csv.DictReader(f))
            self.assertEqual(len(t_rows), 2)
            self.assertIn("p1_c000", t_rows[0])
            self.assertNotIn("p1_c005", t_rows[0])  # ranked 6th, outside top 5
            self.assertAlmostEqual(float(t_rows[1]["p1_c000"]), (900000 + 900000 + 920000) / 3.0, delta=1.0)

            # Check top.md lists params and stats
            top_md = (out_dir / "top.md").read_text(encoding="utf-8")
            self.assertIn("p1_c000", top_md)
            self.assertIn("BidStep", top_md)
            self.assertIn("0.28", top_md)


if __name__ == "__main__":
    unittest.main()
