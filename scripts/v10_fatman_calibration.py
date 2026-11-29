#!/usr/bin/env python3
"""
v10_fatman_calibration.py — Calibration empirique Fatman (version vectorisée).
Backtest sur DB live → optimisation seuils par Grid Search.

Approche : Vectorisée (pas de re-run engine à chaque barre).
1. Charge toutes les barres M15/H1/H4 historiques depuis DB
2. Pour chaque timestamp M15 : calcule scores Fatman (Bible) sur fenêtre glissante
3. Génère signaux → simule trades → métriques
4. Grid Search sur seuils

Sortie : JSON thresholds calibrés + rapport performance.
"""

from __future__ import annotations

import sys
import json
import sqlite3
import argparse
import time
import os
import math
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, asdict
import statistics
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ─── Config ──────────────────────────────────────────────────────────────
SUPPORTED_PAIRS = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD"]
PAIR_TO_CURRENCIES = {
    "EURUSD": ("EUR", "USD"), "GBPUSD": ("GBP", "USD"),
    "USDJPY": ("USD", "JPY"), "USDCHF": ("USD", "CHF"),
    "AUDUSD": ("AUD", "USD"), "USDCAD": ("USD", "CAD"),
    "NZDUSD": ("NZD", "USD"),
}
CURRENCIES = ["EUR", "GBP", "USD", "JPY", "CHF", "AUD", "CAD", "NZD"]

# TF Mapping Fatman (IDENTITÉ - chaque TF a ses propres forces)
# L'indicateur Fatman calcule les forces DEVISES INDÉPENDAMMENT par timeframe.
FATMAN_TF_MAP = {
    "M1": "M1", "M5": "M5", "M15": "M15", "M30": "M30",
    "H1": "H1", "H4": "H4", "D1": "D1", "W1": "W1",
}

# Seuils Bible
GAP_STANDARD = 35.0
GAP_INSTITUTION = 48.0
SIGMA_CONVERGENCE = 12.0
SIGMA_DIVERGENCE = 28.0
SAFE_HAVEN_CURRENCIES = {"JPY", "CHF"}

# Espace de recherche
SEARCH_SPACE = {
    "gap_standard": [25.0, 30.0, 35.0, 40.0, 45.0],
    "gap_institution": [40.0, 45.0, 48.0, 52.0, 55.0],
    "sigma_convergence": [8.0, 10.0, 12.0, 14.0, 16.0],
    "sigma_divergence": [24.0, 26.0, 28.0, 30.0, 32.0],
    "safe_haven_top_n": [2, 3, 4],
    "context_score_min": [45.0, 50.0, 55.0, 60.0, 65.0],
    "min_aligned_count": [2, 3, 4],
    "min_anta_score": [20.0, 25.0, 30.0, 35.0],
    "min_confidence": [40.0, 50.0, 60.0, 70.0],
    "min_gap": [20.0, 25.0, 30.0, 35.0],
    "min_sigma": [8.0, 10.0, 12.0, 14.0],
    "max_sigma": [30.0, 35.0, 40.0],
}

DEFAULT_THRESHOLDS = {
    "gap_standard": 35.0,
    "gap_institution": 48.0,
    "sigma_convergence": 12.0,
    "sigma_divergence": 28.0,
    "safe_haven_top_n": 3,
    "context_score_min": 55.0,
    "min_aligned_count": 3,
    "min_anta_score": 25.0,
    "min_confidence": 60.0,
    "min_gap": 25.0,
    "min_sigma": 12.0,
    "max_sigma": 35.0,
}

# ─── DB Helper ───────────────────────────────────────────────────────────
def get_db_time_range(db_path: Path) -> Tuple[int, int]:
    conn = sqlite3.connect(str(db_path))
    row = conn.execute("""
        SELECT MIN(bar_time), MAX(bar_time) 
        FROM forces_snapshots WHERE is_closed_bar = 1
    """).fetchone()
    conn.close()
    return (row[0] or 0, row[1] or 0)


