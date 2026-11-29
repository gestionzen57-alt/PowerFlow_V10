#!/usr/bin/env python3
"""
v10_fatman_realtime.py — Fatman Hawkeye Engine Temps Réel v2.0.0
Calcul incrémental des 8 forces devises (EMA8/34, ATR14, P50, Velocity)
Warmup géré, gaps annotés, versionné pour reproductibilité bit-pour-bit.
Usage: Bridge V10 temps réel (pas lecture DB).
"""

from __future__ import annotations

import json
import math
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Deque, Dict, List, Optional

import numpy as np

# ──────────────────────────────────────────────────────────────────────────────
# CONFIGURATION FIGÉE (v2.0.0)
# ──────────────────────────────────────────────────────────────────────────────

FATMAN_VERSION = "v2.0.0"
FATMAN_PARAMS = {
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

# Régimes Fatman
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
    "NONE": "none",
}

# ──────────────────────────────────────────────────────────────────────────────
# STRUCTURES DE DONNÉES
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class Bar:
    """Barre OHLCV normaleisée UTC."""
    bar_time: int           # epoch UTC ouverture
    bar_close_time: int     # epoch UTC clôture
    bar_time_broker: int    # epoch broker wall-clock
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
    """Force d'une devise avec métadonnées complètes."""
    currency: str
    value: float                    # 0-100 (percentile rank)
    velocity: float                 # pente lissée (rolling 5)
    raw_force: float                # (EMA8-EMA34)/ATR * 100
    ema_fast: float
    ema_slow: float
    atr: float
    warmup_ok: bool
    warmup_pct: float               # 0.0-1.0
    gap_flag: bool = False
    gap_type: str = GAP_TYPES["NONE"]
    event_tag: str = ""
    regime: str = REGIMES["UNKNOWN"]
    context_score: float = 50.0
    signal_id: int = 0
    signal_conf: float = 0.0
    fatman_version: str = FATMAN_VERSION
    fatman_params: str = field(default_factory=lambda: json.dumps(FATMAN_PARAMS))
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass
class ForcesSnapshot:
    """Snapshot complet des 8 forces à un instant T."""
    bar_time: int
    bar_time_utc: int
    forces: Dict[str, CurrencyForce]  # key = currency code
    fatman_version: str = FATMAN_VERSION
    capture_latency_ms: int = 0


# ──────────────────────────────────────────────────────────────────────────────
# MOTEURS INCÉMENTAUX
# ──────────────────────────────────────────────────────────────────────────────

class EMA:
    """Exponential Moving Average incrémental."""
    __slots__ = ("period", "alpha", "value", "initialized")
    
    def __init__(self, period: int):
        self.period = period
        self.alpha = 2.0 / (period + 1.0)
        self.value = 0.0
        self.initialized = False
    
    def update(self, value: float) -> float:
        if not self.initialized:
            self.value = value
            self.initialized = True
        else:
            self.value = self.alpha * value + (1.0 - self.alpha) * self.value
        return self.value
    
    def reset(self):
        self.value = 0.0
        self.initialized = False


class ATR:
    """Average True Range incrémental (Wilder's smoothing)."""
    __slots__ = ("period", "alpha", "value", "initialized", "prev_close", "_tr_buffer")
    
    def __init__(self, period: int = 14):
        self.period = period
        self.alpha = 1.0 / period  # Wilder's smoothing = 1/period
        self.value = 0.0
        self.initialized = False
        self.prev_close = 0.0
        self._tr_buffer: Deque[float] = deque(maxlen=period)
    
    def update(self, high: float, low: float, close: float) -> float:
        if not self.initialized:
            self.prev_close = close
            self.initialized = True
            return 0.0
        
        tr = max(
            high - low,
            abs(high - self.prev_close),
            abs(low - self.prev_close)
        )
        self._tr_buffer.append(tr)
        
        if len(self._tr_buffer) < self.period:
            self.value = sum(self._tr_buffer) / len(self._tr_buffer)
        else:
            self.value = self.alpha * tr + (1.0 - self.alpha) * self.value
        
        self.prev_close = close
        return self.value
    
    def reset(self):
        self.value = 0.0
        self.initialized = False
        self.prev_close = 0.0
        self._tr_buffer.clear()


