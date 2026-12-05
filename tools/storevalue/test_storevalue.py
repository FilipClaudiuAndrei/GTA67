#!/usr/bin/env python3
"""Unit tests for tools/storevalue (extract.py & models.py)."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import extract  # noqa: E402
import models  # noqa: E402


class TestStoreValueExtractAndModels(unittest.TestCase):
    def _sample_map(self, pop_scale: int = 1, shelf_scale: int = 1, price_scale: int = 1) -> extract.MapSpec:
        return extract.MapSpec(
            name="toy",
            stores={
                "Hub": 400 * shelf_scale,
                "Big": 300 * shelf_scale,
                "Trap": 100 * shelf_scale,
                "Solo": 200 * shelf_scale,
            },
            zones=(
                extract.ZoneSpec("Z1", 600 * pop_scale, ("Hub", "Big", "Trap")),
                extract.ZoneSpec("Z2", 400 * pop_scale, ("Hub", "Solo")),
            ),
            suppliers=(
                extract.SupplierSpec("S1", 20 * price_scale, 500 * pop_scale),
                extract.SupplierSpec("S2", 24 * price_scale, 500 * pop_scale),
            ),
        )

    def test_map_relative_features_are_scale_invariant(self) -> None:
        m1 = self._sample_map(pop_scale=1, shelf_scale=1, price_scale=1)
        m10 = self._sample_map(pop_scale=10, shelf_scale=10, price_scale=5)
        f1 = extract.compute_map_store_features(m1, n_teams=2, playing_ticks=500)
        f10 = extract.compute_map_store_features(m10, n_teams=2, playing_ticks=500)
        for sname in m1.stores:
            for k in (
                "zone_pop_share_rel",
                "shelf_rel",
                "num_zones",
                "zone_total_pop_rel",
                "avg_zone_stores_rel",
                "min_zone_stores",
                "shelf_vs_zone_avg",
                "eff_pop_shelf_rel",
                "capped_units_rel",
                "spicebot_rel",
                "static_rank_frac",
                "teams_per_store",
                "game_length_rel",
            ):
                self.assertAlmostEqual(f1[sname][k], f10[sname][k], places=6, msg=f"{sname}.{k}")

    def test_spicebot_econ_and_rel_match_go_formula(self) -> None:
        # 2 suppliers: 20, 24 -> W=22, R=66, cMin=20, T=500 -> D=50, cEff=20*50/49=20.408163
        # pStar=(66+20.408163)/2=43.2040816, unitsPC=1.5*(1-43.2040816/66)=0.518089
        m = self._sample_map()
        econ = extract.compute_spicebot_econ(m.suppliers, playing_ticks=500)
        self.assertAlmostEqual(econ["W"], 22.0, places=6)
        self.assertAlmostEqual(econ["R"], 66.0, places=6)
        self.assertAlmostEqual(econ["cEff"], 20.0 * 50.0 / 49.0, places=6)
        self.assertAlmostEqual(econ["unitsPC"], 1.5 * (1.0 - econ["pStar"] / 66.0), places=6)

        feats = extract.compute_map_store_features(m, n_teams=2, playing_ticks=500)
        # Hub is in Z1(600/3=200) + Z2(400/2=200) -> cust=400, avgCust=1000/4=250
        # uStore(Hub)=min(400*unitsPC, 400)=400*unitsPC -> rel = 400/250 = 1.6
        self.assertAlmostEqual(feats["Hub"]["spicebot_rel"], 1.6, places=5)
        # Trap has cust=200 -> 200*0.518=103.6 > shelf 100 -> capped at 100!
        expected_trap_rel = 100.0 / (250.0 * econ["unitsPC"])
        self.assertAlmostEqual(feats["Trap"]["spicebot_rel"], expected_trap_rel, places=5)
        self.assertGreater(feats["Trap"]["shelf_binding_frac"], 0.0)

    def test_attribute_team_supply_spend_conserves_exact_profit(self) -> None:
        # team_score=1_100_000, start=100_000, auc=500 -> team_op_profit=1_000_500
        res = extract.attribute_team_supply_spend(
            team_score=1_100_000,
            starting_balance=100_000,
            team_auction_paid=500,
            team_revenue=3_000_000,
            store_revs={"A": 2_000_000, "B": 1_000_000},
            store_units={"A": 40_000.0, "B": 30_000.0},
        )
        tot_prof = res["A"][1] + res["B"][1]
        self.assertAlmostEqual(tot_prof, 1_000_500.0, places=6)
        # Store A sold at higher price (50 vs 33.33), so A gets higher margin than pure rev split
        self.assertGreater(res["A"][1] / tot_prof, 2.0 / 3.0)

    def test_spearman_and_grouped_cv_no_leakage(self) -> None:
        self.assertAlmostEqual(models.spearman_corr([1, 2, 3, 4], [10, 20, 30, 40]), 1.0, places=6)
        self.assertAlmostEqual(models.spearman_corr([1, 2, 3, 4], [40, 30, 20, 10]), -1.0, places=6)
        # Ties
        c_tie = models.spearman_corr([1, 1, 2, 3], [10, 10, 20, 30])
        self.assertAlmostEqual(c_tie, 1.0, places=6)

        groups = ["g1", "g1", "g2", "g2", "g3", "g3", "g4", "g4"]
        splits = models.make_group_folds(groups, n_folds=4)
        self.assertEqual(len(splits), 4)
        for tr, te in splits:
            tr_g = {groups[i] for i in tr}
            te_g = {groups[i] for i in te}
            self.assertEqual(len(tr_g & te_g), 0)

    def test_ridge_linear_recovers_synthetic_coefficients(self) -> None:
        rng = np.random.default_rng(42)
        X = rng.normal(size=(200, 3))
        y = 0.25 + 1.5 * X[:, 0] - 0.8 * X[:, 1] + 0.3 * X[:, 2]
        m = models.RidgeLinearModel(alpha=1e-6).fit(X, y, feature_names=["a", "b", "c"])
        cd = m.coef_dict()
        self.assertAlmostEqual(cd["intercept"], 0.25, places=4)
        self.assertAlmostEqual(cd["a"], 1.5, places=4)
        self.assertAlmostEqual(cd["b"], -0.8, places=4)
        self.assertAlmostEqual(cd["c"], 0.3, places=4)


if __name__ == "__main__":
    unittest.main()
