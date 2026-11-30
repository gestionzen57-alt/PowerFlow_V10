#!/usr/bin/env python3
"""
v10_fatman_v21.py — Fatman Hawkeye Engine v2.1 "Adaptive Core"
Plein Potentiel libéré: Kalman adaptatif, Quantile Forest, HMM+PELT, XGBoost Gaps
Architecture: GBPUSD single-pair, 8 TFs, 8 devises, versionné, reproductible bit-pour-bit.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import subprocess
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Deque, Dict, List, Optional, Tuple

import numpy as np

# ──────────────────────────────────────────────────────────────────────────────
# CONFIGURATION v2.1 (Plein Potentiel)
# ──────────────────────────────────────────────────────────────────────────────

FATMAN_VERSION = "v2.1.0"
FATMAN_PARAMS = {
    # Kalman adaptatif
    "kalman_q_floor": 0.05,
    "kalman_q_vol_factor": 0.12,
    "kalman_r": 4.0,
    # Variance EWMA
    "variance_decay": 0.94,
    # Savitzky-Golay
    "savgol_window": 5,
    "savgol_degree": 2,
    # Hodrick-Prescott
    "hp_window": 9,
    "hp_lambda": 100.0,
    # HMM Regimes
    "hmm_means": [0.9, -0.9, 0.0, 0.0],
    "hmm_sigmas": [0.6, 0.6, 0.35, 2.1],
    "hmm_stay": 0.92,
    # PELT Changepoint
    "changepoint_window": 12,
    "pelt_penalty": 7.0,
    # Quantile Forest
    "forest_seed": 1043,
    "forest_trees": 6,
    "forest_depth": 3,
    "leaf_capacity": 32,
    "min_leaf": 4,
    "forest_quantiles": [0.1, 0.9],
    # Gap Detection
    "flash_atr_multiple": 8.0,
    "news_spread_multiple": 3.0,
    # Legacy (compat v2.0)
    "ema_fast": 8,
    "ema_slow": 34,
    "atr_period": 14,
    "percentile_window": 50,
    "velocity_smooth": 5,
    "warmup_min_bars": 600,
    "neutral_force": 50.0,
    "force_range": [0.0, 100.0],
}

CURRENCIES = ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]

REGIMES = {
    "TREND_UP": "trend_up",
    "TREND_DOWN": "trend_down",
    "RANGE": "range",
    "CHOP": "chop",
    "UNKNOWN": "unknown",
}

GAP_TYPES = {
    "SESSION": "session_open",
    "WEEKEND": "weekend_gap",
    "NEWS": "news_event",
    "RECOVERY": "recovery_after_crash",
    "FLASH_CRASH": "flash_crash",
    "NONE": "none",
}

GAP_NAMES = ("none", "session_open", "weekend_gap", "news_event", "recovery_after_crash", "flash_crash")
GAP_FEATURES = ("elapsed_intervals", "weekend_crossed", "spread_ratio", "negative_excursion_atr", "recovering")

P = FATMAN_PARAMS

# ──────────────────────────────────────────────────────────────────────────────
# PRECOMPUTED FILTERS (Savitzky-Golay & Hodrick-Prescott)
# ──────────────────────────────────────────────────────────────────────────────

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

# ──────────────────────────────────────────────────────────────────────────────
# QUANTILE FOREST (Prequential, Fixed Random Trees, Empirical Leaf CDFs)
# ──────────────────────────────────────────────────────────────────────────────

def _partitions() -> Tuple[Tuple[Tuple[int, float]], ...]:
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

    def query(self, features: Tuple[float, float, float], target: float, commit: bool) -> Tuple[Optional[float], Optional[float]]:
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
            cumulative = 0.0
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
        return bounds[0], bounds[1]


# ──────────────────────────────────────────────────────────────────────────────
# PELT CHANGEPOINT DETECTION (Bounded, Penalized L2 Segment Cost)
# ──────────────────────────────────────────────────────────────────────────────

def last_pelt_break(values: List[float], penalty: float) -> int:
    """Last changepoint under penalized L2 segment cost (bounded PELT, min size 1)."""
    cost = [-penalty]
    last = [0]
    sums = [0.0]
    squares = [0.0]
    candidates = [0]
    for end, value in enumerate(values, 1):
        sums.append(sums[-1] + value)
        squares.append(squares[-1] + value * value)
        scored = []
        for start in candidates:
            sse = squares[end] - squares[start] - (sums[end] - sums[start]) ** 2 / (end - start)
            scored.append((cost[start] + max(0.0, sse), start))
        best, change = min(scored)
        cost.append(best + penalty)
        last.append(change)
        candidates = [i for c, i in scored if c <= cost[-1] + 1e-12]
        candidates.append(end)
    return last[-1]


# ──────────────────────────────────────────────────────────────────────────────
# HMM REGIME FILTER (4 States, Forward Algorithm)
# ──────────────────────────────────────────────────────────────────────────────

REGIME_NAMES = ("trend_up", "trend_down", "range", "chop")


def _forward(prior: Tuple[float, float, float, float], z: float, reset: bool) -> Tuple[float, float, float, float]:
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


# ──────────────────────────────────────────────────────────────────────────────
# GAP FEATURE EXTRACTION & XGBOOST CLASSIFIER
# ──────────────────────────────────────────────────────────────────────────────

class GapModel:
    """Native XGBoost model with training cutoff, class and feature schema pinned in the artifact."""

    def __init__(self, path: str):
        try:
            from xgboost import Booster
        except ImportError:
            raise RuntimeError("xgboost not installed — pip install xgboost")
        data = Path(path).read_bytes()
        self.sha256 = hashlib.sha256(data).hexdigest()
        self.booster = Booster()
        self.booster.load_model(bytearray(data))
        if self.booster.attr("fatman_classes") != ",".join(GAP_NAMES) or self.booster.feature_names != list(GAP_FEATURES):
            raise ValueError("incompatible gap-model classes or features")
        self.trained_through = int(self.booster.attr("fatman_trained_through"))

    def classify(self, when: int, features: Dict[str, float]) -> Optional[str]:
        if when <= self.trained_through:
            return None
        row = np.asarray([[features[f] for f in GAP_FEATURES]], dtype=np.float32)
        probs = self.booster.inplace_predict(row)[0]
        if len(probs) != len(GAP_NAMES) or not np.all(np.isfinite(probs)):
            raise ValueError("invalid gap-classifier output")
        return GAP_NAMES[int(np.argmax(probs))]


def extract_gap_features(
    bar: "Bar",
    prev_bar: Optional["Bar"],
    spread_median: float,
    atr: float,
    crash_recovery_mode: bool,
    bars_since_crash: int,
) -> Dict[str, float]:
    """Extract features for XGBoost gap classifier."""
    elapsed = 0
    weekend = 0
    if prev_bar:
        elapsed = (bar.bar_time - prev_bar.bar_time) / 3600.0  # hours
        # Weekend cross: Friday 21:00 UTC -> Sunday 21:00 UTC
        prev_dt = datetime.fromtimestamp(prev_bar.bar_time, tz=timezone.utc)
        curr_dt = datetime.fromtimestamp(bar.bar_time, tz=timezone.utc)
        if prev_dt.weekday() == 4 and prev_dt.hour >= 21:
            weekend = 1
        elif prev_dt.weekday() == 5:
            weekend = 1
        elif curr_dt.weekday() == 6 and curr_dt.hour <= 21:
            weekend = 1
    spread_ratio = (bar.spread_points * 0.00001) / max(spread_median, 1e-6)
    neg_excursion = 0.0
    if prev_bar and atr > 0:
        neg_excursion = max(0.0, (prev_bar.close - bar.low) / atr)
    recovering = 1.0 if crash_recovery_mode and bars_since_crash <= 3 else 0.0
    return {
        "elapsed_intervals": elapsed,
        "weekend_crossed": float(weekend),
        "spread_ratio": spread_ratio,
        "negative_excursion_atr": neg_excursion,
        "recovering": recovering,
    }


# ──────────────────────────────────────────────────────────────────────────────
# DATA STRUCTURES
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class Bar:
    """Barre OHLCV normalisée UTC."""
    bar_time: int
    bar_close_time: int
    bar_time_broker: int
    open: float
    high: float
    low: float
    close: float
    tick_volume: int
    spread_points: int
    broker_tz: str = "UTC+3"
    dst_active: bool = True


@dataclass
class CurrencyForce:
    """Force d'une devise avec métadonnées complètes v2.1."""
    currency: str
    value: float                    # 0-100 (quantile forest conditional)
    velocity: float                 # Savitzky-Golay dérivée 1ère
    raw_force: float                # (EMA8-EMA34)/ATR * 100 (legacy)
    ema_fast: float
    ema_slow: float
    atr: float
    warmup_ok: bool
    warmup_pct: float
    gap_flag: bool = False
    gap_type: str = GAP_TYPES["NONE"]
    event_tag: str = ""
    regime: str = REGIMES["UNKNOWN"]
    regime_prob: float = 0.25
    context_score: float = 50.0
    signal_id: int = 0
    signal_conf: float = 0.0
    # v2.1 adaptive
    kalman_level: float = 0.0
    kalman_gain: float = 0.0
    hp_trend: float = 0.0
    cycle: float = 0.0
    noise: float = 0.0
    force_q10: Optional[float] = None
    force_q90: Optional[float] = None
    pelt_break_age: Optional[int] = None
    fatman_version: str = FATMAN_VERSION
    fatman_params: str = field(default_factory=lambda: json.dumps(FATMAN_PARAMS))
    git_sha: str = ""
    param_hash: str = ""
    data_fingerprint: str = ""
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass
class ForcesSnapshot:
    """Snapshot complet des 8 forces à un instant T."""
    bar_time: int
    bar_time_utc: int
    forces: Dict[str, CurrencyForce]
    fatman_version: str = FATMAN_VERSION
    capture_latency_ms: int = 0