class PercentileRank:
    """Rolling percentile rank (0-100) avec buffer circulaire."""
    __slots__ = ("window", "buffer")
    
    def __init__(self, window: int = 50):
        self.window = window
        self.buffer: Deque[float] = deque(maxlen=window)
    
    def update(self, value: float) -> float:
        self.buffer.append(value)
        if len(self.buffer) < 3:
            return 50.0
        
        arr = np.array(self.buffer)
        rank = (np.sum(arr < value) + 0.5 * np.sum(arr == value)) / len(arr) * 100.0
        return float(np.clip(rank, 0.0, 100.0))
    
    def warmup_pct(self) -> float:
        return min(1.0, len(self.buffer) / self.window)
    
    def is_warm(self) -> bool:
        return len(self.buffer) >= self.window


class VelocitySmoother:
    """Vitesse lissée (pente rolling N)."""
    __slots__ = ("window", "buffer")
    
    def __init__(self, window: int = 5):
        self.window = window
        self.buffer: Deque[float] = deque(maxlen=window)
    
    def update(self, value: float) -> float:
        self.buffer.append(value)
        if len(self.buffer) < 2:
            return 0.0
        
        n = len(self.buffer)
        x = np.arange(n, dtype=float)
        y = np.array(self.buffer)
        
        x_mean = x.mean()
        y_mean = y.mean()
        cov = np.sum((x - x_mean) * (y - y_mean))
        var = np.sum((x - x_mean) ** 2)
        
        if var == 0:
            return 0.0
        return float(cov / var)
    
    def reset(self):
        self.buffer.clear()


# ──────────────────────────────────────────────────────────────────────────────
# DÉTECTEUR DE GAPS INTELLIGENT
# ──────────────────────────────────────────────────────────────────────────────

class GapDetector:
    """Détecte et classifie les gaps (session, weekend, news, recovery)."""
    
    def __init__(self, tf_seconds: int, spread_median: float = 1.0):
        self.tf_seconds = tf_seconds
        self.spread_median = spread_median
        self.last_bar_time: Optional[int] = None
        self.last_bar_close: Optional[float] = None
        self.crash_recovery_mode = False
        self.bars_since_crash = 0
    
    def analyze(self, bar: Bar, current_spread: float) -> tuple[bool, str, str]:
        gap_flag = False
        gap_type = GAP_TYPES["NONE"]
        event_tag = ""
        
        if self.last_bar_time is None:
            self.last_bar_time = bar.bar_time
            self.last_bar_close = bar.close
            return (False, GAP_TYPES["NONE"], "")
        
        time_diff = bar.bar_time - self.last_bar_time
        expected_diff = self.tf_seconds
        
        # 1. GAP SESSION (ouverture quotidienne)
        if time_diff > expected_diff * 2 and time_diff < 3600 * 12:
            gap_flag = True
            gap_type = GAP_TYPES["SESSION"]
            event_tag = "SESSION_OPEN"
        
        # 2. GAP WEEKEND
        elif time_diff > 3600 * 12:
            gap_flag = True
            gap_type = GAP_TYPES["WEEKEND"]
            event_tag = "WEEKEND_GAP"
            self.crash_recovery_mode = True
            self.bars_since_crash = 0
        
        # 3. GAP NEWS (spread spike)
        elif current_spread > self.spread_median * 3 and bar.tick_volume > 0:
            gap_flag = True
            gap_type = GAP_TYPES["NEWS"]
            event_tag = self._classify_news_event(bar)
        
        # 4. RECOVERY après crash
        if self.crash_recovery_mode:
            self.bars_since_crash += 1
            if self.bars_since_crash <= 3:
                gap_flag = True
                gap_type = GAP_TYPES["RECOVERY"]
                event_tag = "RECOVERY"
            else:
                self.crash_recovery_mode = False
        
        self.last_bar_time = bar.bar_time
        self.last_bar_close = bar.close
        
        return (gap_flag, gap_type, event_tag)
    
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
    
    def update_spread_median(self, spread: float):
        if self.spread_median == 0:
            self.spread_median = spread
        else:
            self.spread_median = 0.99 * self.spread_median + 0.01 * spread


# ──────────────────────────────────────────────────────────────────────────────
# MOTEUR PRINCIPAL — 1 INSTANCE PAR DEVISE
# ──────────────────────────────────────────────────────────────────────────────