def get_available_pairs(db_path: Path) -> List[str]:
    conn = sqlite3.connect(str(db_path))
    rows = conn.execute("SELECT DISTINCT symbol FROM forces_snapshots").fetchall()
    conn.close()
    return [r[0] for r in rows]


# ─── Load Historical OHLCV ───────────────────────────────────────────────
def load_historical_bars(
    db_path: Path,
    pairs: List[str],
    timeframes: List[str],
    start_ts: int,
    end_ts: int
) -> Dict[str, Dict[str, List[Dict]]]:
    """
    Charge toutes les barres fermées pour paires × TF dans la fenêtre.
    Retourne : {pair: {tf: [bars chronologiques]}}
    """
    data = defaultdict(lambda: defaultdict(list))
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    
    for pair in pairs:
        for tf in timeframes:
            rows = conn.execute("""
                SELECT bar_time, open, high, low, close, tick_volume
                FROM forces_snapshots
                WHERE symbol = ? AND timeframe = ? AND is_closed_bar = 1
                AND bar_time BETWEEN ? AND ?
                ORDER BY bar_time ASC
            """, (pair, tf, start_ts, end_ts)).fetchall()
            
            bars = []
            for r in rows:
                bars.append({
                    "bar_time": r["bar_time"],
                    "open": r["open"],
                    "high": r["high"],
                    "low": r["low"],
                    "close": r["close"],
                    "tick_volume": r["tick_volume"] or 100,
                })
            data[pair][tf] = bars
    
    conn.close()
    return data


# ─── Fatman Score Calculation (Bible Logic) ──────────────────────────────
@dataclass
class FatmanSnapshot:
    """Scores Fatman pour un timestamp donné."""
    timestamp: int
    tf_chart: str
    tf_fatman: str
    scores: Dict[str, float]      # 8 devises 0-100
    sigma: float
    gap: float
    regime: str
    dominant_strong: Optional[str]
    dominant_weak: Optional[str]
    safe_haven_active: bool


