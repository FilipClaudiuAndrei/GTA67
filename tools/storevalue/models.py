#!/usr/bin/env python3
"""Simple models and grouped-by-game validation metrics for offline store valuation.

Uses numpy (available in WSL) with pure-Python fallbacks kept simple and transparent.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np


def _average_ranks(values: np.ndarray) -> np.ndarray:
    """Compute 1-based average ranks (standard tie handling for Spearman)."""
    n = len(values)
    if n == 0:
        return np.array([], dtype=float)
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(n, dtype=float)
    i = 0
    while i < n:
        j = i
        v = values[order[i]]
        while j + 1 < n and values[order[j + 1]] == v:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


def spearman_corr(y_true: np.ndarray | list[float], y_pred: np.ndarray | list[float]) -> float:
    a = np.asarray(y_true, dtype=float)
    b = np.asarray(y_pred, dtype=float)
    if len(a) < 2:
        return float("nan")
    ra = _average_ranks(a)
    rb = _average_ranks(b)
    da = ra - ra.mean()
    db = rb - rb.mean()
    denom = float(np.sqrt(np.sum(da * da) * np.sum(db * db)))
    if denom <= 1e-12:
        return 0.0
    return float(np.sum(da * db) / denom)


def mae(y_true: np.ndarray | list[float], y_pred: np.ndarray | list[float]) -> float:
    a = np.asarray(y_true, dtype=float)
    b = np.asarray(y_pred, dtype=float)
    if len(a) == 0:
        return float("nan")
    return float(np.mean(np.abs(a - b)))


def mean_within_game_spearman(
    game_ids: list[str],
    y_true: np.ndarray | list[float],
    y_pred: np.ndarray | list[float],
    min_rows: int = 4,
) -> float:
    by_game: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for g, yt, yp in zip(game_ids, y_true, y_pred):
        by_game[g].append((float(yt), float(yp)))
    corrs = []
    for pairs in by_game.values():
        if len(pairs) < min_rows:
            continue
        yt = [p[0] for p in pairs]
        yp = [p[1] for p in pairs]
        c = spearman_corr(yt, yp)
        if not math.isnan(c):
            corrs.append(c)
    return float(np.mean(corrs)) if corrs else float("nan")


class RidgeLinearModel:
    """Linear regression with optional L2 ridge penalty on standardized features (unpenalized intercept)."""

    def __init__(self, alpha: float = 1.0) -> None:
        self.alpha = float(alpha)
        self.feature_names: list[str] = []
        self.intercept_: float = 0.0
        self.coef_: np.ndarray = np.array([], dtype=float)

    def fit(self, X: np.ndarray, y: np.ndarray, feature_names: list[str] | None = None) -> "RidgeLinearModel":
        X = np.asarray(X, dtype=float)
        y = np.asarray(y, dtype=float)
        n, d = X.shape
        self.feature_names = list(feature_names) if feature_names else [f"f{i}" for i in range(d)]

        x_mean = X.mean(axis=0)
        x_std = X.std(axis=0)
        safe_std = np.where(x_std > 1e-10, x_std, 1.0)
        Xs = (X - x_mean) / safe_std
        # Zero out constant columns so they get 0 weight
        const_mask = x_std <= 1e-10
        if np.any(const_mask):
            Xs[:, const_mask] = 0.0

        y_mean = float(y.mean())
        yc = y - y_mean

        reg = self.alpha * np.eye(d, dtype=float)
        # Solve (Xs^T Xs + alpha I) w_s = Xs^T yc
        A = Xs.T @ Xs + reg
        b = Xs.T @ yc
        w_s = np.linalg.solve(A, b)
        if np.any(const_mask):
            w_s[const_mask] = 0.0

        # Transform back to raw feature scale
        self.coef_ = w_s / safe_std
        if np.any(const_mask):
            self.coef_[const_mask] = 0.0
        self.intercept_ = y_mean - float(np.dot(x_mean, self.coef_))
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        X = np.asarray(X, dtype=float)
        return self.intercept_ + X @ self.coef_

    def coef_dict(self) -> dict[str, float]:
        out = {"intercept": float(self.intercept_)}
        for name, c in zip(self.feature_names, self.coef_):
            out[name] = float(c)
        return out


@dataclass
class _TreeNode:
    feature: int = -1
    threshold: float = 0.0
    value: float = 0.0
    left: "_TreeNode | None" = None
    right: "_TreeNode | None" = None


class SmallGBDT:
    """Tiny depth-2 gradient boosted regression trees (used ONLY to test if linear underfits)."""

    def __init__(self, n_estimators: int = 35, lr: float = 0.08, max_depth: int = 2, min_leaf: int = 15) -> None:
        self.n_estimators = n_estimators
        self.lr = lr
        self.max_depth = max_depth
        self.min_leaf = min_leaf
        self.base_: float = 0.0
        self.trees_: list[_TreeNode] = []

    def _fit_tree(self, X: np.ndarray, r: np.ndarray, depth: int) -> _TreeNode:
        val = float(r.mean()) if len(r) > 0 else 0.0
        if depth >= self.max_depth or len(r) < 2 * self.min_leaf:
            return _TreeNode(value=val)
        n, d = X.shape
        best_gain = 1e-12
        best_feat = -1
        best_thr = 0.0
        total_sum = float(r.sum())
        parent_score = (total_sum * total_sum) / n

        for f in range(d):
            col = X[:, f]
            uniq = np.unique(col)
            if len(uniq) <= 1:
                continue
            # Evaluate up to 16 quantile candidate splits
            if len(uniq) > 16:
                cands = np.quantile(col, np.linspace(0.06, 0.94, 15))
            else:
                cands = 0.5 * (uniq[:-1] + uniq[1:])
            for thr in np.unique(cands):
                left_mask = col <= thr
                nl = int(np.sum(left_mask))
                nr = n - nl
                if nl < self.min_leaf or nr < self.min_leaf:
                    continue
                sl = float(r[left_mask].sum())
                sr = total_sum - sl
                gain = (sl * sl) / nl + (sr * sr) / nr - parent_score
                if gain > best_gain:
                    best_gain = gain
                    best_feat = f
                    best_thr = float(thr)

        if best_feat < 0:
            return _TreeNode(value=val)
        left_mask = X[:, best_feat] <= best_thr
        return _TreeNode(
            feature=best_feat,
            threshold=best_thr,
            value=val,
            left=self._fit_tree(X[left_mask], r[left_mask], depth + 1),
            right=self._fit_tree(X[~left_mask], r[~left_mask], depth + 1),
        )

    def _pred_tree(self, node: _TreeNode, X: np.ndarray) -> np.ndarray:
        if node.feature < 0 or node.left is None or node.right is None:
            return np.full(len(X), node.value, dtype=float)
        out = np.empty(len(X), dtype=float)
        mask = X[:, node.feature] <= node.threshold
        if np.any(mask):
            out[mask] = self._pred_tree(node.left, X[mask])
        if np.any(~mask):
            out[~mask] = self._pred_tree(node.right, X[~mask])
        return out

    def fit(self, X: np.ndarray, y: np.ndarray, feature_names: list[str] | None = None) -> "SmallGBDT":
        X = np.asarray(X, dtype=float)
        y = np.asarray(y, dtype=float)
        self.base_ = float(y.mean()) if len(y) > 0 else 0.0
        pred = np.full(len(y), self.base_, dtype=float)
        self.trees_ = []
        for _ in range(self.n_estimators):
            resid = y - pred
            tree = self._fit_tree(X, resid, 0)
            self.trees_.append(tree)
            pred += self.lr * self._pred_tree(tree, X)
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        X = np.asarray(X, dtype=float)
        pred = np.full(len(X), self.base_, dtype=float)
        for tree in self.trees_:
            pred += self.lr * self._pred_tree(tree, X)
        return pred


def make_group_folds(groups: list[str], n_folds: int = 5) -> list[tuple[np.ndarray, np.ndarray]]:
    """Deterministic whole-group K-fold split: no group ever appears in both train and test."""
    uniq = sorted(set(groups))
    k = min(n_folds, len(uniq))
    if k < 2:
        raise ValueError(f"Need at least 2 distinct groups for CV, got {len(uniq)}")
    group_to_fold = {g: idx % k for idx, g in enumerate(uniq)}
    fold_ids = np.array([group_to_fold[g] for g in groups], dtype=int)
    splits: list[tuple[np.ndarray, np.ndarray]] = []
    for f in range(k):
        test_idx = np.where(fold_ids == f)[0]
        train_idx = np.where(fold_ids != f)[0]
        splits.append((train_idx, test_idx))
    return splits


def grouped_cv_predictions(
    rows: list[dict[str, Any]],
    feature_names: list[str],
    target_key: str,
    model_factory: Callable[[], Any],
    *,
    group_key: str = "game_uid",
    n_folds: int = 5,
) -> tuple[np.ndarray, np.ndarray]:
    """Return (y_true, oof_y_pred) from strict leave-whole-games-out cross-validation."""
    X = np.array([[float(r[f]) for f in feature_names] for r in rows], dtype=float)
    y = np.array([float(r[target_key]) for r in rows], dtype=float)
    groups = [str(r[group_key]) for r in rows]
    oof = np.full(len(rows), np.nan, dtype=float)
    for tr_idx, te_idx in make_group_folds(groups, n_folds=n_folds):
        m = model_factory()
        m.fit(X[tr_idx], y[tr_idx], feature_names=feature_names)
        oof[te_idx] = m.predict(X[te_idx])
    return y, oof


def within_owner_pair_metrics(
    rows: list[dict[str, Any]],
    preds: np.ndarray | list[float],
    target_key: str,
) -> dict[str, float]:
    """For 2-store owners in the same game, check how often pred ranks their better store higher.

    Completely eliminates owner-bot skill/strategy confounding.
    """
    by_owner: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
    for r, p in zip(rows, preds):
        by_owner[(str(r["game_uid"]), str(r["owner_team"]))].append((float(r[target_key]), float(p)))
    correct = 0
    total = 0
    diffs_t: list[float] = []
    diffs_p: list[float] = []
    for pairs in by_owner.values():
        if len(pairs) != 2:
            continue
        (t1, p1), (t2, p2) = pairs
        dt = t1 - t2
        dp = p1 - p2
        if abs(dt) < 1e-9:
            continue
        total += 1
        if (dt > 0 and dp > 0) or (dt < 0 and dp < 0):
            correct += 1
        elif abs(dp) < 1e-12:
            correct += 0.5  # tie
        diffs_t.append(dt)
        diffs_p.append(dp)
    return {
        "pairs": float(total),
        "pair_acc": (correct / total) if total > 0 else float("nan"),
        "diff_spearman": spearman_corr(diffs_t, diffs_p) if len(diffs_t) >= 2 else float("nan"),
    }