# ──────────────────────────────────────────────────────────────────────────────
# ADAPTIVE CURRENCY ENGINE (Single Currency, Single TF)
# ──────────────────────────────────────────────────────────────────────────────

class AdaptiveCurrencyEngine:
    """Moteur Fatman v2.1 adaptatif pour UNE devise."""

    # Class-level cached git_sha (computed once at import)
    _git_sha: Optional[str] = None

    @classmethod
    def _get_cached_git_sha(cls) -> str:
        if cls._git_sha is None:
            try:
                cls._git_sha = subprocess.check_output(
                    ["git", "rev-parse", "--short", "HEAD"],
                    cwd=Path(__file__).resolve().parents[2],
                    stderr=subprocess.DEVNULL,
                    timeout=2
                ).decode().strip()
            except Exception:
                cls._git_sha = "unknown"
        return cls._git_sha

    def __init__(self, currency: str, tf_seconds: int, gap_model: Optional[GapModel] = None):
        self.currency = currency
        self.tf_seconds = tf_seconds
        self.gap_model = gap_model

        # Kalman filter state
        self.level = None
        self.uncertainty = 1.0

        # Variance EWMA
        self.variance = 1.0

        # History buffers
        self.history: Deque[float] = deque(maxlen=P["hp_window"])
        self.returns: Deque[float] = deque(maxlen=P["changepoint_window"])

        # Filters
        self.forest = QuantileForest()

        # HMM
        self.probs = (0.25, 0.25, 0.25, 0.25)

        # Gap detection
        self.spread_median = 1.0
        self.crash_recovery_mode = False
        self.bars_since_crash = 0
        self.prev_bar: Optional[Bar] = None

        # Warmup
        self.bars_processed = 0

        # Legacy (compat)
        self.ema_fast_val = 0.0
        self.ema_slow_val = 0.0
        self.atr_val = 0.0
        self.ema_fast_init = False
        self.ema_slow_init = False
        self.atr_init = False
        self.prev_close = 0.0
        self.tr_buffer: Deque[float] = deque(maxlen=FATMAN_PARAMS["atr_period"])

    def _update_legacy(self, bar: Bar) -> Tuple[float, float, float]:
        """Update legacy EMA/ATR for backward compatibility."""
        alpha_fast = 2.0 / (FATMAN_PARAMS["ema_fast"] + 1.0)
        alpha_slow = 2.0 / (FATMAN_PARAMS["ema_slow"] + 1.0)
        alpha_atr = 1.0 / FATMAN_PARAMS["atr_period"]

        if not self.ema_fast_init:
            self.ema_fast_val = bar.close
            self.ema_fast_init = True
        else:
            self.ema_fast_val = alpha_fast * bar.close + (1 - alpha_fast) * self.ema_fast_val

        if not self.ema_slow_init:
            self.ema_slow_val = bar.close
            self.ema_slow_init = True
        else:
            self.ema_slow_val = alpha_slow * bar.close + (1 - alpha_slow) * self.ema_slow_val

        if not self.atr_init:
            self.prev_close = bar.close
            self.atr_init = True
            atr_val = 0.0
        else:
            tr = max(
                bar.high - bar.low,
                abs(bar.high - self.prev_close),
                abs(bar.low - self.prev_close)
            )
            self.tr_buffer.append(tr)
            if len(self.tr_buffer) < FATMAN_PARAMS["atr_period"]:
                atr_val = sum(self.tr_buffer) / len(self.tr_buffer)
            else:
                atr_val = alpha_atr * tr + (1 - alpha_atr) * self.atr_val
            self.atr_val = atr_val
            self.prev_close = bar.close

        return self.ema_fast_val, self.ema_slow_val, self.atr_val

    def process_bar(self, bar: Bar, raw_force: float, commit: bool = True) -> CurrencyForce:
        self.bars_processed += 1

        # Legacy indicators
        ema_fast, ema_slow, atr = self._update_legacy(bar)

        # Raw force normalization (legacy)
        if atr > 0:
            normalized_raw = (ema_fast - ema_slow) / atr * 100.0
        else:
            normalized_raw = 0.0

        # Kalman filter (adaptive process noise)
        delta = raw_force - self.history[-1] if self.history else 0.0
        sigma = math.sqrt(max(0.25, self.variance))
        z = max(-12.0, min(12.0, delta / sigma))

        # Variance update
        self.variance = P["variance_decay"] * self.variance + (1 - P["variance_decay"]) * delta ** 2

        # Process noise = f(vol regime)
        process_noise = P["kalman_q_floor"] + P["kalman_q_vol_factor"] * self.variance
        prior_error = self.uncertainty + process_noise
        gain = prior_error / (prior_error + P["kalman_r"])
        kalman_level = raw_force if self.level is None else self.level + gain * (raw_force - self.level)

        # History for filters
        new_history = (*self.history, raw_force)[-P["hp_window"]:]

        # Savitzky-Golay velocity + Hodrick-Prescott decomposition
        sg = new_history[-P["savgol_window"]:]
        w_level, w_deriv = _SG[len(sg)]
        smoothed = sum(a * b for a, b in zip(w_level, sg))
        velocity = sum(a * b for a, b in zip(w_deriv, sg))
        hp_trend = sum(a * b for a, b in zip(_HP[len(new_history)], new_history))
        cycle = smoothed - hp_trend
        noise = raw_force - smoothed

        # Returns for changepoint
        new_returns = (*self.returns, z)[-P["changepoint_window"]:]
        change = last_pelt_break(new_returns, P["pelt_penalty"])
        fresh_break = change > 0 and change == len(new_returns) - 1

        # HMM regime
        self.probs = _forward(self.probs, z, fresh_break)
        regime_idx = max(range(4), key=self.probs.__getitem__)
        regime = REGIME_NAMES[regime_idx]
        regime_prob = self.probs[regime_idx]

        # Quantile Forest
        force_q10, force_q90 = None, None
        if self.history:
            features = (self.history[-1], velocity, sigma)
            force_q10, force_q90 = self.forest.query(features, raw_force, commit)

        # Gap detection
        spread = bar.spread_points * 0.00001
        gap_features = extract_gap_features(
            bar, self.prev_bar, self.spread_median, atr,
            self.crash_recovery_mode, self.bars_since_crash
        )
        gap_flag = False
        gap_type = GAP_TYPES["NONE"]
        event_tag = ""

        # Rule-based gap detection (fallback if no XGBoost model)
        if self.prev_bar:
            time_diff = bar.bar_time - self.prev_bar.bar_time
            expected = self.tf_seconds

            if time_diff > expected * 2 and time_diff < 3600 * 12:
                gap_flag, gap_type, event_tag = True, GAP_TYPES["SESSION"], "SESSION_OPEN"
            elif time_diff > 3600 * 12:
                gap_flag, gap_type, event_tag = True, GAP_TYPES["WEEKEND"], "WEEKEND_GAP"
                self.crash_recovery_mode = True
                self.bars_since_crash = 0
            elif spread > self.spread_median * P["news_spread_multiple"] and bar.tick_volume > 0:
                gap_flag, gap_type, event_tag = True, GAP_TYPES["NEWS"], self._classify_news_event(bar)
            elif atr > 0 and (bar.high - bar.low) > atr * P["flash_atr_multiple"]:
                gap_flag, gap_type, event_tag = True, GAP_TYPES["FLASH_CRASH"], "FLASH_CRASH"

        # XGBoost override if model available
        if self.gap_model:
            xgb_gap = self.gap_model.classify(bar.bar_time, gap_features)
            if xgb_gap and xgb_gap != "none":
                gap_flag = True
                gap_type = xgb_gap
                event_tag = f"XGB_{xgb_gap.upper()}"

        # Crash recovery mode
        if self.crash_recovery_mode:
            self.bars_since_crash += 1
            if self.bars_since_crash <= 3:
                gap_flag = True
                gap_type = GAP_TYPES["RECOVERY"]
                event_tag = "RECOVERY"
            else:
                self.crash_recovery_mode = False

        if spread > 0:
            if self.spread_median == 0:
                self.spread_median = spread
            else:
                self.spread_median = 0.99 * self.spread_median + 0.01 * spread

        # Percentile rank (legacy warmup tracking)
        warmup_pct = min(1.0, self.bars_processed / FATMAN_PARAMS["warmup_min_bars"])
        warmup_ok = self.bars_processed >= FATMAN_PARAMS["warmup_min_bars"]

        # Versioning metadata
        git_sha = self._get_cached_git_sha()
        param_hash = hashlib.sha256(json.dumps(FATMAN_PARAMS, sort_keys=True).encode()).hexdigest()[:16]
        data_fp = hashlib.sha256(f"{bar.bar_time}:{raw_force}".encode()).hexdigest()[:16]

        force = CurrencyForce(
            currency=self.currency,
            value=raw_force,  # SDI force 0-100 passed through
            velocity=velocity,
            raw_force=normalized_raw,
            ema_fast=ema_fast,
            ema_slow=ema_slow,
            atr=atr,
            warmup_ok=warmup_ok,
            warmup_pct=warmup_pct,
            gap_flag=gap_flag,
            gap_type=gap_type,
            event_tag=event_tag,
            regime=regime,
            regime_prob=regime_prob,
            context_score=50.0,
            kalman_level=kalman_level,
            kalman_gain=gain,
            hp_trend=hp_trend,
            cycle=cycle,
            noise=noise,
            force_q10=force_q10,
            force_q90=force_q90,
            pelt_break_age=len(new_returns) - change if change else None,
            fatman_version=FATMAN_VERSION,
            git_sha=git_sha,
            param_hash=param_hash,
            data_fingerprint=data_fp,
        )

        if commit:
            self.history, self.returns = new_history, new_returns
            self.level, self.variance, self.uncertainty = kalman_level, self.variance, (1 - gain) * prior_error
            self.probs = self.probs
            self.prev_bar = bar

        return force

    def _classify_news_event(self, bar: Bar) -> str:
        hour = datetime.fromtimestamp(bar.bar_time, tz=timezone.utc).hour
        if hour == 12:
            return "US_MORNING_NEWS"
        elif hour == 13:
            return "US_FOMC_SPEECH"
        elif hour == 14:
            return "US_DATA"
        elif hour in [7, 8, 9]:
            return "EU_NEWS"
        elif hour in [23, 0, 1]:
            return "ASIA_NEWS"
        return "NEWS_UNKNOWN"

    def get_state(self) -> dict:
        return {
            "currency": self.currency,
            "bars_processed": self.bars_processed,
            "level": self.level,
            "variance": self.variance,
            "uncertainty": self.uncertainty,
            "history_len": len(self.history),
            "returns_len": len(self.returns),
            "probs": self.probs,
            "warmup_pct": min(1.0, self.bars_processed / FATMAN_PARAMS["warmup_min_bars"]),
            "warmup_ok": self.bars_processed >= FATMAN_PARAMS["warmup_min_bars"],
        }


