"""Bounded, causal features for SDI currency-strength series.

The forest uses seeded random partitions and recent per-leaf observations.
All predictions for time t condition on state committed through t-1.
"""
from __future__ import annotations

import hashlib
import math
import random
from collections import deque
from pathlib import Path

import numpy as np


ADAPTIVE_PARAMS = {
    "kalman_q_floor": 0.05, "kalman_q_vol_factor": 0.12, "kalman_r": 4.0,
    "variance_decay": 0.94, "savgol_window": 5, "savgol_degree": 2,
    "hp_window": 9, "hp_lambda": 100.0,
    "hmm_means": [0.9, -0.9, 0.0, 0.0], "hmm_sigmas": [0.6, 0.6, 0.35, 2.1],
    "hmm_stay": 0.92, "changepoint_window": 12, "pelt_penalty": 7.0,
    "forest_seed": 1043, "forest_trees": 6, "forest_depth": 3, "leaf_capacity": 32,
    "min_leaf": 4, "forest_quantiles": [0.1, 0.9],
    "flash_atr_multiple": 8.0, "news_spread_multiple": 3.0,
}
REGIME_NAMES = ("trend_up", "trend_down", "range", "chop")
GAP_NAMES = ("none", "session_open", "weekend_gap", "news_event", "recovery_after_crash", "flash_crash")
GAP_FEATURES = ("elapsed_intervals", "weekend_crossed", "spread_ratio", "negative_excursion_atr", "recovering")
P = ADAPTIVE_PARAMS
# Endpoint filters are applied only to observations already received.
_SG = {}
_HP = {}
for _n in range(1, P["hp_window"] + 1):
    _ident = np.eye(_n)
    _d2 = np.diff(_ident, n=2, axis=0)
    _HP[_n] = np.linalg.solve(_ident + P["hp_lambda"] * _d2.T @ _d2, _ident[-1]).tolist()
    if _n <= P["savgol_window"]:
        _x = np.arange(1 - _n, 1, dtype=float)
        _v = np.polynomial.polynomial.polyvander(_x, min(P["savgol_degree"], _n - 1))
        _weights = np.linalg.pinv(_v)
        _SG[_n] = (_weights[0].tolist(), _weights[1].tolist() if _n > 1 else [0.])


def _partitions():
    rng = random.Random(P["forest_seed"])
    ranges = [(0.0, 100.0), (-10.0, 10.0), (0.0, 15.0)]
    trees = []
    for _ in range(P["forest_trees"]):
        tree = []
        for _ in range(2 ** P["forest_depth"] - 1):
            feature = rng.randrange(len(ranges))
            tree.append((feature, rng.uniform(*ranges[feature])))
        trees.append(tuple(tree))
    return tuple(trees)


_TREES = _partitions()


class QuantileForest:
    """Prequential quantile regression with fixed random trees and empirical leaf CDFs."""
    def __init__(self):
        self.samples = [{} for _ in _TREES]

    def query(self, features, target, commit):
        mixture = []
        leaves = []
        for tree, samples in zip(_TREES, self.samples):
            i = 0
            while i < len(tree):
                j, threshold = tree[i]
                i = 2 * i + 1 + (features[j] > threshold)
            leaf = samples.get(i)
            if leaf is not None and len(leaf) >= P["min_leaf"]:
                weight = 1.0 / len(leaf)
                mixture.extend((v, weight) for v in leaf)
            leaves.append((samples, i))
        bounds = [None, None]
        if mixture:
            total = math.fsum(w for _, w in mixture)
            cumulative = 0.
            qlo, qhi = P["forest_quantiles"]
            for value, weight in sorted(mixture):
                cumulative += weight
                if bounds[0] is None and cumulative >= total * qlo - 1e-12:
                    bounds[0] = value
                if cumulative >= total * qhi - 1e-12:
                    bounds[1] = value
                    break
        if commit:
            for samples, i in leaves:
                if i not in samples:
                    samples[i] = deque(maxlen=P["leaf_capacity"])
                samples[i].append(target)
        return bounds