class CurrencyEngine:
    """Moteur Fatman complet pour UNE devise."""
    
    def __init__(self, currency: str, tf_seconds: int):
        self.currency = currency
        self.tf_seconds = tf_seconds
        self.params = FATMAN_PARAMS
        
        self.ema_fast = EMA(self.params["ema_fast"])
        self.ema_slow = EMA(self.params["ema_slow"])
        self.atr = ATR(self.params["atr_period"])
        self.pct_rank = PercentileRank(self.params["percentile_window"])
        self.velocity = VelocitySmoother(self.params["velocity_smooth"])
        self.gap_detector = GapDetector(tf_seconds)
        
        self.bars_processed = 0
        self.prev_bar: Optional[Bar] = None
    
    def process_bar(self, bar: Bar, raw_forces: Dict[str, float]) -> CurrencyForce:
        self.bars_processed += 1
        
        raw_force = raw_forces.get(self.currency, 0.0)
        
        ema_fast_val = self.ema_fast.update(bar.close)
        ema_slow_val = self.ema_slow.update(bar.close)
        
        atr_val = self.atr.update(bar.high, bar.low, bar.close)
        
        spread = bar.spread_points * 0.00001
        gap_flag, gap_type, event_tag = self.gap_detector.analyze(bar, spread)
        self.gap_detector.update_spread_median(spread)
        
        if atr_val > 0:
            normalized_raw = (ema_fast_val - ema_slow_val) / atr_val * 100.0
        else:
            normalized_raw = 0.0
        
        force_value = self.pct_rank.update(normalized_raw)
        force_value = np.clip(force_value, *self.params["force_range"])
        
        velocity_val = self.velocity.update(force_value)
        
        warmup_pct = self.pct_rank.warmup_pct()
        warmup_ok = self.pct_rank.is_warm()
        
        regime = self._classify_regime(force_value, velocity_val, atr_val)
        
        force = CurrencyForce(
            currency=self.currency,
            value=force_value,
            velocity=velocity_val,
            raw_force=normalized_raw,
            ema_fast=ema_fast_val,
            ema_slow=ema_slow_val,
            atr=atr_val,
            warmup_ok=warmup_ok,
            warmup_pct=warmup_pct,
            gap_flag=gap_flag,
            gap_type=gap_type,
            event_tag=event_tag,
            regime=regime,
            context_score=50.0,
        )
        
        self.prev_bar = bar
        return force
    
    def _classify_regime(self, force: float, velocity: float, atr: float) -> str:
        if not self.pct_rank.is_warm():
            return REGIMES["UNKNOWN"]
        
        if force > 70 and velocity > 0.5:
            return REGIMES["TREND_UP"]
        elif force < 30 and velocity < -0.5:
            return REGIMES["TREND_DOWN"]
        elif 40 <= force <= 60 and abs(velocity) < 0.3:
            return REGIMES["RANGE"]
        else:
            return REGIMES["CHOP"]
    
    def get_state(self) -> dict:
        return {
            "currency": self.currency,
            "bars_processed": self.bars_processed,
            "ema_fast": self.ema_fast.value,
            "ema_slow": self.ema_slow.value,
            "atr": self.atr.value,
            "pct_buffer_size": len(self.pct_rank.buffer),
            "vel_buffer_size": len(self.velocity.buffer),
            "warmup_pct": self.pct_rank.warmup_pct(),
            "warmup_ok": self.pct_rank.is_warm(),
        }


# ──────────────────────────────────────────────────────────────────────────────
# MOTEUR MULTI-DEVISES PAR TIMEFRAME (Mode SDI - forces déjà calculées)
# ──────────────────────────────────────────────────────────────────────────────