# ──────────────────────────────────────────────────────────────────────────────
# MULTI-CURRENCY ENGINE PER TIMEFRAME
# ──────────────────────────────────────────────────────────────────────────────

class FatmanEngineV21:
    """Moteur Fatman v2.1 pour UN timeframe (mode SDI: forces déjà calculées par DLL)."""

    def __init__(self, tf_name: str, tf_seconds: int, gap_model_path: Optional[str] = None):
        self.tf_name = tf_name
        self.tf_seconds = tf_seconds
        self.version = FATMAN_VERSION
        self.params = FATMAN_PARAMS.copy()

        gap_model = None
        if gap_model_path and Path(gap_model_path).exists():
            gap_model = GapModel(gap_model_path)

        self.engines: Dict[str, AdaptiveCurrencyEngine] = {
            ccy: AdaptiveCurrencyEngine(ccy, tf_seconds, gap_model) for ccy in CURRENCIES
        }

    def process_sdi_forces(self, bar: Bar, sdi_forces: Dict[str, float]) -> ForcesSnapshot:
        """Traite les forces SDI reçues de l'EA pour une barre."""
        for engine in self.engines.values():
            engine.spread_median = max(engine.spread_median, bar.spread_points * 0.00001)

        forces = {}
        for ccy, engine in self.engines.items():
            raw_val = sdi_forces.get(ccy, 50.0)
            force_value = np.clip(raw_val, *self.params["force_range"])
            force = engine.process_bar(bar, force_value, commit=True)
            forces[ccy] = force

        return ForcesSnapshot(
            bar_time=bar.bar_time,
            bar_time_utc=bar.bar_time,
            forces=forces,
            fatman_version=self.version,
        )

    def get_all_states(self) -> Dict[str, dict]:
        return {ccy: eng.get_state() for ccy, eng in self.engines.items()}

    def is_fully_warmed(self) -> bool:
        return all(eng.bars_processed >= self.params["warmup_min_bars"] for eng in self.engines.values())

    def warmup_progress(self) -> float:
        return np.mean([min(1.0, eng.bars_processed / self.params["warmup_min_bars"]) for eng in self.engines.values()])