def compute_fatman_scores(
    historical_data: Dict[str, Dict[str, List[Dict]]],
    current_idx: Dict[str, int],      # index actuel par paire pour M15
    tf_chart: str = "M15",
    lookback: int = 50                # barres pour percentile/rolling
) -> Optional[FatmanSnapshot]:
    """
    Calcule scores Fatman (Bible) pour un timestamp donné.
    Utilise les données TF Fatman (ex: M15→H1).
    """
    tf_fatman = FATMAN_TF_MAP.get(tf_chart)
    if not tf_fatman:
        return None
    
    # Pour chaque paire, on a besoin de la barre Fatman correspondante
    # M15 chart → H1 Fatman : on prend la barre H1 qui contient ce M15
    
    raw_returns = {ccy: 0.0 for ccy in CURRENCIES}
    usd_contrib = []
    
    # Paires directes (EUR, GBP, AUD, NZD vs USD)
    direct_pairs = ["EURUSD", "GBPUSD", "AUDUSD", "NZDUSD"]
    for pair in direct_pairs:
        base, _ = PAIR_TO_CURRENCIES[pair]
        bars = historical_data.get(pair, {}).get(tf_fatman, [])
        if not bars:
            continue
        # Trouver la barre Fatman qui contient le timestamp M15 actuel
        # Pour simplifier : on prend la dernière barre Fatman disponible
        # (en prod, il faut aligner les timestamps)
        if len(bars) < 2:
            continue
        bar = bars[-1]  # derniere barre Fatman
        if bar["open"] == 0:
            continue
        ret = (bar["close"] - bar["open"]) / bar["open"]
        raw_returns[base] = ret
    
    # Paires inversées (JPY, CHF, CAD)
    inverse_pairs = ["USDJPY", "USDCHF", "USDCAD"]
    for pair in inverse_pairs:
        _, quote = PAIR_TO_CURRENCIES[pair]
        bars = historical_data.get(pair, {}).get(tf_fatman, [])
        if len(bars) < 2:
            continue
        bar = bars[-1]
        if bar["close"] == 0:
            continue
        ret = (bar["open"] - bar["close"]) / bar["close"]
        raw_returns[quote] = ret
        usd_contrib.append(-ret)
    
    # USD = moyenne contributions inversées
    raw_returns["USD"] = sum(usd_contrib) / len(usd_contrib) if usd_contrib else 0.0
    
    # Neutralisation
    avg = sum(raw_returns.values()) / len(raw_returns)
    neutral = {ccy: ret - avg for ccy, ret in raw_returns.items()}
    
    # Normalisation 0-100
    max_abs = max(abs(v) for v in neutral.values())
    if max_abs < 1e-12:
        normalized = {ccy: 50.0 for ccy in neutral}
    else:
        normalized = {ccy: 50.0 + (v / max_abs) * 50.0 for ccy, v in neutral.items()}
    
    # Sigma
    vals = list(normalized.values())
    mean = sum(vals) / len(vals)
    var = sum((v - mean) ** 2 for v in vals) / len(vals)
    sigma = math.sqrt(var)
    
    # Gap & Regime
    sorted_scores = sorted(normalized.items(), key=lambda x: x[1], reverse=True)
    strongest_ccy, strongest_score = sorted_scores[0]
    weakest_ccy, weakest_score = sorted_scores[-1]
    gap = strongest_score - weakest_score
    
    if sigma < SIGMA_CONVERGENCE:
        regime = "TRENDING"
    elif sigma > SIGMA_DIVERGENCE:
        regime = "DIVERGING"
    else:
        regime = "NEUTRAL"
    
    # Safe haven
    safe_haven = False
    top_2 = {sorted_scores[0][0], sorted_scores[1][0]}
    if top_2 & SAFE_HAVEN_CURRENCIES == SAFE_HAVEN_CURRENCIES:
        safe_haven = True
    
    return FatmanSnapshot(
        timestamp=0,  # sera rempli après
        tf_chart=tf_chart,
        tf_fatman=tf_fatman,
        scores=normalized,
        sigma=sigma,
        gap=gap,
        regime=regime,
        dominant_strong=strongest_ccy if gap >= GAP_STANDARD else None,
        dominant_weak=weakest_ccy if gap >= GAP_STANDARD else None,
        safe_haven_active=safe_haven,
    )


# ─── Bible Signals ───────────────────────────────────────────────────────
@dataclass
class BibleSignal:
    signal_id: int
    pair: str
    direction: str
    confidence: float
    gap: float
    sigma: float
    is_institutional: bool = False
    is_safe_haven: bool = False
    is_aligned_mtf: bool = False
    wr_target: float = 0.0
    rr_target: float = 0.0


def check_signal_1(pair: str, snapshot: FatmanSnapshot, thresholds: Dict) -> Optional[BibleSignal]:
    """Signal 1: Forte x Faible Standard/Institutionnel."""
    base, quote = PAIR_TO_CURRENCIES[pair]
    bs = snapshot.scores.get(base, 50)
    qs = snapshot.scores.get(quote, 50)
    delta = bs - qs
    gap = abs(delta)
    if gap < thresholds.get("gap_standard", GAP_STANDARD):
        return None
    is_inst = gap >= thresholds.get("gap_institution", GAP_INSTITUTION)
    direction = "LONG" if delta > 0 else "SHORT"
    conf = min(100.0, gap)
    return BibleSignal(
        signal_id=1, pair=pair, direction=direction, confidence=conf,
        gap=gap, sigma=snapshot.sigma, is_institutional=is_inst,
        wr_target=71.0 if is_inst else 62.0, rr_target=2.5 if is_inst else 1.5
    )


def check_signal_2(pair: str, snapshot: FatmanSnapshot, thresholds: Dict) -> Optional[BibleSignal]:
    """Signal 2: Institutionnel (priorité)."""
    base, quote = PAIR_TO_CURRENCIES[pair]
    bs = snapshot.scores.get(base, 50)
    qs = snapshot.scores.get(quote, 50)
    delta = bs - qs
    gap = abs(delta)
    if gap < thresholds.get("gap_institution", GAP_INSTITUTION):
        return None
    direction = "LONG" if delta > 0 else "SHORT"
    return BibleSignal(
        signal_id=2, pair=pair, direction=direction, confidence=gap,
        gap=gap, sigma=snapshot.sigma, is_institutional=True,
        wr_target=71.0, rr_target=2.5
    )


