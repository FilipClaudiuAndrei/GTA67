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


class TestTournamentLineupAndHelpers(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