# ──────────────────────────────────────────────────────────────────────────────
# FACTORY MULTI-TF
# ──────────────────────────────────────────────────────────────────────────────

class FatmanFactoryV21:
    """Gère les 8 moteurs Fatman v2.1 (1 par TF)."""

    TF_SECONDS = {
        "m1": 60, "m5": 300, "m15": 900, "m30": 1800,
        "h1": 3600, "h4": 14400, "d1": 86400, "w1": 604800,
    }

    def __init__(self, gap_model_path: Optional[str] = None):
        self.engines: Dict[str, FatmanEngineV21] = {}
        for tf_name, tf_sec in self.TF_SECONDS.items():
            self.engines[tf_name] = FatmanEngineV21(tf_name, tf_sec, gap_model_path)

    def get(self, tf_name: str) -> FatmanEngineV21:
        return self.engines[tf_name]

    def process_all_tfs(self, bars: Dict[str, Bar], sdi_forces: Dict[str, float]) -> Dict[str, ForcesSnapshot]:
        results = {}
        for tf_name, engine in self.engines.items():
            bar = bars.get(tf_name)
            if bar:
                results[tf_name] = engine.process_sdi_forces(bar, sdi_forces)
        return results

    def all_warmed(self) -> bool:
        return all(eng.is_fully_warmed() for eng in self.engines.values())

    def overall_warmup_pct(self) -> float:
        return np.mean([eng.warmup_progress() for eng in self.engines.values()])