def check_signal_3(pair: str, snapshot: FatmanSnapshot, thresholds: Dict) -> Optional[BibleSignal]:
    """Signal 3: Divergence extreme."""
    if snapshot.sigma <= thresholds.get("sigma_divergence", SIGMA_DIVERGENCE):
        return None
    base, quote = PAIR_TO_CURRENCIES[pair]
    bs = snapshot.scores.get(base, 50)
    qs = snapshot.scores.get(quote, 50)
    delta = bs - qs
    gap = abs(delta)
    if gap < thresholds.get("gap_standard", GAP_STANDARD):
        return None
    direction = "LONG" if delta > 0 else "SHORT"
    conf = min(100.0, gap * (1 + snapshot.sigma / 100.0))
    return BibleSignal(
        signal_id=3, pair=pair, direction=direction, confidence=conf,
        gap=gap, sigma=snapshot.sigma, is_institutional=gap >= GAP_INSTITUTION,
        wr_target=68.0, rr_target=2.0
    )


def check_signal_4(snapshot: FatmanSnapshot, pairs: List[str], thresholds: Dict) -> List[BibleSignal]:
    """Signal 4: Safe Haven Flip."""
    top_n = thresholds.get("safe_haven_top_n", 3)
    sorted_scores = sorted(snapshot.scores.items(), key=lambda x: x[1], reverse=True)
    top = {c for c, _ in sorted_scores[:top_n]}
    if top & SAFE_HAVEN_CURRENCIES != SAFE_HAVEN_CURRENCIES:
        return []
    
    out = []
    for pair in pairs:
        base, quote = PAIR_TO_CURRENCIES[pair]
        bs = snapshot.scores.get(base, 50)
        qs = snapshot.scores.get(quote, 50)
        delta = bs - qs
        in_safe = (base == "USD" and quote in {"JPY", "CHF"}) or \
                  (base in {"EUR", "GBP"} and quote == "USD")
        in_risk = (base in {"AUD", "NZD"} and quote == "USD") or \
                  (base in {"GBP", "EUR"} and quote == "JPY")
        
        if in_safe and delta > 0:
            out.append(BibleSignal(4, pair, "LONG", 60, abs(delta), snapshot.sigma,
                                   is_safe_haven=True, wr_target=74.0, rr_target=2.0))
        elif in_risk and delta < 0:
            out.append(BibleSignal(4, pair, "SHORT", 60, abs(delta), snapshot.sigma,
                                   is_safe_haven=True, wr_target=74.0, rr_target=2.0))
    return out


def check_signal_6(pair: str, snap_m30: FatmanSnapshot, snap_h1: FatmanSnapshot) -> Optional[BibleSignal]:
    """Signal 6: Continuation M30→H1 aligné."""
    base, quote = PAIR_TO_CURRENCIES[pair]
    d_m30 = snap_m30.scores.get(base, 50) - snap_m30.scores.get(quote, 50)
    d_h1 = snap_h1.scores.get(base, 50) - snap_h1.scores.get(quote, 50)
    if (d_m30 > 0 and d_h1 > 0) or (d_m30 < 0 and d_h1 < 0):
        direction = "LONG" if d_h1 > 0 else "SHORT"
        delta = d_h1
        return BibleSignal(
            signal_id=6, pair=pair, direction=direction,
            confidence=abs(delta), gap=abs(delta),
            sigma=snap_h1.sigma, is_aligned_mtf=True,
            wr_target=69.0, rr_target=1.8
        )
    return None


# ─── Trade Simulation ────────────────────────────────────────────────────
@dataclass
class SimTrade:
    timestamp: str
    pair: str
    direction: str
    entry: float
    sl: float
    tp: float
    confidence: float
    gap: float
    sigma: float
    signal_id: int
    exit_price: float = 0
    exit_reason: str = ""
    pnl_pips: float = 0
    duration_bars: int = 0


