#!/usr/bin/env python3
"""
v10_cortex_live.py — Cortex Live "Decision Engine v1"
Plein Potentiel: Chain-of-Thought structuré, Multi-stratégie, Bayesian Recalibration, Risk Parity
Architecture: Consomme ZMQ 5555, produit décisions + paper trades, loggue CoT + embeddings.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
import random
import time
import uuid
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple

import numpy as np
import zmq
import zmq.asyncio

# Bayesian optimization
try:
    import optuna
    OPTUNA_AVAILABLE = True
except ImportError:
    OPTUNA_AVAILABLE = False

# Vector embeddings for semantic search
try:
    from sentence_transformers import SentenceTransformer
    EMBEDDINGS_AVAILABLE = True
except ImportError:
    EMBEDDINGS_AVAILABLE = False

# Ledoit-Wolf covariance shrinkage
try:
    from sklearn.covariance import LedoitWolf
    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False

# Imports locaux
import sys
sys.path.insert(0, str(Path(__file__).parent))
from v10_fatman_v21 import (
    FATMAN_VERSION, FATMAN_PARAMS, CURRENCIES,
    Bar, CurrencyForce, ForcesSnapshot,
    REGIMES, GAP_TYPES,
)
from v10_risk_shield import create_risk_shield, RiskShield, Position
from v10_paper_learning import PaperLearningLedger

# ──────────────────────────────────────────────────────────────────────────────
# CONFIGURATION
# ──────────────────────────────────────────────────────────────────────────────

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
    observe_only: bool = True


# ──────────────────────────────────────────────────────────────────────────────
# CHAIN-OF-THOUGHT STRUCTURED LOGGING (R5)
# ──────────────────────────────────────────────────────────────────────────────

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
    fatman_version: str = FATMAN_VERSION

    def to_json(self) -> str:
        return json.dumps(asdict(self), separators=(",", ":"))


class CoTLogger:
    """Structured CoT logging with vector embeddings for semantic search."""

    def __init__(self, log_path: str, embedding_model: str = "all-MiniLM-L6-v2"):
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.embedding_model = None
        if EMBEDDINGS_AVAILABLE:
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
        if not SKLEARN_AVAILABLE:
            return

        # Build returns matrix
        min_len = min(len(self.returns_history[a]) for a in self.assets if self.returns_history[a])
        if min_len < 30:
            return

        returns_matrix = np.column_stack([
            list(self.returns_history[a])[-min_len:] for a in self.assets
        ])

        # Ledoit-Wolf shrinkage
        lw = LedoitWolf(shrinkage=self.shrinkage)
        self.correlation_matrix = lw.fit(returns_matrix).correlation_


# ──────────────────────────────────────────────────────────────────────────────
# CORTEX LIVE MAIN ENGINE
# ──────────────────────────────────────────────────────────────────────────────

class CortexLive:
    """Cortex Live Decision Engine v1."""

    def __init__(self, config: CortexConfig):
        self.config = config
        self.running = False

        # ZMQ
        self.zmq_ctx = zmq.asyncio.Context()
        self.zmq_sub: Optional[zmq.asyncio.Socket] = None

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
        self.latest_forces_by_tf: Dict[str, Dict[str, CurrencyForce]] = defaultdict(dict)
        self.latest_regime_by_tf = {}
        self.latest_regime_prob_by_tf = {}
        self.force_history_by_tf = defaultdict(lambda: defaultdict(lambda: deque(maxlen=100)))
        self.pending_decisions: Dict[str, asyncio.Task] = {}

        # Stats
        self.stats = {
            "decisions_made": 0,
            "paper_trades": 0,
            "cot_logged": 0,
            "drift_detected": 0,
            "start_time": time.time(),
        }

    async def start(self):
        self.running = True

        self.zmq_sub = self.zmq_ctx.socket(zmq.SUB)
        self.zmq_sub.connect(self.config.zmq_sub_addr)
        for topic in self.config.topics:
            self.zmq_sub.setsockopt_string(zmq.SUBSCRIBE, topic)
        self.zmq_sub.setsockopt(zmq.RCVTIMEO, 1000)

        logging.info(f"Cortex Live started, subscribing to {self.config.zmq_sub_addr}")
        logging.info(f"Strategies: {list(self.strategies.keys())}")
        logging.info(f"Risk: DD {self.config.max_drawdown_pct}%, Pos {self.config.max_position_pct}%, Lev {self.config.max_leverage}x")
        logging.info(f"Observe-only mode: {self.config.observe_only}")

        while self.running:
            try:
                topic, msg = await self.zmq_sub.recv_multipart(flags=zmq.NOBLOCK)
                await self._process_message(topic.decode(), msg)
            except zmq.Again:
                await asyncio.sleep(0.01)
            except Exception as e:
                logging.error(f"ZMQ error: {e}")
                await asyncio.sleep(1)

    async def _process_message(self, topic: str, msg: bytes):
        try:
            data = json.loads(msg.decode())
        except json.JSONDecodeError:
            return

        if topic.startswith("forming.") or topic.startswith("closed."):
            tf = topic.split(".")[1]
            forces = data.get("forces", {})
            regime = data.get("regime", "UNKNOWN")
            regime_prob = data.get("regime_prob", 0.25) if "regime_prob" in data else 0.25
            bar_time = data.get("bar_time", 0)
            symbol = data.get("symbol", "GBPUSD")
            close = data.get("close", 0.0)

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

                self.latest_forces_by_tf[tf][ccy] = force
                self.force_history_by_tf[tf][ccy].append(force.value)

            self.latest_regime_by_tf[tf] = regime
            self.latest_regime_prob_by_tf[tf] = regime_prob

            # Log received closed bar explicitly
            if topic.startswith("closed."):
                logging.info(f"[CORTEX_RX] topic={topic} symbol={symbol} bar_time={bar_time} close={close}")

            # Make decision on closed bars (not forming) - but only if not observe_only
            if topic.startswith("closed.") and self._should_decide(tf) and not self.config.observe_only:
                await self._make_decision(tf, bar_time)

        elif topic == "ticks.m1":
            # Tick data for scalping (future use)
            pass

    def _should_decide(self, tf: str) -> bool:
        """Decide on decision timeframes (avoid overtrading)."""
        # Only decide on M15, M30, H1, H4 for swing; M1/M5 for scalping
        return tf in ["m15", "m30", "h1", "h4"]

    async def _make_decision(self, tf: str, bar_time: int):
        """Core decision logic with CoT logging."""
        if self.config.observe_only:
            return
        latest_forces = self.latest_forces_by_tf[tf]
        latest_regime = self.latest_regime_by_tf.get(tf, "UNKNOWN")
        latest_regime_prob = self.latest_regime_prob_by_tf.get(tf, 0.25)
        force_history = self.force_history_by_tf[tf]
        trade_id = f"{tf}_{bar_time}_{uuid.uuid4().hex[:8]}"
        pair = "GBPUSD"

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
            "regime": self.latest_regime_by_tf.get(tf, "UNKNOWN"),
            "regime_prob": self.latest_regime_prob_by_tf.get(tf, 0.25),
            "strategy_signals": {s.name: s.metadata for s in strategy_signals.values()},
            "confidence": confidence,
            "bayesian_factors": {s.name: self.bayesian.get_recalibration_factor(pair, tf, s.name)
                                for s in strategy_signals},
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
        asyncio.create_task(self._resolve_paper_trade(trade_id, pair, tf, action,
                                                     entry_price, sl_pips, tp_pips,
                                                     horizon_bars * 3600))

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
        return {
            **self.stats,
            "uptime_sec": uptime,
            "risk_status": asdict(self.risk_shield.get_status()),
            "bayesian_posteriors": {
                k: {"alpha": v["alpha"], "beta": v["beta"], "wr": v["wins"]/max(1,v["wins"]+v["losses"])}
                for k, v in self.bayesian.posteriors.items()
            },
        }

    def stop(self):
        self.running = False
        if self.zmq_sub:
            self.zmq_sub.close()
        self.zmq_ctx.term()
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


async def main():
    setup_logging()

    config = CortexConfig()

    # Ensure log directory exists
    Path(config.cot_log_path).parent.mkdir(parents=True, exist_ok=True)

    cortex = CortexLive(config)

    try:
        await cortex.start()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        logging.error(f"Cortex fatal error: {e}")
        return 1

    return 0


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    exit(exit_code)