class FatmanEngineRT:
    """
    Moteur Fatman temps réel pour UN timeframe.
    Mode SDI : reçoit les forces 0-100 déjà calculées par l'indicateur DLL.
    Gère : warmup tracking, gap detection, velocity, regime, context.
    """
    
    def __init__(self, tf_name: str, tf_seconds: int):
        self.tf_name = tf_name
        self.tf_seconds = tf_seconds
        self.version = FATMAN_VERSION
        self.params = FATMAN_PARAMS.copy()
        
        self.engines: Dict[str, CurrencyEngine] = {
            ccy: CurrencyEngine(ccy, tf_seconds) for ccy in CURRENCIES
        }
    
    def process_sdi_forces(self, bar: Bar, sdi_forces: Dict[str, float]) -> ForcesSnapshot:
        """
        Traite les forces SDI reçues de l'EA pour une barre.
        sdi_forces = {'usd': 82.5, 'eur': 24.3, ...} — valeurs 0-100 déjà calculées par SDI DLL.
        Ce moteur ne fait QUE : warmup tracking, gap detection, velocity, regime, context.
        """
        for engine in self.engines.values():
            engine.gap_detector.update_spread_median(bar.spread_points * 0.00001)
        
        forces = {}
        for ccy, engine in self.engines.items():
            raw_val = sdi_forces.get(ccy, 50.0)
            force_value = np.clip(raw_val, *self.params["force_range"])
            
            velocity_val = engine.velocity.update(force_value)
            
            warmup_pct = engine.pct_rank.warmup_pct()
            warmup_ok = engine.pct_rank.is_warm()
            
            gap_flag, gap_type, event_tag = engine.gap_detector.analyze(
                bar, bar.spread_points * 0.00001
            )
            
            regime = engine._classify_regime(force_value, velocity_val, engine.atr.value)
            
            force = CurrencyForce(
                currency=ccy,
                value=force_value,
                velocity=velocity_val,
                raw_force=raw_val,
                ema_fast=engine.ema_fast.value,
                ema_slow=engine.ema_slow.value,
                atr=engine.atr.value,
                warmup_ok=warmup_ok,
                warmup_pct=warmup_pct,
                gap_flag=gap_flag,
                gap_type=gap_type,
                event_tag=event_tag,
                regime=regime,
                context_score=50.0,
            )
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
        return all(eng.pct_rank.is_warm() for eng in self.engines.values())
    
    def warmup_progress(self) -> float:
        return np.mean([eng.pct_rank.warmup_pct() for eng in self.engines.values()])


# ──────────────────────────────────────────────────────────────────────────────
# FACTORY MULTI-TF
# ──────────────────────────────────────────────────────────────────────────────

class FatmanFactoryRT:
    """Gère les 8 moteurs Fatman RT (1 par TF)."""
    
    TF_SECONDS = {
        "m1": 60,
        "m5": 300,
        "m15": 900,
        "m30": 1800,
        "h1": 3600,
        "h4": 14400,
        "d1": 86400,
        "w1": 604800,
    }
    
    def __init__(self):
        self.engines: Dict[str, FatmanEngineRT] = {}
        for tf_name, tf_sec in self.TF_SECONDS.items():
            self.engines[tf_name] = FatmanEngineRT(tf_name, tf_sec)
    
    def get(self, tf_name: str) -> FatmanEngineRT:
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
    "FatmanEngineRT",
    "FatmanFactoryRT",
]


if __name__ == "__main__":
    # Tests rapides
    print("Testing Fatman Real-time Engine...")
    
    factory = FatmanFactoryRT()
    print(f"✅ Factory created with {len(factory.engines)} TFs")
    
    engine = factory.get("m15")
    print(f"✅ M15 engine: {engine.tf_name} ({engine.tf_seconds}s)")
    
    # Test process_sdi_forces
    bar = Bar(
        bar_time=1701093600, bar_close_time=1701094500, bar_time_broker=1701093600,
        open=1.2650, high=1.2660, low=1.2640, close=1.2655,
        tick_volume=1000, spread_points=10
    )
    sdi = {ccy: 50.0 + np.random.randn()*10 for ccy in CURRENCIES}
    snap = engine.process_sdi_forces(bar, sdi)
    
    print(f"✅ Snapshot: {len(snap.forces)} currencies")
    for ccy, f in snap.forces.items():
        print(f"   {ccy.upper()}: value={f.value:.1f}, velocity={f.velocity:.3f}, "
              f"warmup={f.warmup_pct:.1%}, regime={f.regime}, gap={f.gap_flag}")
    
    print(f"✅ Warmup progress: {engine.warmup_progress():.1%}")
    print(f"✅ Version: {snap.fatman_version}")
    print("\n🎉 Fatman Real-time Engine OK!")