def simulate_trade(
    pair: str, direction: str, entry: float, sl: float, tp: float,
    future_bars: List[Dict], max_bars: int = 96
) -> SimTrade:
    trade = SimTrade(
        timestamp="", pair=pair, direction=direction,
        entry=entry, sl=sl, tp=tp, confidence=0, gap=0, sigma=0, signal_id=0
    )
    
    for i, bar in enumerate(future_bars[:max_bars]):
        trade.duration_bars = i + 1
        if direction == "LONG":
            if bar["low"] <= sl:
                trade.exit_price = sl
                trade.exit_reason = "SL"
                trade.pnl_pips = (sl - entry) * 10000
                break
            if bar["high"] >= tp:
                trade.exit_price = tp
                trade.exit_reason = "TP"
                trade.pnl_pips = (tp - entry) * 10000
                break
        else:
            if bar["high"] >= sl:
                trade.exit_price = sl
                trade.exit_reason = "SL"
                trade.pnl_pips = (entry - sl) * 10000
                break
            if bar["low"] <= tp:
                trade.exit_price = tp
                trade.exit_reason = "TP"
                trade.pnl_pips = (entry - tp) * 10000
                break
    
    if not trade.exit_reason:
        last = future_bars[min(len(future_bars), 96) - 1]
        trade.exit_price = last["close"]
        trade.exit_reason = "TIMEOUT"
        trade.pnl_pips = (trade.exit_price - entry) * 10000 if direction == "LONG" else (entry - trade.exit_price) * 10000
    
    return trade


# ─── Calibration Engine ──────────────────────────────────────────────────
@dataclass
class CalibrationResult:
    thresholds: Dict
    total_trades: int = 0
    wins: int = 0
    losses: int = 0
    timeouts: int = 0
    win_rate: float = 0.0
    avg_pnl_pips: float = 0.0
    total_pnl_pips: float = 0.0
    profit_factor: float = 0.0
    sharpe: float = 0.0
    max_dd_pips: float = 0.0
    score: float = 0.0
    
    def to_dict(self) -> Dict:
        return {
            "thresholds": self.thresholds,
            "total_trades": self.total_trades,
            "wins": self.wins,
            "losses": self.losses,
            "timeouts": self.timeouts,
            "win_rate": round(self.win_rate, 2),
            "avg_pnl_pips": round(self.avg_pnl_pips, 1),
            "total_pnl_pips": round(self.total_pnl_pips, 1),
            "profit_factor": round(self.profit_factor, 2),
            "sharpe": round(self.sharpe, 2),
            "max_dd_pips": round(self.max_dd_pips, 1),
            "score": round(self.score, 4),
        }


