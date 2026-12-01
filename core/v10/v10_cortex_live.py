#!/usr/bin/env python3
"""
v10_cortex_live.py — Cortex Live "Decision Engine v1"
Plein Potentiel: Chain-of-Thought structuré, Multi-stratégie, Bayesian Recalibration, Risk Parity
Architecture: Consomme ZMQ 5555, produit décisions + paper trades, loggue CoT + embeddings.
"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import closing, suppress
import json
import logging
import os
import random
import sqlite3
import sys
import time
import uuid
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Any, Tuple

import zmq
import zmq.asyncio

if TYPE_CHECKING:
    import numpy as np
    from core.v10.v10_fatman_v21 import CurrencyForce

from core.v10.v10_cortex_observer import (
    CortexObserver, EyeObserver, ObserverConfig, TF_SECONDS, create_observer,
    observer_output_dir, observer_ledger_path, finite_number, valid_bar_time,
)

# ──────────────────────────────────────────────────────────────────────────────
# CONFIGURATION
# ──────────────────────────────────────────────────────────────────────────────

def observer_bootstrap_db_path() -> Optional[str]:
    default = Path(__file__).resolve().parents[2] / "data" / "v10_closed.db"
    return os.environ.get("V10_CORTEX_BOOTSTRAP_DB", str(default)) or None


@dataclass
class CortexConfig:
    # ZMQ
    zmq_sub_addr: str = "tcp://127.0.0.1:5555"
    topics: List[str] = field(default_factory=lambda: ["forming.", "closed.", "ticks."])

    # Risk
    initial_capital: float = 10000.0
    max_drawdown_pct: float = 10.0
    max_position_pct: float = 2.0
    max_leverage: float = 5.0

    # Paper Learning
    paper_ledger_path: str = "data/v10_paper_learning.db"
    paper_cost_pips: float = 1.5  # round-trip cost

    # Bayesian Recalibration
    bayesian_enabled: bool = True
    thompson_prior_alpha: float = 1.0
    thompson_prior_beta: float = 1.0
    drift_window: int = 50
    min_trades_for_recalib: int = 20

    # Risk Parity Sizing
    kelly_fraction: float = 0.25  # Kelly fractionnel
    vol_target: float = 0.08      # 8% annual vol target
    lookback_days: int = 60
    correlation_shrinkage: float = 0.3

    # Chain-of-Thought
    cot_enabled: bool = True
    cot_log_path: str = "logs/cortex_cot.jsonl"
    embedding_model: str = "all-MiniLM-L6-v2"

    # Strategies weights (sum = 1.0)
    strategy_weights: Dict[str, float] = field(default_factory=lambda: {
        "ict_ote": 0.4,
        "smc_bos": 0.3,
        "regime_overlap": 0.3,
    })

    # Logging
    log_level: str = "INFO"

    # Observe only mode (no decisions, no paper trades, no fictitious price)
    observe_only: bool = field(default_factory=lambda: os.environ.get("V10_CORTEX_OBSERVE_ONLY", "1") != "0")
    output_dir: str = field(default_factory=observer_output_dir)
    news_ledger_path: str = field(default_factory=observer_ledger_path)
    symbols: List[str] = field(default_factory=lambda: ["GBPUSD"])
    timeframes: List[str] = field(default_factory=lambda: ["m1", "m5", "m15", "m30", "h1", "h4", "d1", "w1"])
    zmq_rcvhwm: int = 1000
    bootstrap_db_path: Optional[str] = field(default_factory=observer_bootstrap_db_path)
    heartbeat_sec: float = field(default_factory=lambda: float(os.environ.get("V10_CORTEX_HEARTBEAT_SEC", "300")))
    enable_telegram: bool = False

    def __post_init__(self):
        if not self.observe_only:
            self.bootstrap_db_path = None
        if not finite_number(self.heartbeat_sec) or self.heartbeat_sec <= 0:
            raise ValueError("heartbeat_sec must be positive and finite")


# ──────────────────────────────────────────────────────────────────────────────
# CHAIN-OF-THOUGHT STRUCTURED LOGGING (R5)
# ──────────────────────────────────────────────────────────────────────────────

def _fatman_version() -> str:
    from core.v10.v10_fatman_v21 import FATMAN_VERSION

    return FATMAN_VERSION


@dataclass
class CoTEntry:
    """Chain-of-Thought 5 étapes (R5 obligatoire)."""
    timestamp: str
    trade_id: str
    pair: str
    timeframe: str

    # Étape 1: Je vois
    structure: str
    context: str
    force_snapshot: Dict[str, float]

    # Étape 2: Je pense
    analysis: str
    strategy_signals: Dict[str, float]
    regime: str
    regime_prob: float

    # Étape 3: Je décide
    action: str  # BUY, SELL, WAIT
    justification: str
    strategy_contributions: Dict[str, float]

    # Étape 4: Je risque / Je gagne
    sl_pips: float
    tp_pips: float
    risk_pct: float
    expected_r: float  # R-multiple

    # Étape 5: J'apprends
    expected_outcome: str
    learning_notes: str

    # Metadata
    embedding: Optional[List[float]] = None
    fatman_version: str = field(default_factory=_fatman_version)

    def to_json(self) -> str:
        return json.dumps(asdict(self), separators=(",", ":"))


class CoTLogger:
    """Structured CoT logging with vector embeddings for semantic search."""

    def __init__(self, log_path: str, embedding_model: str = "all-MiniLM-L6-v2"):
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.embedding_model = None
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            SentenceTransformer = None
        if SentenceTransformer is not None:
            try:
                self.embedding_model = SentenceTransformer(embedding_model)
                logging.info(f"Embedding model loaded: {embedding_model}")
            except Exception as e:
                logging.warning(f"Failed to load embedding model: {e}")

    def log(self, entry: CoTEntry):
        # Generate embedding from CoT text
        if self.embedding_model:
            cot_text = f"{entry.structure} {entry.context} {entry.analysis} {entry.justification}"
            try:
                embedding = self.embedding_model.encode(cot_text).tolist()
                entry.embedding = embedding
            except Exception as e:
                logging.warning(f"Embedding generation failed: {e}")

        # Write JSONL
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(entry.to_json() + "\n")


# ──────────────────────────────────────────────────────────────────────────────
# STRATEGY ENGINES
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class StrategySignal:
    name: str
    signal: str  # BUY, SELL, WAIT
    confidence: float  # 0.0 - 1.0
    metadata: Dict[str, Any]


class ICT_OTEStrategy:
    """ICT Kill Zones + Optimal Trade Entry (OTE)."""

    KILL_ZONES = {
        "asia": (0, 8),      # 00:00-08:00 UTC
        "london": (7, 16),   # 07:00-16:00 UTC
        "ny": (13, 21),      # 13:00-21:00 UTC
    }

    def __init__(self):
        self.name = "ict_ote"

    def analyze(self, forces: Dict[str, CurrencyForce], regime: str, regime_prob: float,
                timestamp: int) -> StrategySignal:
        from core.v10.v10_fatman_v21 import CurrencyForce

        dt = datetime.fromtimestamp(timestamp, tz=timezone.utc)
        hour = dt.hour

        # Check kill zone
        in_kill_zone = any(start <= hour < end for start, end in self.KILL_ZONES.values())

        # USD strength (DXY proxy)
        usd_force = forces.get("usd", CurrencyForce("usd", 50, 0, 0, 0, 0, 0, False, 0)).value
        gbp_force = forces.get("gbp", CurrencyForce("gbp", 50, 0, 0, 0, 0, 0, False, 0)).value

        # OTE logic: USD strong + GBP weak = SELL GBPUSD (short USD strength)
        # Wait for pullback to 50-61.8% fib level in kill zone
        signal = "WAIT"
        confidence = 0.0

        if in_kill_zone:
            if regime == "trend_down" and usd_force > 60 and gbp_force < 40:
                signal = "SELL"
                confidence = 0.7 * regime_prob
            elif regime == "trend_up" and usd_force < 40 and gbp_force > 60:
                signal = "BUY"
                confidence = 0.7 * regime_prob

        return StrategySignal(
            name=self.name,
            signal=signal,
            confidence=confidence,
            metadata={
                "kill_zone_active": in_kill_zone,
                "hour": hour,
                "usd_force": usd_force,
                "gbp_force": gbp_force,
                "regime": regime,
            }
        )


class SMC_BOS_Strategy:
    """Smart Money Concepts: BOS/MSS + Order Blocks + FVG."""

    def __init__(self):
        self.name = "smc_bos"

    def analyze(self, forces: Dict[str, CurrencyForce], regime: str, regime_prob: float,
                timestamp: int, force_history: Dict[str, List[float]]) -> StrategySignal:
        from core.v10.v10_fatman_v21 import CurrencyForce

        # Simplified SMC: use force velocity as proxy for structure
        gbp_force = forces.get("gbp", CurrencyForce("gbp", 50, 0, 0, 0, 0, 0, False, 0))
        usd_force = forces.get("usd", CurrencyForce("usd", 50, 0, 0, 0, 0, 0, False, 0))

        gbp_vel = gbp_force.velocity
        usd_vel = usd_force.velocity

        # BOS: Break of Structure = strong velocity in trend direction
        # MSS: Market Structure Shift = velocity reversal
        signal = "WAIT"
        confidence = 0.0

        if regime == "trend_up" and gbp_vel > 1.0 and usd_vel < -0.5:
            signal = "BUY"
            confidence = 0.6 * regime_prob
        elif regime == "trend_down" and gbp_vel < -1.0 and usd_vel > 0.5:
            signal = "SELL"
            confidence = 0.6 * regime_prob
        elif regime in ("range", "chop"):
            # Mean reversion in range
            if gbp_force.value > 70 and usd_force.value < 30:
                signal = "SELL"
                confidence = 0.4
            elif gbp_force.value < 30 and usd_force.value > 70:
                signal = "BUY"
                confidence = 0.4

        return StrategySignal(
            name=self.name,
            signal=signal,
            confidence=confidence,
            metadata={
                "gbp_vel": gbp_vel,
                "usd_vel": usd_vel,
                "gbp_force": gbp_force.value,
                "usd_force": usd_force.value,
                "regime": regime,
            }
        )


class RegimeOverlapStrategy:
    """Regime-filtered overlap gate (Overlap + |delta_forces| >= 15)."""

    def __init__(self):
        self.name = "regime_overlap"

    def analyze(self, forces: Dict[str, CurrencyForce], regime: str, regime_prob: float,
                timestamp: int) -> StrategySignal:
        from core.v10.v10_fatman_v21 import CurrencyForce

        # Calculate delta forces (GBP vs USD primarily for GBPUSD)
        gbp_force = forces.get("gbp", CurrencyForce("gbp", 50, 0, 0, 0, 0, 0, False, 0)).value
        usd_force = forces.get("usd", CurrencyForce("usd", 50, 0, 0, 0, 0, 0, False, 0)).value

        delta = abs(gbp_force - usd_force)

        # Edge proven: Overlap + |delta| >= 15 → WR 58.1%
        signal = "WAIT"
        confidence = 0.0

        if delta >= 15:
            # Check alignment with regime
            if regime == "trend_up" and gbp_force > usd_force:
                signal = "BUY"
                confidence = 0.8 * regime_prob
            elif regime == "trend_down" and gbp_force < usd_force:
                signal = "SELL"
                confidence = 0.8 * regime_prob
            elif regime in ("range", "chop"):
                # Mean reversion
                if gbp_force > 65 and usd_force < 35:
                    signal = "SELL"
                    confidence = 0.5
                elif gbp_force < 35 and usd_force > 65:
                    signal = "BUY"
                    confidence = 0.5

        return StrategySignal(
            name=self.name,
            signal=signal,
            confidence=confidence,
            metadata={
                "delta_forces": delta,
                "gbp_force": gbp_force,
                "usd_force": usd_force,
                "regime": regime,
                "regime_prob": regime_prob,
            }
        )


# ──────────────────────────────────────────────────────────────────────────────
# BAYESIAN RECALIBRATION (Online Thompson Bandit + ADWIN Drift)
# ──────────────────────────────────────────────────────────────────────────────

class BayesianRecalibrator:
    """Online Bayesian recalibration per pair/TF using Thompson Sampling + ADWIN drift detection."""

    def __init__(self, prior_alpha: float = 1.0, prior_beta: float = 1.0, drift_window: int = 50):
        self.prior_alpha = prior_alpha
        self.prior_beta = prior_beta
        self.drift_window = drift_window

        # Per (pair, tf, strategy) posteriors
        self.posteriors: Dict[str, Dict[str, float]] = defaultdict(lambda: {
            "alpha": prior_alpha,
            "beta": prior_beta,
            "wins": 0,
            "losses": 0,
            "recent_results": deque(maxlen=drift_window),
        })

    def update(self, pair: str, tf: str, strategy: str, win: bool):
        key = f"{pair}_{tf}_{strategy}"
        post = self.posteriors[key]
        if win:
            post["alpha"] += 1
            post["wins"] += 1
            post["recent_results"].append(1)
        else:
            post["beta"] += 1
            post["losses"] += 1
            post["recent_results"].append(0)

    def sample(self, pair: str, tf: str, strategy: str) -> float:
        """Thompson sample for exploration/exploitation."""
        key = f"{pair}_{tf}_{strategy}"
        post = self.posteriors[key]
        return random.betavariate(post["alpha"], post["beta"])

    def get_win_rate(self, pair: str, tf: str, strategy: str) -> float:
        key = f"{pair}_{tf}_{strategy}"
        post = self.posteriors[key]
        total = post["wins"] + post["losses"]
        return post["wins"] / total if total > 0 else 0.5

    def detect_drift(self, pair: str, tf: str, strategy: str) -> bool:
        """ADWIN-style drift detection on recent results."""
        key = f"{pair}_{tf}_{strategy}"
        post = self.posteriors[key]
        if len(post["recent_results"]) < self.drift_window:
            return False

        recent = list(post["recent_results"])
        mid = len(recent) // 2
        early_wr = sum(recent[:mid]) / mid if mid > 0 else 0.5
        late_wr = sum(recent[mid:]) / (len(recent) - mid) if len(recent) > mid else 0.5

        # Drift if WR drops > 20% points
        return (early_wr - late_wr) > 0.2

    def get_recalibration_factor(self, pair: str, tf: str, strategy: str) -> float:
        """Return factor to adjust position size based on posterior."""
        wr = self.get_win_rate(pair, tf, strategy)
        # Shrink towards 0.5 if uncertain, boost if high confidence
        total = self.posteriors[f"{pair}_{tf}_{strategy}"]["wins"] + \
                self.posteriors[f"{pair}_{tf}_{strategy}"]["losses"]
        if total < 20:
            return 0.5  # Conservative
        return min(1.5, max(0.5, wr / 0.5))  # Scale by WR relative to random


# ──────────────────────────────────────────────────────────────────────────────
# RISK PARITY SIZING (Kelly + Vol Target + Correlation Shrinkage)
# ──────────────────────────────────────────────────────────────────────────────

class RiskParitySizer:
    """Kelly fractional + Vol Targeting + Ledoit-Wolf correlation shrinkage."""

    def __init__(self, kelly_fraction: float = 0.25, vol_target: float = 0.08,
                 lookback_days: int = 60, shrinkage: float = 0.3):
        self.kelly_fraction = kelly_fraction
        self.vol_target = vol_target
        self.lookback_days = lookback_days
        self.shrinkage = shrinkage

        self.returns_history: Dict[str, deque] = defaultdict(lambda: deque(maxlen=lookback_days * 24 * 60))
        self.correlation_matrix: Optional[np.ndarray] = None
        self.assets = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD"]

    def update_returns(self, pair: str, daily_return_pct: float):
        self.returns_history[pair].append(daily_return_pct)

    def compute_position_size(self, pair: str, win_rate: float, avg_win: float, avg_loss: float,
                              current_vol: float, equity: float) -> float:
        """Compute position size in lots."""

        # Kelly criterion: f* = (p*b - q) / b where p=win_rate, q=1-p, b=avg_win/avg_loss
        if avg_loss <= 0:
            kelly = 0.0
        else:
            b = avg_win / avg_loss
            p = win_rate
            q = 1 - p
            kelly = (p * b - q) / b if b > 0 else 0.0

        kelly = max(0.0, min(kelly, 1.0)) * self.kelly_fraction

        # Vol targeting: scale to target volatility
        if current_vol > 0:
            vol_scale = self.vol_target / current_vol
            vol_scale = min(2.0, max(0.25, vol_scale))
        else:
            vol_scale = 1.0

        # Correlation adjustment (simplified: reduce if high correlation with existing positions)
        corr_adj = 1.0  # Would compute from correlation matrix

        # Final position as fraction of equity
        position_pct = kelly * vol_scale * corr_adj
        position_pct = min(position_pct, 0.02)  # Cap at 2% (R10)

        # Convert to lots (approximate: 1 lot = $100k notional)
        # For GBPUSD ~1.30, 1 lot ≈ $130k, 1 pip = $10
        # Position USD = equity * position_pct
        # Lots = position_usd / 100000
        lots = (equity * position_pct) / 100000.0

        return round(lots, 2)

    def update_correlation(self):
        """Update Ledoit-Wolf shrunk correlation matrix."""
        try:
            from sklearn.covariance import LedoitWolf
        except ImportError:
            return

        # All assets must have enough returns for aligned columns.
        min_len = min((len(self.returns_history[a]) for a in self.assets), default=0)
        if min_len < 30:
            return

        import numpy as np

        returns_matrix = np.column_stack([
            list(self.returns_history[a])[-min_len:] for a in self.assets
        ])

        # Ledoit-Wolf shrinkage
        lw = LedoitWolf()
        self.correlation_matrix = lw.fit(returns_matrix).correlation_


# ──────────────────────────────────────────────────────────────────────────────
# CORTEX LIVE MAIN ENGINE
# ──────────────────────────────────────────────────────────────────────────────

class CortexLive:
    """Cortex Live Decision Engine v1."""

    def __init__(self, config: CortexConfig):
        self.config = config
        self.running = False

        self.risk_shield = None
        self.paper_ledger = None
        self.strategies = None
        self.bayesian = None
        self.sizer = None
        self.cot_logger = None
        if not config.observe_only:
            from core.v10.v10_risk_shield import create_risk_shield
            from core.v10.v10_paper_learning import PaperLearningLedger

            # Risk Shield
            self.risk_shield = create_risk_shield(
                initial_capital=config.initial_capital,
                config={
                    "max_drawdown_pct": config.max_drawdown_pct,
                    "max_position_pct": config.max_position_pct,
                    "max_leverage": config.max_leverage,
                }
            )

            # Paper Learning Ledger
            self.paper_ledger = PaperLearningLedger(Path(config.paper_ledger_path))

            # Strategies
            self.strategies = {
                "ict_ote": ICT_OTEStrategy(),
                "smc_bos": SMC_BOS_Strategy(),
                "regime_overlap": RegimeOverlapStrategy(),
            }

            # Bayesian Recalibration
            self.bayesian = BayesianRecalibrator(
                prior_alpha=config.thompson_prior_alpha,
                prior_beta=config.thompson_prior_beta,
                drift_window=config.drift_window,
            )

            # Risk Parity Sizing
            self.sizer = RiskParitySizer(
                kelly_fraction=config.kelly_fraction,
                vol_target=config.vol_target,
                lookback_days=config.lookback_days,
                shrinkage=config.correlation_shrinkage,
            )

            # CoT Logger
            self.cot_logger = CoTLogger(config.cot_log_path, config.embedding_model) if config.cot_enabled else None

        # State - per-TF forces to respect TF identity
        self.latest_forces_by_tf: Dict[Tuple[str, str], Dict[str, CurrencyForce]] = defaultdict(dict)
        self.latest_regime_by_tf = {}
        self.latest_regime_prob_by_tf = {}
        # force_history_by_tf for inspection in both modes
        self.force_history_by_tf = defaultdict(lambda: defaultdict(lambda: deque(maxlen=100)))
        self.pending_decisions: Dict[str, asyncio.Task] = {}
        self._last_bar_time = {}
        self._observer_task = None
        self._heartbeat_task = None

        # Observer (Zone 1, Vase 4) - Pure cognitive observer
        self.observer: Optional[CortexObserver] = None
        if config.observe_only:
            from core.v10.v10_alert_router import AlertRouter

            self.eye = EyeObserver()
            self.alert_router = AlertRouter(Path(config.output_dir) / "oeil_alertes.jsonl",
                                            daily_cap=None, active_paris_hours=(5, 22),
                                            enable_telegram=config.enable_telegram)
            obs_config = ObserverConfig(
                zmq_sub_addr=config.zmq_sub_addr,
                topics=config.topics,
                symbols=config.symbols,
                timeframes=config.timeframes,
                output_dir=config.output_dir,
                news_ledger_path=config.news_ledger_path,
                observe_only=True,
                bootstrap_db_path=config.bootstrap_db_path,
            )
            self.observer = create_observer(obs_config)
            logging.info("Cortex Observer initialized (observe_only mode)")

        self.zmq_ctx = zmq.asyncio.Context()
        self.zmq_sub: Optional[zmq.asyncio.Socket] = None

        # Stats
        self.stats = {
            "decisions_made": 0,
            "paper_trades": 0,
            "cot_logged": 0,
            "drift_detected": 0,
            "start_time": time.time(),
        }

    def _bootstrap_eye(self, source):
        from core.v10.v10_db_lens import HISTORY_DAYS, cold_snapshot, load_bars, open_readonly

        if not Path(source).is_file():
            return self.observer.bootstrap_from_closed_db(source)
        try:
            with cold_snapshot(source) as snapshot:
                loaded = self.observer.bootstrap_from_closed_db(snapshot)
                if self.observer._stop_event.is_set() or "GBPUSD" not in self.observer.symbols:
                    return loaded
                end = int(time.time())
                with closing(open_readonly(snapshot)) as conn:
                    ordered = []
                    for tf in HISTORY_DAYS:
                        if tf not in self.observer.timeframes:
                            continue
                        start = end - HISTORY_DAYS[tf] * 86400
                        for bar in load_bars(conn, tf, start, end):
                            if self.observer._stop_event.is_set():
                                return loaded
                            ordered.append((bar["bar_end_ts"], -TF_SECONDS[tf], tf, bar))
                    for _, _, tf, bar in sorted(ordered):
                        self.eye.feed(tf, bar, evaluate=False)
                return loaded
        except (OSError, sqlite3.Error):
            logging.warning("Copie froide du Cortex indisponible")
            return {}

    def _observe_message(self, topic, data):
        from core.v10.v10_db_lens import make_bar
        from core.v10.v10_cortex_observer import finite_number
        from collections import namedtuple

        # Lightweight CurrencyForce for observe_only mode (no v10_fatman_v21 import)
        _CurrencyForce = namedtuple("_CurrencyForce",
            "currency value velocity raw_force ema_fast ema_slow atr warmup_ok warmup_pct "
            "gap_flag gap_type event_tag regime regime_prob context_score signal_id signal_conf")

        if isinstance(topic, bytes):
            try:
                topic = topic.decode()
            except UnicodeError:
                return
        prefix, _, tf = topic.partition(".")
        tf = tf.lower()
        if (prefix != "closed" or tf not in TF_SECONDS or tf not in self.observer.timeframes or
                "GBPUSD" not in self.observer.symbols or str(data.get("symbol", "")).upper() != "GBPUSD"):
            self.observer.process_message(topic, data)
            return
        key = ("GBPUSD", tf)
        previous = self.observer.last_bar_time.get(key, 0)
        self.observer.process_message(topic, data)
        if self.observer.last_bar_time.get(key, 0) <= previous:
            return

        # Update latest_forces_by_tf and latest_regime_by_tf for inspection in observe_only mode
        forces = data.get("forces", {})
        symbol = data.get("symbol", "GBPUSD").upper()
        regime = data.get("regime", "UNKNOWN")
        regime_prob = data.get("regime_prob", 0.25) if "regime_prob" in data else 0.25
        key = (symbol, tf)
        if isinstance(forces, dict):
            for ccy, f_data in forces.items():
                if isinstance(f_data, dict):
                    value = f_data.get("value", 50)
                    velocity = f_data.get("velocity", 0)
                    raw_force = f_data.get("raw_force", 0)
                    ema_fast = f_data.get("ema_fast", 0)
                    ema_slow = f_data.get("ema_slow", 0)
                    atr = f_data.get("atr", 0)
                    warmup_ok = f_data.get("warmup_ok", False)
                    warmup_pct = f_data.get("warmup_pct", 0)
                    gap_flag = f_data.get("gap_flag", False)
                    gap_type = f_data.get("gap_type", "none")
                    event_tag = f_data.get("event_tag", "")
                    force_regime = f_data.get("regime", regime)
                    force_regime_prob = f_data.get("regime_prob", regime_prob)
                    context_score = f_data.get("context_score", 50)
                    signal_id = f_data.get("signal_id", 0)
                    signal_conf = f_data.get("signal_conf", 0)
                else:
                    value = f_data
                    velocity = raw_force = ema_fast = ema_slow = atr = 0
                    warmup_ok = False
                    warmup_pct = 0
                    gap_flag = False
                    gap_type = "none"
                    event_tag = ""
                    force_regime = regime
                    force_regime_prob = regime_prob
                    context_score = 50
                    signal_id = 0
                    signal_conf = 0

                if finite_number(value):
                    force = _CurrencyForce(
                        currency=ccy,
                        value=value,
                        velocity=velocity,
                        raw_force=raw_force,
                        ema_fast=ema_fast,
                        ema_slow=ema_slow,
                        atr=atr,
                        warmup_ok=warmup_ok,
                        warmup_pct=warmup_pct,
                        gap_flag=gap_flag,
                        gap_type=gap_type,
                        event_tag=event_tag,
                        regime=force_regime,
                        regime_prob=force_regime_prob,
                        context_score=context_score,
                        signal_id=signal_id,
                        signal_conf=signal_conf,
                    )
                    self.latest_forces_by_tf[key][ccy] = force
                    self.force_history_by_tf[key][ccy].append(value)

            # Update regime tracking (use message-level regime)
            self.latest_regime_by_tf[key] = regime
            self.latest_regime_prob_by_tf[key] = regime_prob

        bar = make_bar(data, tf, live=True)
        if bar is None:
            return
        _, events = self.eye.feed(tf, bar)
        for event in events:
            try:
                self.alert_router.route(event)
            except OSError:
                logging.exception("Journal du veilleur indisponible")

    async def start(self):
        self.running = True
        try:
            if self.observer is not None:
                loaded = {}
                if self.observer.config.bootstrap_db_path:
                    self._observer_task = asyncio.create_task(asyncio.to_thread(
                        self._bootstrap_eye, self.observer.config.bootstrap_db_path))
                    try:
                        loaded = await asyncio.shield(self._observer_task)
                    finally:
                        if self._observer_task.done():
                            self._observer_task = None
                if not self.running:
                    return
                logging.info("Cortex Observer output_dir=%s bootstrap_bars_by_tf=%s",
                             Path(self.config.output_dir).resolve(), loaded)
                self._heartbeat_task = asyncio.create_task(self._heartbeat())

            self.zmq_sub = self.zmq_ctx.socket(zmq.SUB)
            self.zmq_sub.setsockopt(zmq.RCVHWM, max(1, min(self.config.zmq_rcvhwm, 100000)))
            self.zmq_sub.setsockopt(zmq.LINGER, 0)
            self.zmq_sub.connect(self.config.zmq_sub_addr)
            for topic in self.config.topics:
                self.zmq_sub.setsockopt_string(zmq.SUBSCRIBE, topic)
            self.zmq_sub.setsockopt(zmq.RCVTIMEO, 1000)

            logging.info("Cortex Live started, subscribing to %s (observe_only=%s)",
                         self.config.zmq_sub_addr, self.config.observe_only)
            next_frame_warning = 0.0
            while self.running:
                try:
                    frames = await self.zmq_sub.recv_multipart()
                    if len(frames) != 2:
                        now = time.monotonic()
                        if now >= next_frame_warning:
                            logging.warning("Cortex ZMQ: %s frames reçues, 2 attendues", len(frames))
                            next_frame_warning = now + 60
                        continue
                    if self.config.observe_only:
                        batch = [frames]
                        while True:
                            try:
                                batch.append(await self.zmq_sub.recv_multipart(flags=zmq.NOBLOCK))
                            except zmq.Again:
                                break
                        def closed_order(item):
                            if len(item) != 2:
                                return (float("inf"), 0)
                            try:
                                topic = item[0].decode() if isinstance(item[0], bytes) else item[0]
                                data = json.loads(item[1].decode())
                                tf = topic.partition(".")[2].lower()
                                return (int(data.get("bar_time", 0)) + TF_SECONDS.get(tf, 0),
                                        -TF_SECONDS.get(tf, 0))
                            except (ValueError, TypeError, AttributeError, UnicodeError):
                                return (float("inf"), 0)
                        for item in sorted(batch, key=closed_order):
                            if len(item) == 2:
                                await self._process_message(*item)
                    else:
                        await self._process_message(*frames)
                except zmq.Again:
                    continue
                except zmq.ZMQError:
                    if not self.running:
                        break
                    raise
                except Exception:
                    logging.exception("Cortex ZMQ error")
                    await asyncio.sleep(1)
        finally:
            pending = list(self.pending_decisions.values())
            self.stop()
            if self._heartbeat_task is not None:
                with suppress(asyncio.CancelledError):
                    await self._heartbeat_task
                self._heartbeat_task = None
            if self._observer_task is not None:
                await self._observer_task
                self._observer_task = None
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            if self.observer and self.alert_router.worker is not None:
                await asyncio.to_thread(self.alert_router.wait_closed)

    async def _heartbeat(self):
        while self.running:
            await asyncio.sleep(self.config.heartbeat_sec)
            try:
                stats = await asyncio.to_thread(self.observer.get_stats)
                sizes = {symbol: {tf: max(currencies.values(), default=0)
                                  for tf, currencies in tfs.items()}
                         for symbol, tfs in stats["history_sizes"].items()}
                logging.info("Cortex heartbeat msgs=%s closed=%s logged=%s errors=%s uptime=%ss "
                             "macro_err=%s history_by_tf=%s",
                             stats["messages_received"], stats["closed_bars_received"],
                             stats["contexts_logged"], stats["errors"], stats["uptime_sec"],
                             stats["macro_reload_errors"], sizes)
            except Exception:
                logging.exception("Cortex heartbeat failed")

    async def _process_message(self, topic: str | bytes, msg: bytes):
        if self.config.observe_only:
            prefix = b"closed." if isinstance(topic, bytes) else "closed."
            if not topic.startswith(prefix):
                return
        try:
            data = json.loads(msg.decode())
        except (json.JSONDecodeError, UnicodeError):
            return
        if not isinstance(data, dict):
            return
        if self.config.observe_only:
            # One sequential worker keeps disk I/O off the asyncio event loop.
            self._observer_task = asyncio.create_task(asyncio.to_thread(self._observe_message, topic, data))
            try:
                await asyncio.shield(self._observer_task)
            finally:
                if self._observer_task.done():
                    self._observer_task = None
            return

        from core.v10.v10_fatman_v21 import CurrencyForce

        if isinstance(topic, bytes):
            topic = topic.decode("utf-8")
        if topic.startswith("forming.") or topic.startswith("closed."):
            tf = topic.split(".")[1]
            forces = data.get("forces", {})
            regime = data.get("regime", "UNKNOWN")
            regime_prob = data.get("regime_prob", 0.25) if "regime_prob" in data else 0.25
            bar_time = data.get("bar_time", 0)
            symbol = data.get("symbol", "GBPUSD")
            close = data.get("close", 0.0)
            if not isinstance(symbol, str):
                return
            symbol, tf = symbol.upper(), tf.lower()
            key = (symbol, tf)
            if symbol not in {s.upper() for s in self.config.symbols} or tf not in {t.lower() for t in self.config.timeframes}:
                return
            if not topic.startswith("closed.") or not valid_bar_time(bar_time):
                return
            if bar_time <= self._last_bar_time.get(key, 0):
                return
            if not isinstance(forces, dict):
                return
            if any(not finite_number(f.get("value") if isinstance(f, dict) else f) for f in forces.values()):
                return
            self._last_bar_time[key] = bar_time

            # Update state - per TF to respect TF identity (don't overwrite H1/H4 with M1)
            for ccy, f_data in forces.items():
                if isinstance(f_data, dict):
                    force = CurrencyForce(
                        currency=ccy,
                        value=f_data.get("value", 50),
                        velocity=f_data.get("velocity", 0),
                        raw_force=f_data.get("raw_force", 0),
                        ema_fast=f_data.get("ema_fast", 0),
                        ema_slow=f_data.get("ema_slow", 0),
                        atr=f_data.get("atr", 0),
                        warmup_ok=f_data.get("warmup_ok", False),
                        warmup_pct=f_data.get("warmup_pct", 0),
                        gap_flag=f_data.get("gap_flag", False),
                        gap_type=f_data.get("gap_type", "none"),
                        event_tag=f_data.get("event_tag", ""),
                        regime=f_data.get("regime", "UNKNOWN"),
                        regime_prob=f_data.get("regime_prob", 0.25),
                        context_score=f_data.get("context_score", 50),
                        signal_id=f_data.get("signal_id", 0),
                        signal_conf=f_data.get("signal_conf", 0),
                    )
                else:
                    force = CurrencyForce(ccy, f_data, 0, 0, 0, 0, 0, False, 0)

                self.latest_forces_by_tf[key][ccy] = force
                self.force_history_by_tf[key][ccy].append(force.value)

            self.latest_regime_by_tf[key] = regime
            self.latest_regime_prob_by_tf[key] = regime_prob

            # Log received closed bar explicitly
            if topic.startswith("closed."):
                logging.info(f"[CORTEX_RX] topic={topic} symbol={symbol} bar_time={bar_time} close={close}")

            # Make decision on closed bars (not forming) - but only if not observe_only
            if topic.startswith("closed.") and self._should_decide(tf) and not self.config.observe_only:
                await self._make_decision(tf, bar_time, symbol)

        elif topic == "ticks.m1":
            # Tick data for scalping (future use)
            pass

    def _should_decide(self, tf: str) -> bool:
        """Decide on decision timeframes (avoid overtrading)."""
        # Only decide on M15, M30, H1, H4 for swing; M1/M5 for scalping
        return tf in ["m15", "m30", "h1", "h4"]

    async def _make_decision(self, tf: str, bar_time: int, pair: str = "GBPUSD"):
        """Core decision logic with CoT logging."""
        if self.config.observe_only:
            return
        import numpy as np
        from core.v10.v10_fatman_v21 import CurrencyForce, FATMAN_VERSION

        key = (pair, tf)
        latest_forces = self.latest_forces_by_tf[key]
        latest_regime = self.latest_regime_by_tf.get((pair, tf), "UNKNOWN")
        latest_regime_prob = self.latest_regime_prob_by_tf.get((pair, tf), 0.25)
        force_history = self.force_history_by_tf[key]
        trade_id = f"{tf}_{bar_time}_{uuid.uuid4().hex[:8]}"

        # Check risk shield
        risk_status = self.risk_shield.get_status()
        if risk_status.kill_switch_triggered:
            logging.warning(f"Kill switch active: {risk_status.kill_switch_reason}")
            return

        # Get strategy signals
        strategy_signals = {}
        for name, strategy in self.strategies.items():
            if name == "smc_bos":
                signal = strategy.analyze(
                    latest_forces, latest_regime, latest_regime_prob,
                    bar_time, dict(force_history)
                )
            elif name == "regime_overlap":
                signal = strategy.analyze(
                    latest_forces, latest_regime, latest_regime_prob, bar_time
                )
            else:
                signal = strategy.analyze(
                    latest_forces, latest_regime, latest_regime_prob, bar_time
                )
            strategy_signals[name] = signal

        # Weighted ensemble decision
        weights = self.config.strategy_weights
        buy_score = sum(weights.get(s.name, 0) * s.confidence
                       for s in strategy_signals.values() if s.signal == "BUY")
        sell_score = sum(weights.get(s.name, 0) * s.confidence
                        for s in strategy_signals.values() if s.signal == "SELL")

        # Decision threshold
        threshold = 0.3
        if buy_score > sell_score and buy_score > threshold:
            action = "BUY"
            confidence = buy_score
        elif sell_score > buy_score and sell_score > threshold:
            action = "SELL"
            confidence = sell_score
        else:
            action = "WAIT"
            confidence = max(buy_score, sell_score)

        if action == "WAIT":
            return

        # Bayesian recalibration factor
        bayesian_factors = {}
        for name in self.strategies:
            factor = self.bayesian.get_recalibration_factor(pair, tf, name)
            bayesian_factors[name] = factor

        # Average bayesian factor
        avg_bayesian = np.mean(list(bayesian_factors.values())) if bayesian_factors else 1.0
        confidence *= avg_bayesian

        # Risk parity sizing
        # Estimate win/loss from paper ledger (simplified)
        win_rate = 0.55  # Would query paper ledger
        avg_win = 30.0   # pips
        avg_loss = 20.0  # pips
        current_vol = 0.01  # Would compute from returns

        lots = self.sizer.compute_position_size(
            pair, win_rate, avg_win, avg_loss, current_vol, risk_status.equity
        )

        if lots <= 0:
            logging.info(f"Position size too small: {lots} lots")
            return

        # Risk check
        can_enter, reason = self.risk_shield.can_allocate_notional_pct(lots * 100000 / risk_status.equity * 100)
        if not can_enter:
            logging.info(f"Risk blocked: {reason}")
            return

        # SL/TP (ATR-based)
        atr = latest_forces.get("gbp", CurrencyForce("gbp", 50, 0, 0, 0, 0, 0, False, 0)).atr
        sl_pips = max(15, atr * 1.5 * 10000) if atr > 0 else 20
        tp_pips = sl_pips * 2.0  # 2:1 R:R

        # Chain-of-Thought Entry
        if self.cot_logger:
            cot = CoTEntry(
                timestamp=datetime.now(timezone.utc).isoformat(),
                trade_id=trade_id,
                pair=pair,
                timeframe=tf,
                structure=f"Regime: {latest_regime} ({latest_regime_prob:.2f}), "
                          f"GBP force: {latest_forces.get('gbp', CurrencyForce('gbp', 50,0,0,0,0,0,False,0)).value:.1f}, "
                          f"USD force: {latest_forces.get('usd', CurrencyForce('usd', 50,0,0,0,0,0,False,0)).value:.1f}",
                context=f"TF: {tf}, Kill zones: {datetime.fromtimestamp(bar_time, tz=timezone.utc).hour}h UTC",
                force_snapshot={ccy: f.value for ccy, f in latest_forces.items()},
                analysis=f"Buy score: {buy_score:.3f}, Sell score: {sell_score:.3f}, "
                        f"Bayesian factor: {avg_bayesian:.3f}",
                strategy_signals={s.name: s.confidence for s in strategy_signals.values()},
                regime=latest_regime,
                regime_prob=latest_regime_prob,
                action=action,
                justification=f"Ensemble decision: {action} with confidence {confidence:.3f}. "
                             f"Strategy contributions: {buy_score:.3f} buy / {sell_score:.3f} sell",
                strategy_contributions={s.name: weights.get(s.name, 0) * s.confidence
                                       for s in strategy_signals.values()},
                sl_pips=sl_pips,
                tp_pips=tp_pips,
                risk_pct=lots * 100000 / risk_status.equity * 100,
                expected_r=tp_pips / sl_pips,
                expected_outcome=f"Expect {action} to reach TP ({tp_pips:.0f} pips) before SL ({sl_pips:.0f} pips)",
                learning_notes=f"Regime={latest_regime}, Delta forces={abs(latest_forces.get('gbp', CurrencyForce('gbp',50,0,0,0,0,0,False,0)).value - latest_forces.get('usd', CurrencyForce('usd',50,0,0,0,0,0,False,0)).value):.1f}",
                fatman_version=FATMAN_VERSION,
            )
            self.cot_logger.log(cot)
            self.stats["cot_logged"] += 1

        # Execute paper trade
        self._execute_paper_trade(trade_id, pair, tf, action, lots, sl_pips, tp_pips, bar_time,
                                 confidence, strategy_signals)

        self.stats["decisions_made"] += 1

        logging.info(f"DECISION: {trade_id} | {pair} {tf} | {action} {lots} lots | "
                     f"SL: {sl_pips:.0f} TP: {tp_pips:.0f} | Conf: {confidence:.3f}")

    def _execute_paper_trade(self, trade_id: str, pair: str, tf: str, action: str,
                            lots: float, sl_pips: float, tp_pips: float, bar_time: int,
                            confidence: float, strategy_signals: Dict[str, StrategySignal]):
        """Record paper trade hypothesis in ledger."""
        if self.config.observe_only:
            return
        # Current price (approximate from forces - would use actual close)
        entry_price = 1.3000  # Placeholder

        context = {
            "regime": self.latest_regime_by_tf.get((pair, tf), "UNKNOWN"),
            "regime_prob": self.latest_regime_prob_by_tf.get((pair, tf), 0.25),
            "strategy_signals": {s.name: s.metadata for s in strategy_signals.values()},
            "confidence": confidence,
            "bayesian_factors": {s.name: self.bayesian.get_recalibration_factor(pair, tf, s.name)
                                for s in strategy_signals.values()},
        }

        params = {
            "lots": lots,
            "sl_pips": sl_pips,
            "tp_pips": tp_pips,
            "strategy_weights": self.config.strategy_weights,
        }

        horizon_bars = {"m15": 12, "m30": 6, "h1": 3, "h4": 1}.get(tf, 4)

        self.paper_ledger.on_closed_bar(
            pair=pair,
            timeframe=tf.upper(),
            bar_time=bar_time,
            close=entry_price,
            action=action,
            strategy="ensemble",
            context=context,
            params=params,
            cost_pips=self.config.paper_cost_pips,
            horizon_bars=horizon_bars,
        )

        self.stats["paper_trades"] += 1

        # Schedule outcome resolution (simplified - would use actual price feed)
        task = asyncio.create_task(self._resolve_paper_trade(
            trade_id, pair, tf, action, entry_price, sl_pips, tp_pips, horizon_bars * 3600))
        self.pending_decisions[trade_id] = task
        def completed(done):
            self.pending_decisions.pop(trade_id, None)
            if not done.cancelled() and done.exception():
                logging.error("Paper task failed", exc_info=done.exception())
        task.add_done_callback(completed)

    async def _resolve_paper_trade(self, trade_id: str, pair: str, tf: str, action: str,
                                  entry_price: float, sl_pips: float, tp_pips: float,
                                  timeout_sec: float):
        """Resolve paper trade after timeout (simplified - random outcome for demo)."""
        await asyncio.sleep(min(timeout_sec, 300))  # Cap at 5 min for demo

        # Simulate outcome (in production: use actual price feed)
        import random
        win = random.random() < 0.55
        pips = tp_pips if win else -sl_pips
        net_pips = pips - self.config.paper_cost_pips

        # Update Bayesian
        for name in self.strategies:
            self.bayesian.update(pair, tf, name, win)

        # Check drift
        for name in self.strategies:
            if self.bayesian.detect_drift(pair, tf, name):
                self.stats["drift_detected"] += 1
                logging.warning(f"Drift detected: {pair} {tf} {name}")

        logging.info(f"PAPER RESOLVED: {trade_id} | {'WIN' if win else 'LOSS'} | "
                     f"Pips: {pips:.1f} | Net: {net_pips:.1f}")

    def get_stats(self) -> dict:
        uptime = time.time() - self.stats["start_time"]
        result = {
            **self.stats,
            "uptime_sec": uptime,
            "risk_status": asdict(self.risk_shield.get_status()) if self.risk_shield else None,
            "bayesian_posteriors": {
                k: {"alpha": v["alpha"], "beta": v["beta"], "wr": v["wins"]/max(1,v["wins"]+v["losses"])}
                for k, v in (self.bayesian.posteriors.items() if self.bayesian else [])
            },
        }
        if self.observer:
            result["observer"] = self.observer.get_stats()
        return result

    def stop(self):
        self.running = False
        if self._heartbeat_task is not None:
            self._heartbeat_task.cancel()
        for task in list(self.pending_decisions.values()):
            task.cancel()
        self.pending_decisions.clear()
        if self.zmq_sub is not None:
            self.zmq_sub.close(linger=0)
            self.zmq_sub = None
        if not self.zmq_ctx.closed:
            self.zmq_ctx.term()
        if self.observer:
            self.alert_router.close()
            self.observer.stop()
        logging.info("Cortex Live stopped")


# ──────────────────────────────────────────────────────────────────────────────
# ENTRY POINT
# ──────────────────────────────────────────────────────────────────────────────

def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%H:%M:%S",
    )


async def main(*, enable_telegram=False):
    setup_logging()

    from core.v10.v10_db_lens import default_source_db

    config = CortexConfig(observe_only=True, enable_telegram=enable_telegram, bootstrap_db_path=(
        os.environ.get("V10_CORTEX_BOOTSTRAP_DB", str(default_source_db())) or None
    ))

    cortex = CortexLive(config)

    try:
        await cortex.start()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    except Exception as e:
        logging.error(f"Cortex fatal error: {e}")
        return 1
    finally:
        if not cortex.zmq_ctx.closed:
            cortex.stop()

    return 0


def _run_main(argv=None):
    parser = argparse.ArgumentParser(description="Cortex V10 en observation")
    parser.add_argument("--enable-telegram", action="store_true", help="Activer les alertes Telegram")
    options = parser.parse_args([] if argv is None else argv)
    task = main(enable_telegram=True) if options.enable_telegram else main()
    if sys.platform == "win32":
        if sys.version_info >= (3, 12):
            return asyncio.run(task, loop_factory=asyncio.SelectorEventLoop)
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(task)


if __name__ == "__main__":
    sys.exit(_run_main(sys.argv[1:]))
