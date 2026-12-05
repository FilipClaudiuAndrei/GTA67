#!/usr/bin/env python3
"""Offline store-value modeling & report generator.

Usage (single lightweight process, read-only on tools/results/):
    python3 tools/storevalue/analyze_store_value.py
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import extract  # noqa: E402
import models  # noqa: E402


# Feature sets (100% map-relative: ratios, shares, ranks; zero store names/IDs/absolute pops)
AUCTION_CORE_FEATURES = [
    "zone_pop_share_rel",
    "shelf_rel",
    "num_zones",
    "earlier_rivals_in_zones",
    "auction_pos",
    "game_length_rel",
    "teams_per_store",
]

AUCTION_RICH_FEATURES = [
    "zone_pop_share_rel",
    "shelf_rel",
    "num_zones",
    "zone_total_pop_rel",
    "avg_zone_stores_rel",
    "shelf_vs_zone_avg",
    "eff_pop_shelf_rel",
    "shelf_binding_frac",
    "earlier_rivals_in_zones",
    "auction_pos",
    "game_length_rel",
    "teams_per_store",
]

PROMPT_ALL_FEATURES = [
    "zone_pop_share_rel",
    "shelf_rel",
    "num_zones",
    "rival_owners_in_zones",
    "auction_pos",
    "price_paid_frac",
    "game_length_rel",
    "teams_per_store",
]

PROMPT_RICH_ALL_FEATURES = [
    "zone_pop_share_rel",
    "shelf_rel",
    "num_zones",
    "zone_total_pop_rel",
    "avg_zone_stores_rel",
    "shelf_vs_zone_avg",
    "eff_pop_shelf_rel",
    "shelf_binding_frac",
    "rival_owners_in_zones",
    "same_owner_in_zone",
    "auction_pos",
    "price_paid_frac",
    "game_length_rel",
    "teams_per_store",
]

# Compact, easily-tunable 4-feature auction formula (all known before bidding!)
COMPACT_AUCTION_FEATURES = [
    "zone_pop_share_rel",
    "shelf_rel",
    "num_zones",
    "shelf_vs_zone_avg",
]


def save_dataset_csv(rows: list[dict[str, Any]], out_path: Path) -> None:
    if not rows:
        return
    cols = list(rows[0].keys())
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def evaluate_suite(
    rows: list[dict[str, Any]],
    target_key: str,
    label: str,
    n_folds: int = 5,
) -> list[dict[str, Any]]:
    """Evaluate baselines, linear regression (OLS/Ridge), and optional GBDT under grouped-by-game CV."""
    game_ids = [str(r["game_uid"]) for r in rows]
    y_true = np.array([float(r[target_key]) for r in rows], dtype=float)
    results: list[dict[str, Any]] = []

    def _add_eval(name: str, preds: np.ndarray, extra: dict[str, Any] | None = None) -> None:
        pair_m = models.within_owner_pair_metrics(rows, preds, target_key)
        rec = {
            "name": name,
            "spearman": models.spearman_corr(y_true, preds),
            "within_game_spearman": models.mean_within_game_spearman(game_ids, y_true, preds),
            "mae": models.mae(y_true, preds),
            "pair_acc": pair_m["pair_acc"],
            "pair_diff_spearman": pair_m["diff_spearman"],
            "pairs": int(pair_m["pairs"]),
        }
        if extra:
            rec.update(extra)
        results.append(rec)

    # 1. Baselines
    sb_raw = np.array([float(r["spicebot_rel"]) for r in rows], dtype=float)
    sb_shrunk = np.array([float(r["spicebot_rel_shrunk"]) for r in rows], dtype=float)
    zpop = np.array([float(r["zone_pop_share_rel"]) for r in rows], dtype=float)
    eff_shelf = np.array([float(r["eff_pop_shelf_rel"]) for r in rows], dtype=float)
    shelf_only = np.array([float(r["shelf_rel"]) for r in rows], dtype=float)

    _add_eval("Baseline: spicebot_rel (raw)", sb_raw)
    _add_eval("Baseline: spicebot_rel (AucShrink=0.6)", sb_shrunk)
    _add_eval("Baseline: zone_pop_share_rel (no shelf cap)", zpop)
    _add_eval("Single feat: eff_pop_shelf_rel (shelf-weighted pop)", eff_shelf)
    _add_eval("Single feat: shelf_rel only", shelf_only)

    # 2. Linear models (leave-whole-games-out CV)
    configs = [
        ("Linear (compact 4 auction feats, Ridge a=10)", COMPACT_AUCTION_FEATURES, 10.0),
        ("Linear (prompt auction-time feats, Ridge a=10)", AUCTION_CORE_FEATURES, 10.0),
        ("Linear (rich auction-time feats, Ridge a=25)", AUCTION_RICH_FEATURES, 25.0),
        ("Linear (prompt all feats incl ex-post, Ridge a=10)", PROMPT_ALL_FEATURES, 10.0),
        ("Linear (rich all feats incl ex-post, Ridge a=25)", PROMPT_RICH_ALL_FEATURES, 25.0),
        ("Linear (OLS prompt all feats, a=1e-4)", PROMPT_ALL_FEATURES, 1e-4),
    ]
    for name, feats, alpha in configs:
        yt, yp = models.grouped_cv_predictions(
            rows,
            feats,
            target_key,
            lambda a=alpha: models.RidgeLinearModel(alpha=a),
            n_folds=n_folds,
        )
        # Also fit full model for coefficient inspection
        X_all = np.array([[float(r[f]) for f in feats] for r in rows], dtype=float)
        full_m = models.RidgeLinearModel(alpha=alpha).fit(X_all, yt, feature_names=feats)
        _add_eval(name, yp, {"features": feats, "coefs": full_m.coef_dict(), "model": full_m})

    # 3. Small GBDT check (only to test whether linear underfits)
    for name, feats in [
        ("Small GBDT (depth=2, rich auction-time)", AUCTION_RICH_FEATURES),
        ("Small GBDT (depth=2, rich all feats)", PROMPT_RICH_ALL_FEATURES),
    ]:
        _, yp = models.grouped_cv_predictions(
            rows,
            feats,
            target_key,
            lambda: models.SmallGBDT(n_estimators=35, lr=0.08, max_depth=2, min_leaf=20),
            n_folds=n_folds,
        )
        _add_eval(name, yp)

    print(f"\n================ {label} (n={len(rows)}, games={len(set(game_ids))}, target={target_key}) ================")
    print(f"{'Model':52s} {'Spear':>7s} {'InGame':>7s} {'MAE':>7s} {'PairAcc':>8s} {'PairSp':>7s}")
    for r in results:
        print(
            f"{r['name']:52s} {r['spearman']:7.4f} {r['within_game_spearman']:7.4f} "
            f"{r['mae']:7.4f} {r['pair_acc']:7.1%} {r['pair_diff_spearman']:7.4f}"
        )
    return results


def eval_cross_map_team_sums(
    train_store_rows: list[dict[str, Any]],
    team_rows: list[dict[str, Any]],
    feature_sets: dict[str, tuple[list[str], float]],
    target_store_key: str = "target_profit_sb_norm",
) -> dict[str, dict[str, Any]]:
    """Train store models on comp40 per-store rows, evaluate predicted store-pair sums on OTHER maps & runs!"""
    # Train exclusively on comp40 store rows (spicebot:C) to test true out-of-map transfer
    tr = [r for r in train_store_rows if r["map_name"] == "comp40" and r["is_spicebot_c"] == 1]
    fitted: dict[str, tuple[list[str], models.RidgeLinearModel]] = {}
    y_tr = np.array([float(r[target_store_key]) for r in tr], dtype=float)
    for mname, (feats, alpha) in feature_sets.items():
        X_tr = np.array([[float(r[f]) for f in feats] for r in tr], dtype=float)
        fitted[mname] = (feats, models.RidgeLinearModel(alpha=alpha).fit(X_tr, y_tr, feature_names=feats))

    # Group team_rows by evaluation slice:
    # - Other maps (Default, cheap-sprawl, highprice-scarce, tight-choke) — all teams & spicebot:C teams
    # - Held-out comp40 run (league2-cmp + smoke_comp40_*) — spicebot:C teams
    slices = {
        "Other maps (Default + 3 custom maps, spicebot:C)": [
            r for r in team_rows if r["map_name"] != "comp40" and r["is_spicebot_c"] == 1
        ],
        "Other maps (Default + 3 custom maps, all bots)": [
            r for r in team_rows if r["map_name"] != "comp40"
        ],
        "Held-out comp40 run (league2-cmp, spicebot:C)": [
            r for r in team_rows if r["run_id"] == "league2-cmp" and r["is_spicebot_c"] == 1
        ],
    }

    summary: dict[str, dict[str, Any]] = {}
    for sname, srows in slices.items():
        if len(srows) < 5:
            continue
        yt = np.array([float(r["target_team_profit_norm"]) for r in srows], dtype=float)
        yt_rev = np.array([float(r["target_team_rev_norm"]) for r in srows], dtype=float)
        gids = [str(r["game_uid"]) for r in srows]
        maps_seen = sorted({r["map_name"] for r in srows})

        sb_pred = np.array([sum(sf["spicebot_rel"] for sf in r["store_features"]) for r in srows], dtype=float)
        zpop_pred = np.array([sum(sf["zone_pop_share_rel"] for sf in r["store_features"]) for r in srows], dtype=float)
        eff_pred = np.array([sum(sf["eff_pop_shelf_rel"] for sf in r["store_features"]) for r in srows], dtype=float)

        print(f"\n--- Cross-map / held-out run check: {sname} (n={len(srows)} teams, games={len(set(gids))}, maps={maps_seen}) ---")
        row_out: dict[str, Any] = {"n": len(srows), "games": len(set(gids)), "maps": maps_seen, "models": {}}
        for label, preds in [
            ("spicebot_rel sum", sb_pred),
            ("zone_pop_share_rel sum", zpop_pred),
            ("eff_pop_shelf_rel sum", eff_pred),
        ]:
            sp_p = models.spearman_corr(yt, preds)
            sp_r = models.spearman_corr(yt_rev, preds)
            ig_p = models.mean_within_game_spearman(gids, yt, preds, min_rows=3)
            print(f"  {label:40s} profit_Sp={sp_p:7.4f} (inGame={ig_p:7.4f}) rev_Sp={sp_r:7.4f}")
            row_out["models"][label] = {"profit_sp": sp_p, "in_game_sp": ig_p, "rev_sp": sp_r}

        for mname, (feats, mdl) in fitted.items():
            preds = []
            for r in srows:
                Xs = np.array([[float(sf[f]) for f in feats] for sf in r["store_features"]], dtype=float)
                preds.append(float(np.sum(mdl.predict(Xs))))
            p_arr = np.array(preds, dtype=float)
            sp_p = models.spearman_corr(yt, p_arr)
            sp_r = models.spearman_corr(yt_rev, p_arr)
            ig_p = models.mean_within_game_spearman(gids, yt, p_arr, min_rows=3)
            print(f"  {mname:40s} profit_Sp={sp_p:7.4f} (inGame={ig_p:7.4f}) rev_Sp={sp_r:7.4f}")
            row_out["models"][mname] = {"profit_sp": sp_p, "in_game_sp": ig_p, "rev_sp": sp_r}
        summary[sname] = row_out
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline store-value modeling against game logs")
    ap.add_argument("--save-csv", default="", help="Optional path to save extracted per-store dataset CSV")
    cli_args = ap.parse_args()

    repo_root = Path(__file__).resolve().parent.parent.parent
    results_root = repo_root / "tools" / "results"

    maps = extract.load_all_maps(repo_root)
    print(f"Loaded {len(maps)} maps: {sorted(maps.keys())}")

    all_store_rows: list[dict[str, Any]] = []
    all_team_rows: list[dict[str, Any]] = []
    run_counts: list[tuple[str, str, int, int]] = []

    for sub in sorted(results_root.iterdir()):
        if not sub.is_dir():
            continue
        srows = extract.extract_store_rows_for_run(sub, maps)
        if srows:
            gcnt = len({r["game_uid"] for r in srows})
            mnames = ",".join(sorted({r["map_name"] for r in srows}))
            run_counts.append((sub.name, mnames, gcnt, len(srows)))
            all_store_rows.extend(srows)
        trows = extract.extract_team_sum_rows_for_run(sub, maps)
        if trows:
            all_team_rows.extend(trows)

    print("\n=== Per-store exact runs extracted ===")
    for rn, mn, gc, rc in run_counts:
        print(f"  {rn:24s} map={mn:12s} games={gc:3d} store_rows={rc:4d}")
    print(f"TOTAL exact store rows: {len(all_store_rows)} across {len({r['game_uid'] for r in all_store_rows})} games")

    if cli_args.save_csv:
        save_dataset_csv(all_store_rows, Path(cli_args.save_csv))

    # Quick diagnostic: single-feature Spearman correlations on spicebot:C rows
    sb_rows = [r for r in all_store_rows if r["is_spicebot_c"] == 1]
    sb_clean = [r for r in sb_rows if r["owner_score"] >= 100000]  # non-collapsed spicebots
    print(f"\nSlices: all={len(all_store_rows)}, spicebot:C={len(sb_rows)}, spicebot:C(score>=100k)={len(sb_clean)}")

    print("\n=== Single-feature Spearman correlations (spicebot:C, n=%d) ===" % len(sb_rows))
    cand_feats = [
        "spicebot_rel",
        "zone_pop_share_rel",
        "eff_pop_shelf_rel",
        "capped_units_rel",
        "shelf_rel",
        "shelf_vs_zone_avg",
        "shelf_binding_frac",
        "zone_total_pop_rel",
        "num_zones",
        "avg_zone_stores_rel",
        "min_zone_stores",
        "static_rank_frac",
        "earlier_rivals_in_zones",
        "rival_owners_in_zones",
        "same_owner_in_zone",
        "auction_pos",
        "price_paid_frac",
    ]
    y_prof = np.array([r["target_profit_sb_norm"] for r in sb_rows], dtype=float)
    y_rev = np.array([r["target_rev_sb_norm"] for r in sb_rows], dtype=float)
    y_prof_cl = np.array([r["target_profit_sb_norm"] for r in sb_clean], dtype=float)
    for f in cand_feats:
        x = np.array([r[f] for r in sb_rows], dtype=float)
        x_cl = np.array([r[f] for r in sb_clean], dtype=float)
        print(
            f"  {f:26s} profit_Sp={models.spearman_corr(y_prof, x):+7.4f}  "
            f"rev_Sp={models.spearman_corr(y_rev, x):+7.4f}  "
            f"clean_profit_Sp={models.spearman_corr(y_prof_cl, x_cl):+7.4f}"
        )

    # Full CV suites
    res_all_prof = evaluate_suite(all_store_rows, "target_profit_norm", "ALL OWNED STORES (PROFIT)")
    res_sb_prof = evaluate_suite(sb_rows, "target_profit_sb_norm", "SPICEBOT:C OWNED STORES (PROFIT)")
    res_sb_rev = evaluate_suite(sb_rows, "target_rev_sb_norm", "SPICEBOT:C OWNED STORES (REVENUE)")
    res_clean_prof = evaluate_suite(sb_clean, "target_profit_sb_norm", "NON-COLLAPSED SPICEBOT:C (score>=100k, PROFIT)")

    # Also check leave-one-map-out on the per-store dataset (comp40 vs Default)
    comp40_rows = [r for r in all_store_rows if r["map_name"] == "comp40"]
    def_rows = [r for r in all_store_rows if r["map_name"] == "Default"]
    if comp40_rows and def_rows:
        print(f"\n=== Leave-one-map-out (per-store exact: train comp40 n={len(comp40_rows)} -> test Default n={len(def_rows)}) ===")
        y_def_p = np.array([r["target_profit_norm"] for r in def_rows], dtype=float)
        y_def_r = np.array([r["target_rev_norm"] for r in def_rows], dtype=float)
        for lbl, col in [("spicebot_rel", "spicebot_rel"), ("zone_pop_share_rel", "zone_pop_share_rel"), ("eff_pop_shelf_rel", "eff_pop_shelf_rel")]:
            p = np.array([r[col] for r in def_rows], dtype=float)
            print(f"  {lbl:42s} profit_Sp={models.spearman_corr(y_def_p, p):7.4f}  rev_Sp={models.spearman_corr(y_def_r, p):7.4f}")
        for mname, feats, alpha in [
            ("Linear compact 4 (train comp40 sb)", COMPACT_AUCTION_FEATURES, 10.0),
            ("Linear rich auction (train comp40 sb)", AUCTION_RICH_FEATURES, 25.0),
            ("Linear prompt all (train comp40 sb)", PROMPT_ALL_FEATURES, 10.0),
        ]:
            tr_c = [r for r in comp40_rows if r["is_spicebot_c"] == 1]
            X_tr = np.array([[float(r[f]) for f in feats] for r in tr_c], dtype=float)
            y_tr = np.array([float(r["target_profit_sb_norm"]) for r in tr_c], dtype=float)
            mdl = models.RidgeLinearModel(alpha=alpha).fit(X_tr, y_tr, feature_names=feats)
            X_te = np.array([[float(r[f]) for f in feats] for r in def_rows], dtype=float)
            p = mdl.predict(X_te)
            print(f"  {mname:42s} profit_Sp={models.spearman_corr(y_def_p, p):7.4f}  rev_Sp={models.spearman_corr(y_def_r, p):7.4f}  MAE={models.mae(y_def_p, p):6.4f}")

    # Print fitted coefficients of key linear models on spicebot:C profit & revenue
    print("\n=== Fitted Linear Coefficients (spicebot:C profit, normalized to game mean = 1.0) ===")
    for r in res_sb_prof:
        if "coefs" in r and ("compact 4" in r["name"] or "prompt auction" in r["name"] or "prompt all" in r["name"] or "rich auction" in r["name"]):
            print(f"\n  [{r['name']}]")
            for k, v in r["coefs"].items():
                print(f"    {k:28s}: {v:+8.4f}")

    # Cross-map team-sum validation (all 5 maps!)
    eval_cross_map_team_sums(
        all_store_rows,
        all_team_rows,
        {
            "Linear compact 4 (trained on comp40)": (COMPACT_AUCTION_FEATURES, 10.0),
            "Linear prompt auction (trained on comp40)": (AUCTION_CORE_FEATURES, 10.0),
            "Linear rich auction (trained on comp40)": (AUCTION_RICH_FEATURES, 25.0),
        },
    )

    # Quantify actual dollar spread between stores vs luck (150k-200k)
    by_store_prof = defaultdict(list)
    by_store_rev = defaultdict(list)
    for r in sb_clean:
        if r["map_name"] == "comp40":
            by_store_prof[r["store_name"]].append(r["store_profit"])
            by_store_rev[r["store_name"]].append(r["store_revenue"])
    if by_store_prof:
        ranked = sorted(by_store_prof.items(), key=lambda kv: -float(np.mean(kv[1])))
        print("\n=== Top 8 vs Bottom 8 comp40 stores (non-collapsed spicebot:C operating profit) ===")
        for sn, vals in ranked[:8]:
            ex = next(r for r in sb_clean if r["store_name"] == sn)
            print(
                f"  TOP  {sn:24s} n={len(vals):2d} mean_prof={np.mean(vals):8.0f} std={np.std(vals):7.0f} "
                f"sb_rel={ex['spicebot_rel']:.2f} zpop={ex['zone_pop_share_rel']:.2f} shelf={ex['shelf_rel']:.2f} nz={int(ex['num_zones'])}"
            )
        for sn, vals in ranked[-8:]:
            ex = next(r for r in sb_clean if r["store_name"] == sn)
            print(
                f"  BOT  {sn:24s} n={len(vals):2d} mean_prof={np.mean(vals):8.0f} std={np.std(vals):7.0f} "
                f"sb_rel={ex['spicebot_rel']:.2f} zpop={ex['zone_pop_share_rel']:.2f} shelf={ex['shelf_rel']:.2f} nz={int(ex['num_zones'])}"
            )

    return 0


if __name__ == "__main__":
    sys.exit(main())