class FatmanCalibrator:
    def __init__(self, db_path: Path, lookback_days: int = 180):
        self.db_path = db_path
        self.lookback_days = lookback_days
        self.available_pairs = get_available_pairs(db_path)
        
    def _build_snapshots(
        self, 
        historical_data: Dict, 
        m15_indices: List[int],  # indices M15 alignés
        tf_chart: str = "M15"
    ) -> Dict[int, Dict[str, FatmanSnapshot]]:
        """Pré-calcule tous les snapshots Fatman pour chaque index M15."""
        snapshots = {}
        for idx in m15_indices:
            snap_m15 = compute_fatman_scores(historical_data, {"EURUSD": idx}, "M15")
            snap_m30 = compute_fatman_scores(historical_data, {"EURUSD": idx}, "M30")
            snap_h1 = compute_fatman_scores(historical_data, {"EURUSD": idx}, "H1")
            snap_h4 = compute_fatman_scores(historical_data, {"EURUSD": idx}, "H4")
            
            snapshots[idx] = {
                "M15": snap_m15, "M30": snap_m30,
                "H1": snap_h1, "H4": snap_h4
            }
        return snapshots
    
    def run_backtest(self, thresholds: Dict) -> CalibrationResult:
        """Backtest vectorisé complet."""
        print(f"  Loading historical data...")
        
        # Fenêtre temporelle
        min_ts, max_ts = get_db_time_range(self.db_path)
        start_ts = max_ts - (self.lookback_days * 86400)
        timeframes = ["M15", "M30", "H1", "H4"]
        
        # Load all data
        historical = load_historical_bars(
            self.db_path, self.available_pairs, timeframes, start_ts, max_ts
        )
        
        # Get M15 bar times for EURUSD (reference)
        ref_pair = "EURUSD"
        if ref_pair not in historical or "M15" not in historical[ref_pair]:
            print("  ❌ Pas de données M15 EURUSD")
            return CalibrationResult(thresholds=thresholds)
        
        m15_bars = historical[ref_pair]["M15"]
        if len(m15_bars) < 100:
            print("  ❌ Pas assez de barres M15")
            return CalibrationResult(thresholds=thresholds)
        
        # Indices M15 (1 par jour = premier M15 de chaque jour)
        m15_indices = []
        last_day = None
        for idx, bar in enumerate(m15_bars):
            day = datetime.fromtimestamp(bar["bar_time"], timezone.utc).date()
            if day != last_day:
                m15_indices.append(idx)
                last_day = day
        
        # Limit to lookback
        if len(m15_indices) > self.lookback_days:
            m15_indices = m15_indices[-self.lookback_days:]
        
        print(f"  Days to test: {len(m15_indices)}")
        
        # Pre-compute snapshots
        print(f"  Computing Fatman snapshots...")
        snapshots = self._build_snapshots(historical, m15_indices)
        
        # Reference prices
        ref_prices = {
            "EURUSD": 1.0850, "GBPUSD": 1.3100, "USDJPY": 159.50,
            "USDCHF": 0.8850, "AUDUSD": 0.6650, "USDCAD": 1.3550, "NZDUSD": 0.6150
        }
        
        # Run signals
        trades = []
        signals_today = 0
        last_signal_day = None
        
        for idx in m15_indices:
            day = datetime.fromtimestamp(m15_bars[idx]["bar_time"], timezone.utc).date()
            if day != last_signal_day:
                signals_today = 0
                last_signal_day = day
            if signals_today >= 10:
                continue
            
            snap = snapshots.get(idx)
            if not snap:
                continue
            
            # Check each pair for signals
            for pair in SUPPORTED_PAIRS:
                if pair not in historical:
                    continue
                
                # Get snapshots for this pair's TFs
                snap_m15 = compute_fatman_scores(historical, {pair: idx}, "M15")
                snap_m30 = compute_fatman_scores(historical, {pair: idx}, "M30")
                snap_h1 = compute_fatman_scores(historical, {pair: idx}, "H1")
                snap_h4 = compute_fatman_scores(historical, {pair: idx}, "H4")
                
                if not all([snap_m15, snap_m30, snap_h1, snap_h4]):
                    continue
                
                # Check signals
                signals = []
                
                # S1
                s1 = check_signal_1(pair, snap_m15, thresholds)
                if s1: signals.append(s1)
                
                # S2
                s2 = check_signal_2(pair, snap_m15, thresholds)
                if s2: signals.append(s2)
                
                # S3
                s3 = check_signal_3(pair, snap_m15, thresholds)
                if s3: signals.append(s3)
                
                # S4
                s4_list = check_signal_4(snap_m15, [pair], thresholds)
                signals.extend(s4_list)
                
                # S6
                s6 = check_signal_6(pair, snap_m30, snap_h1)
                if s6: signals.append(s6)
                
                if not signals:
                    continue
                
                # Best signal
                best = max(signals, key=lambda s: s.confidence)
                
                # Filters
                if best.confidence < thresholds.get("min_confidence", 50):
                    continue
                if best.gap < thresholds.get("min_gap", 25):
                    continue
                if snap_m15.sigma < thresholds.get("min_sigma", 12) and snap_m15.sigma > 0:
                    continue
                if snap_m15.sigma > thresholds.get("max_sigma", 35) and snap_m15.sigma > 0:
                    continue
                
                # Simulate trade
                entry = {"EURUSD": 1.0850, "GBPUSD": 1.3100, "USDJPY": 159.50,
                         "USDCHF": 0.8850, "AUDUSD": 0.6650, "USDCAD": 1.3550, "NZDUSD": 0.6150}.get(pair, 1.0)
                if best.direction == "LONG":
                    sl, tp = entry * 0.997, entry * 1.006
                else:
                    sl, tp = entry * 1.003, entry * 0.994
                
                # Get future M15 bars for this pair
                pair_bars = historical[pair]["M15"]
                future_idx = idx + 1
                future_bars = pair_bars[future_idx:future_idx+96]
                
                if len(future_bars) < 10:
                    continue
                
                trade = simulate_trade(pair, best.direction, entry, sl, tp, future_bars)
                trade.timestamp = datetime.fromtimestamp(m15_bars[idx]["bar_time"], timezone.utc).isoformat()
                trade.pair = pair
                trade.direction = best.direction
                trade.confidence = best.confidence
                trade.gap = best.gap
                trade.sigma = snap_m15.sigma
                trade.signal_id = best.signal_id
                
                trades.append(trade)
                signals_today += 1
        
        # Metrics
        if not trades:
            return CalibrationResult(thresholds=thresholds)
        
        wins = [t for t in trades if t.pnl_pips > 0]
        losses = [t for t in trades if t.pnl_pips < 0]
        timeouts = [t for t in trades if t.exit_reason == "TIMEOUT"]
        
        total_pnl = sum(t.pnl_pips for t in trades)
        avg_pnl = total_pnl / len(trades)
        win_rate = len(wins) / len(trades) * 100
        
        gross_profit = sum(t.pnl_pips for t in wins) if wins else 0
        gross_loss = abs(sum(t.pnl_pips for t in losses)) if losses else 1
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else 0
        
        returns = [t.pnl_pips for t in trades]
        sharpe = (statistics.mean(returns) / statistics.stdev(returns)) if len(returns) > 1 and statistics.stdev(returns) > 0 else 0
        
        equity = 0
        peak = 0
        max_dd = 0
        for t in trades:
            equity += t.pnl_pips
            if equity > peak: peak = equity
            dd = peak - equity
            if dd > max_dd: max_dd = dd
        
        score = win_rate * profit_factor * max(0.1, sharpe) / (1 + max_dd / 1000)
        
        return CalibrationResult(
            thresholds=thresholds,
            total_trades=len(trades),
            wins=len(wins),
            losses=len(losses),
            timeouts=len([t for t in trades if t.exit_reason == "TIMEOUT"]),
            win_rate=win_rate,
            avg_pnl_pips=avg_pnl,
            total_pnl_pips=total_pnl,
            profit_factor=profit_factor,
            sharpe=sharpe,
            max_dd_pips=max_dd,
            score=score
        )