# ──────────────────────────────────────────────────────────────────────────────
# EXPORTS
# ──────────────────────────────────────────────────────────────────────────────

__all__ = [
    "FATMAN_VERSION",
    "FATMAN_PARAMS",
    "CURRENCIES",
    "REGIMES",
    "GAP_TYPES",
    "Bar",
    "CurrencyForce",
    "ForcesSnapshot",
    "FatmanEngineV21",
    "FatmanFactoryV21",
    "QuantileForest",
    "GapModel",
    "last_pelt_break",
    "extract_gap_features",
]


if __name__ == "__main__":
    print("Testing Fatman v2.1 Adaptive Core...")

    factory = FatmanFactoryV21()
    print(f"✅ Factory created with {len(factory.engines)} TFs")

    engine = factory.get("m15")
    print(f"✅ M15 engine: {engine.tf_name} ({engine.tf_seconds}s)")

    bar = Bar(
        bar_time=1701093600, bar_close_time=1701094500, bar_time_broker=1701093600,
        open=1.2650, high=1.2660, low=1.2640, close=1.2655,
        tick_volume=1000, spread_points=10
    )
    sdi = {ccy: 50.0 + np.random.randn() * 10 for ccy in CURRENCIES}
    snap = engine.process_sdi_forces(bar, sdi)

    print(f"✅ Snapshot: {len(snap.forces)} currencies")
    for ccy, f in snap.forces.items():
        print(f"   {ccy.upper()}: value={f.value:.1f}, velocity={f.velocity:.3f}, "
              f"regime={f.regime}({f.regime_prob:.2f}), q10={f.force_q10}, q90={f.force_q90}, "
              f"kalman={f.kalman_level:.1f}, hp_trend={f.hp_trend:.3f}, "
              f"gap={f.gap_flag}({f.gap_type}), warmup={f.warmup_pct:.1%}")

    print(f"✅ Warmup progress: {engine.warmup_progress():.1%}")
    print(f"✅ Version: {snap.fatman_version}")
    print(f"✅ Git SHA: {snap.forces['usd'].git_sha}")
    print(f"✅ Param hash: {snap.forces['usd'].param_hash}")
    print("\n🎉 Fatman v2.1 Adaptive Core OK!")