def last_pelt_break(values, penalty):
    """Last changepoint under penalized L2 segment cost (bounded PELT, min size 1)."""
    cost = [-penalty]
    last = [0]
    sums = [0.]
    squares = [0.]
    candidates = [0]
    for end, value in enumerate(values, 1):
        sums.append(sums[-1] + value)
        squares.append(squares[-1] + value * value)
        scored = []
        for start in candidates:
            sse = squares[end] - squares[start] - (sums[end] - sums[start]) ** 2 / (end - start)
            scored.append((cost[start] + max(0., sse), start))
        best, change = min(scored)
        cost.append(best + penalty)
        last.append(change)
        candidates = [i for c, i in scored if c <= cost[-1] + 1e-12]
        candidates.append(end)
    return last[-1]


def _forward(prior, z, reset):
    stay = P["hmm_stay"]
    off = (1 - stay) / 3
    logs = []
    for prob, mean, sd in zip(prior, P["hmm_means"], P["hmm_sigmas"]):
        predicted = 0.25 if reset else stay * prob + off * (1 - prob)
        logs.append(math.log(predicted / sd) - 0.5 * ((z - mean) / sd) ** 2)
    peak = max(logs)
    weights = [math.exp(x - peak) for x in logs]
    total = sum(weights)
    return tuple(w / total for w in weights)


class AdaptiveForce:
    def __init__(self):
        self.history = ()
        self.returns = ()
        self.variance = 1.
        self.level = None
        self.uncertainty = 1.
        self.velocity = 0.
        self.probs = (0.25,) * 4
        self.forest = QuantileForest()

    def observe(self, value, commit):
        delta = value - self.history[-1] if self.history else 0.
        sigma = math.sqrt(max(0.25, self.variance))
        z = max(-12., min(12., delta / sigma))
        variance = P["variance_decay"] * self.variance + (1 - P["variance_decay"]) * delta ** 2
        process_noise = P["kalman_q_floor"] + P["kalman_q_vol_factor"] * self.variance
        prior_error = self.uncertainty + process_noise
        gain = prior_error / (prior_error + P["kalman_r"])
        level = value if self.level is None else self.level + gain * (value - self.level)
        history = (*self.history, value)[-P["hp_window"]:]
        sg = history[-P["savgol_window"]:]
        w_level, w_deriv = _SG[len(sg)]
        smoothed = sum(a * b for a, b in zip(w_level, sg))
        velocity = sum(a * b for a, b in zip(w_deriv, sg))
        trend = sum(a * b for a, b in zip(_HP[len(history)], history))
        returns = (*self.returns, z)[-P["changepoint_window"]:]
        change = last_pelt_break(returns, P["pelt_penalty"])
        fresh_break = change > 0 and change == len(returns) - 1
        probs = _forward(self.probs, z, fresh_break)
        regime = REGIME_NAMES[max(range(4), key=probs.__getitem__)]
        bounds = [None, None]
        if self.history:
            bounds = self.forest.query((self.history[-1], self.velocity, sigma), value, commit)
        if commit:
            self.history, self.returns = history, returns
            self.level, self.variance, self.uncertainty = level, variance, (1 - gain) * prior_error
            self.velocity, self.probs = velocity, probs
        return {
            "kalman_level": level, "kalman_gain": gain, "sg_velocity": velocity,
            "hp_trend": trend, "cycle": smoothed - trend, "noise": value - smoothed,
            "force_q10": bounds[0], "force_q90": bounds[1], "hmm_regime": regime,
            "hmm_probability": max(probs), "pelt_break_age": len(returns) - change if change else None,
        }


class GapModel:
    """Native XGBoost model with training cutoff, class and feature schema pinned in the artifact."""
    def __init__(self, path):
        from xgboost import Booster
        data = Path(path).read_bytes()
        self.sha256 = hashlib.sha256(data).hexdigest()
        self.booster = Booster()
        self.booster.load_model(bytearray(data))
        if self.booster.attr("fatman_classes") != ",".join(GAP_NAMES) or self.booster.feature_names != list(GAP_FEATURES):
            raise ValueError("incompatible gap-model classes or features")
        self.trained_through = int(self.booster.attr("fatman_trained_through"))

    def classify(self, when, features):
        if when <= self.trained_through:
            return None
        row = np.asarray([features], dtype=np.float32)
        probs = self.booster.inplace_predict(row)[0]
        if len(probs) != len(GAP_NAMES) or not np.all(np.isfinite(probs)):
            raise ValueError("invalid gap-classifier output")
        return GAP_NAMES[int(np.argmax(probs))]