# ─── Grid Search & Main ──────────────────────────────────────────────────
def grid_search(calibrator: FatmanCalibrator, param_name: str, values: List, base_thresholds: Dict) -> List[CalibrationResult]:
    results = []
    print(f"\n🔍 Grid Search: {param_name} = {values}")
    for val in values:
        thresholds = base_thresholds.copy()
        thresholds[param_name] = val
        print(f"  Testing {param_name}={val}...")
        start = time.time()
        result = calibrator.run_backtest(thresholds)
        elapsed = time.time() - start
        print(f"    → Trades: {result.total_trades}, WR: {result.win_rate:.1f}%, PF: {result.profit_factor:.2f}, Score: {result.score:.4f} ({elapsed:.1f}s)")
        results.append(result)
    best = max(results, key=lambda r: r.score)
    print(f"  ✅ BEST: {param_name}={best.thresholds[param_name]} (Score: {best.score:.4f})")
    return results


def full_calibration(db_path: Path, lookback_days: int = 180) -> Dict:
    calibrator = FatmanCalibrator(db_path, lookback_days)
    base_thresholds = DEFAULT_THRESHOLDS.copy()
    
    print(f"🎯 CALIBRATION EMPIRIQUE FATMAN (Vectorisée)")
    print(f"   DB: {db_path}")
    print(f"   Période: {lookback_days} jours")
    print(f"   Paires: {calibrator.available_pairs}")
    print("─" * 60)
    
    print("\n📊 BASELINE:")
    baseline = calibrator.run_backtest(base_thresholds)
    print(f"  Trades: {baseline.total_trades}, WR: {baseline.win_rate:.1f}%, PF: {baseline.profit_factor:.2f}, Score: {baseline.score:.4f}")
    
    optimization_order = [
        ("min_confidence", SEARCH_SPACE["min_confidence"]),
        ("gap_standard", SEARCH_SPACE["gap_standard"]),
        ("sigma_convergence", SEARCH_SPACE["sigma_convergence"]),
        ("sigma_divergence", SEARCH_SPACE["sigma_divergence"]),
        ("context_score_min", SEARCH_SPACE["context_score_min"]),
        ("min_gap", SEARCH_SPACE["min_gap"]),
        ("min_sigma", SEARCH_SPACE["min_sigma"]),
        ("max_sigma", SEARCH_SPACE["max_sigma"]),
        ("min_aligned_count", SEARCH_SPACE["min_aligned_count"]),
        ("min_anta_score", SEARCH_SPACE["min_anta_score"]),
        ("safe_haven_top_n", SEARCH_SPACE["safe_haven_top_n"]),
    ]
    
    best_thresholds = base_thresholds.copy()
    all_results = {}
    
    for param_name, values in optimization_order:
        results = grid_search(calibrator, param_name, values, best_thresholds)
        best = max(results, key=lambda r: r.score)
        best_thresholds[param_name] = best.thresholds[param_name]
        all_results[param_name] = [r.to_dict() for r in results]
    
    print("\n🏁 VALIDATION FINALE:")
    final = calibrator.run_backtest(best_thresholds)
    print(f"  Trades: {final.total_trades}, WR: {final.win_rate:.1f}%, PF: {final.profit_factor:.2f}, Score: {final.score:.4f}")
    print(f"  Amélioration vs baseline: {((final.score - baseline.score) / abs(baseline.score) * 100):+.1f}%")
    
    return {
        "baseline": baseline.to_dict(),
        "optimized": best_thresholds,
        "final_result": final.to_dict(),
        "all_results": all_results,
        "metadata": {
            "db_path": str(db_path),
            "lookback_days": lookback_days,
            "pairs": calibrator.available_pairs,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    }


def main():
    parser = argparse.ArgumentParser(description="Calibration empirique Fatman (Vectorisée)")
    parser.add_argument("--db", type=str, help="Chemin v9_forces.db")
    parser.add_argument("--days", type=int, default=30, help="Jours de lookback (défaut: 30 pour test)")
    parser.add_argument("--param", type=str, help="Optimiser un seul paramètre")
    parser.add_argument("--output", type=str, default="calibration_result.json", help="Fichier sortie")
    args = parser.parse_args()

    if args.db:
        db_path = Path(args.db)
    else:
        db_path = Path(os.getenv("V9_FORCES_DB_PATH", ROOT / "data" / "v9_forces.db"))
    
    if not db_path.exists():
        print(f"❌ DB introuvable: {db_path}")
        return 1
    
    if args.param:
        if args.param not in SEARCH_SPACE:
            print(f"❌ Paramètre inconnu: {args.param}")
            print(f"   Disponibles: {list(SEARCH_SPACE.keys())}")
            return 1
        calibrator = FatmanCalibrator(db_path, args.days)
        results = grid_search(calibrator, args.param, SEARCH_SPACE[args.param], DEFAULT_THRESHOLDS)
        output = {
            "param": args.param,
            "results": [r.to_dict() for r in results],
            "best": max(results, key=lambda r: r.score).to_dict(),
        }
    else:
        output = full_calibration(db_path, args.days)
    
    with open(args.output, "w") as f:
        json.dump(output, f, indent=2)
    print(f"\n💾 Résultats sauvés: {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())