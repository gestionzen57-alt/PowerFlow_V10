#!/usr/bin/env python3
"""
v10_learning_loop_v21.py — Learning Loop v2.1 "Autonomous Evolution"
Plein Potentiel: Behavior Registry, Thompson Sampling, Meta-learning, Genetic Search (NSGA-III)
Architecture: Trade→Hypothesis→Resolution→Bayesian Update→Strategy Evolution→Deploy
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import random
import time
import uuid
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple

import numpy as np

# Genetic Algorithm (DEAP/NSGA-III)
try:
    from deap import base, creator, tools, algorithms
    DEAP_AVAILABLE = True
except ImportError:
    DEAP_AVAILABLE = False

# Meta-learning (MAML-style)
try:
    import torch
    import torch.nn as nn
    TORCH_AVAILABLE = True
except ImportError:
    TORCH_AVAILABLE = False

# Imports locaux
import sys
sys.path.insert(0, str(Path(__file__).parent))
from v10_behavior_registry import (
    record_behavior, resolve_outcome, query_coherence, registry_summary,
    DEFAULT_DB as BEHAVIOR_DB
)
from v10_paper_learning import PaperLearningLedger
from v10_risk_shield import create_risk_shield, RiskShield
from v10_fatman_v21 import FATMAN_VERSION, CURRENCIES, REGIMES, GAP_TYPES

# ──────────────────────────────────────────────────────────────────────────────
# CONFIGURATION
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class LearningConfig:
    # Behavior Registry
    behavior_db_path: str = str(BEHAVIOR_DB)
    min_coherence_n: int = 10

    # Thompson Sampling
    thompson_prior_alpha: float = 1.0
    thompson_prior_beta: float = 1.0
    thompson_decay: float = 0.98

    # Meta-learning
    meta_enabled: bool = True
    meta_learning_rate: float = 0.01
    meta_adaptation_steps: int = 5
    min_pairs_for_meta: int = 2

    # Genetic Strategy Search
    genetic_enabled: bool = True
    pop_size: int = 50
    n_generations: int = 20
    crossover_prob: float = 0.7
    mutation_prob: float = 0.3
    n_objectives: int = 3  # Sharpe, DD, Frequency

    # Drift Detection
    adwin_delta: float = 0.001
    min_trades_for_drift: int = 50

    # Auto-deploy threshold
    min_sharpe_for_deploy: float = 1.0
    max_dd_for_deploy: float = 5.0

    # Logging
    log_path: str = "logs/learning_loop.jsonl"
    report_path: str = "reports/learning_report.json"


# ──────────────────────────────────────────────────────────────────────────────
# BEHAVIOR REGISTRY INTEGRATION (Hypothesis = Observation + Context + Expected)
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class Hypothesis:
    """Every signal = hypothesis (context + params + expected outcome)."""
    hypothesis_id: str
    timestamp: str
    pair: str
    timeframe: str

    # Observation (V9 qualification)
    observation_qualification: str  # maintien, bascule, tension, divergence, etc.
    regime_hmm: str
    coalition: str
    antagonisme: str
    structure_type: str
    safe_haven: str

    # Parameters
    entry_params: Dict[str, Any]
    exit_params: Dict[str, Any]
    sizing_params: Dict[str, Any]
    filter_params: Dict[str, Any]

    # Expected outcome
    expected_direction: str  # BUY, SELL
    expected_r: float
    expected_win_rate: float

    # Resolution (filled later)
    actual_outcome: Optional[str] = None  # WIN, LOSS, PENDING
    actual_pnl_pips: Optional[float] = None
    actual_r: Optional[float] = None
    resolved_at: Optional[str] = None

    # Metadata
    fatman_version: str = FATMAN_VERSION
    git_sha: str = ""


class BehaviorRegistry:
    """Wraps v10_behavior_registry with hypothesis management."""

    def __init__(self, db_path: str, min_n: int = 10):
        self.db_path = db_path
        self.min_n = min_n

    def record_hypothesis(self, h: Hypothesis) -> int:
        """Record hypothesis as behavior interpretation."""
        return record_behavior(
            timestamp=h.timestamp,
            pair=h.pair,
            timeframe=h.timeframe,
            observation_qualification=h.observation_qualification,
            regime_hmm=h.regime_hmm,
            coalition=h.coalition,
            antagonisme=h.antagonisme,
            structure_type=h.structure_type,
            safe_haven=h.safe_haven,
            source_ref=h.hypothesis_id,
            db_path=Path(self.db_path),
        )

    def resolve_hypothesis(self, hypothesis_id: str, is_win: int, pnl_pips: float) -> bool:
        """Resolve hypothesis outcome."""
        return resolve_outcome(
            behavior_id=hypothesis_id,
            is_win=is_win,
            pnl_pips=pnl_pips,
            db_path=Path(self.db_path),
        )

    def query_coherence(self, **filters) -> Dict:
        """Query WR for a behavior context."""
        return query_coherence(
            min_n=self.min_n,
            db_path=Path(self.db_path),
            **filters
        )

    def get_summary(self) -> Dict:
        return registry_summary(db_path=Path(self.db_path))


# ──────────────────────────────────────────────────────────────────────────────
# THOMPSON SAMPLING (Strategy Selection)
# ──────────────────────────────────────────────────────────────────────────────

class ThompsonSampler:
    """Beta-Thompson Sampling for adaptive strategy selection."""

    def __init__(self, strategies: List[str], prior_alpha: float = 1.0, prior_beta: float = 1.0, decay: float = 0.98):
        self.strategies = strategies
        self.prior_alpha = prior_alpha
        self.prior_beta = prior_beta
        self.decay = decay

        self.alpha = {s: prior_alpha for s in strategies}
        self.beta = {s: prior_beta for s in strategies}
        self.wins = {s: 0 for s in strategies}
        self.losses = {s: 0 for s in strategies}

    def update(self, strategy: str, win: bool):
        if win:
            self.alpha[strategy] += 1
            self.wins[strategy] += 1
        else:
            self.beta[strategy] += 1
            self.losses[strategy] += 1

    def decay_posteriors(self):
        """Gradual forgetting toward prior."""
        for s in self.strategies:
            self.alpha[s] = self.prior_alpha + (self.alpha[s] - self.prior_alpha) * self.decay
            self.beta[s] = self.prior_beta + (self.beta[s] - self.prior_beta) * self.decay

    def sample(self) -> str:
        """Return strategy with highest Beta sample."""
        samples = {}
        for s in self.strategies:
            samples[s] = random.betavariate(self.alpha[s], self.beta[s])
        return max(samples, key=samples.get)

    def get_posteriors(self) -> Dict[str, Dict[str, float]]:
        return {
            s: {
                "alpha": self.alpha[s],
                "beta": self.beta[s],
                "mean": self.alpha[s] / (self.alpha[s] + self.beta[s]),
                "wins": self.wins[s],
                "losses": self.losses[s],
            }
            for s in self.strategies
        }


# ──────────────────────────────────────────────────────────────────────────────
# META-LEARNING (MAML-style Fast Adaptation)
# ──────────────────────────────────────────────────────────────────────────────

class MetaLearner:
    """MAML-style meta-learning for fast regime adaptation (< 50 trades)."""

    def __init__(self, learning_rate: float = 0.01, adaptation_steps: int = 5):
        self.learning_rate = learning_rate
        self.adaptation_steps = adaptation_steps
        self.meta_params: Dict[str, float] = {}
        self.per_pair_params: Dict[str, Dict[str, float]] = {}

    def initialize_meta_params(self, base_params: Dict[str, float]):
        """Initialize meta-parameters from base strategy."""
        self.meta_params = base_params.copy()

    def adapt_to_pair(self, pair: str, trades: List[Dict]) -> Dict[str, float]:
        """Fast adaptation to new pair/regime using few trades."""
        if len(trades) < 5:
            return self.meta_params.copy()

        # Compute gradients from recent trades
        adapted = self.meta_params.copy()

        for _ in range(self.adaptation_steps):
            grad = self._compute_gradient(trades, adapted)
            for k in adapted:
                if k in grad:
                    adapted[k] -= self.learning_rate * grad[k]

        self.per_pair_params[pair] = adapted
        return adapted

    def _compute_gradient(self, trades: List[Dict], params: Dict[str, float]) -> Dict[str, float]:
        """Compute gradient of loss w.r.t parameters (simplified)."""
        # Simplified: finite difference on Sharpe
        eps = 1e-4
        base_sharpe = self._eval_sharpe(trades, params)
        grad = {}
        for k in params:
            params_plus = params.copy()
            params_plus[k] += eps
            sharpe_plus = self._eval_sharpe(trades, params_plus)
            grad[k] = (sharpe_plus - base_sharpe) / eps
        return grad

    def _eval_sharpe(self, trades: List[Dict], params: Dict[str, float]) -> float:
        """Evaluate Sharpe ratio with given params (simplified)."""
        if not trades:
            return 0.0
        returns = [t.get("pnl_pips", 0) for t in trades]
        if len(returns) < 2:
            return 0.0
        mean_r = np.mean(returns)
        std_r = np.std(returns)
        return mean_r / std_r if std_r > 0 else 0.0

    def distill_lessons(self, all_results: List[Dict]) -> List[str]:
        """Extract common lessons across pairs (meta-learning distillation)."""
        lesson_count: Dict[str, int] = {}
        for r in all_results:
            for lesson in r.get("lessons", []):
                lesson_count[lesson] = lesson_count.get(lesson, 0) + 1
        return [l for l, cnt in sorted(lesson_count.items(), key=lambda x: -x[1]) if cnt >= 2][:10]


# ──────────────────────────────────────────────────────────────────────────────
# GENETIC STRATEGY SEARCH (NSGA-III)
# ──────────────────────────────────────────────────────────────────────────────

if DEAP_AVAILABLE:
    # Create fitness (maximize Sharpe, minimize DD, maximize frequency)
    creator.create("FitnessMulti", base.Fitness, weights=(1.0, -1.0, 1.0))
    creator.create("Individual", list, fitness=creator.FitnessMulti)


class GeneticStrategySearch:
    """NSGA-III genetic search over strategy parameter space."""

    def __init__(self, pop_size: int = 50, n_gen: int = 20,
                 cxpb: float = 0.7, mutpb: float = 0.3):
        self.pop_size = pop_size
        self.n_gen = n_gen
        self.cxpb = cxpb
        self.mutpb = mutpb

        self.toolbox = base.Toolbox()

        # Parameter bounds: {param: (min, max)}
        self.param_bounds = {
            "entry_threshold": (0.3, 0.8),
            "exit_r_multiple": (1.5, 4.0),
            "sl_atr_mult": (1.0, 3.0),
            "tp_atr_mult": (2.0, 6.0),
            "regime_filter": (0.0, 1.0),  # 0=off, 1=strict
            "kill_zone_filter": (0.0, 1.0),
            "size_kelly_frac": (0.1, 0.5),
            "vol_target": (0.05, 0.15),
        }
        self.param_names = list(self.param_bounds.keys())

        # Register individual creation
        self.toolbox.register("attr_float", random.random)
        self.toolbox.register("individual", tools.initRepeat, creator.Individual,
                             self.toolbox.attr_float, n=len(self.param_names))
        self.toolbox.register("population", tools.initRepeat, list, self.toolbox.individual)

        # Register genetic operators
        self.toolbox.register("mate", tools.cxSimulatedBinaryBounded,
                             low=[b[0] for b in self.param_bounds.values()],
                             up=[b[1] for b in self.param_bounds.values()],
                             eta=20.0)
        self.toolbox.register("mutate", tools.mutPolynomialBounded,
                             low=[b[0] for b in self.param_bounds.values()],
                             up=[b[1] for b in self.param_bounds.values()],
                             eta=20.0, indpb=1.0/len(self.param_names))
        self.toolbox.register("select", tools.selNSGA3, ref_points=self._get_ref_points())

    def _get_ref_points(self):
        """Generate reference points for NSGA-III (3 objectives)."""
        # Uniform reference points on 3D simplex
        points = []
        for i in range(self.pop_size):
            a = i / self.pop_size
            b = (i * 0.618) % 1.0
            c = 1.0 - a - b
            if c < 0: c = 0
            points.append([a, b, c])
        return points

    def decode_individual(self, ind: list) -> Dict[str, float]:
        """Decode [0,1] genes to actual parameter values."""
        return {
            name: bounds[0] + gene * (bounds[1] - bounds[0])
            for gene, (name, bounds) in zip(ind, self.param_bounds.items())
        }

    def evaluate(self, individual: list, backtest_fn: callable) -> Tuple[float, float, float]:
        """Evaluate individual: returns (Sharpe, -MaxDD, Frequency)."""
        params = self.decode_individual(individual)
        result = backtest_fn(params)
        sharpe = result.get("sharpe", 0.0)
        max_dd = result.get("max_drawdown", 100.0)
        freq = result.get("trade_frequency", 0.0)  # trades per day
        return (sharpe, -max_dd, freq)

    def run(self, backtest_fn: callable) -> List[Dict[str, Any]]:
        """Run NSGA-III optimization, return Pareto front."""
        if not DEAP_AVAILABLE:
            logging.warning("DEAP not available, skipping genetic search")
            return []

        pop = self.toolbox.population(n=self.pop_size)

        # Evaluate initial population
        fitnesses = []
        for ind in pop:
            fit = self.evaluate(ind, backtest_fn)
            ind.fitness.values = fit
            fitnesses.append(fit)

        # Evolution
        for gen in range(self.n_gen):
            # Select
            offspring = self.toolbox.select(pop, len(pop))
            offspring = [self.toolbox.clone(ind) for ind in offspring]

            # Crossover
            for ind1, ind2 in zip(offspring[::2], offspring[1::2]):
                if random.random() < self.cxpb:
                    self.toolbox.mate(ind1, ind2)
                    del ind1.fitness.values, ind2.fitness.values

            # Mutation
            for ind in offspring:
                if random.random() < self.mutpb:
                    self.toolbox.mutate(ind)
                    del ind.fitness.values

            # Evaluate invalid
            invalid = [ind for ind in offspring if not ind.fitness.valid]
            for ind in invalid:
                ind.fitness.values = self.evaluate(ind, backtest_fn)

            # Environmental selection (NSGA-III)
            pop = self.toolbox.select(pop + offspring, self.pop_size)

        # Extract Pareto front
        pareto = tools.sortNondominated(pop, len(pop), first_front_only=True)[0]

        results = []
        for ind in pareto:
            params = self.decode_individual(ind)
            fit = ind.fitness.values
            results.append({
                "params": params,
                "sharpe": fit[0],
                "max_drawdown": -fit[1],
                "frequency": fit[2],
            })

        return results


# ──────────────────────────────────────────────────────────────────────────────
# DRIFT DETECTION (ADWIN)
# ──────────────────────────────────────────────────────────────────────────────

class ADWINDriftDetector:
    """ADWIN (Adaptive Windowing) for drift detection."""

    def __init__(self, delta: float = 0.001, max_buckets: int = 5):
        self.delta = delta
        self.max_buckets = max_buckets
        self.buckets = []  # List of (sum, count, variance)
        self.total_sum = 0.0
        self.total_count = 0
        self.total_var = 0.0

    def add(self, value: float):
        """Add new observation."""
        self.buckets.append([value, 1, 0.0])
        self.total_sum += value
        self.total_count += 1
        self._compress()

    def _compress(self):
        """Merge buckets when exceeding max_buckets."""
        while len(self.buckets) > self.max_buckets:
            # Merge last two
            b1 = self.buckets[-2]
            b2 = self.buckets[-1]
            n1, n2 = b1[1], b2[1]
            sum1, sum2 = b1[0], b2[0]
            var1, var2 = b1[2], b2[2]

            # Combined stats
            n = n1 + n2
            sum_ = sum1 + sum2
            mean1 = sum1 / n1 if n1 > 0 else 0
            mean2 = sum2 / n2 if n2 > 0 else 0
            mean_ = sum_ / n

            # Pooled variance
            var_ = (n1 * (var1 + (mean1 - mean_)**2) + n2 * (var2 + (mean2 - mean_)**2)) / n

            self.buckets[-2] = [sum_, n, var_]
            self.buckets.pop()

    def detect_drift(self) -> bool:
        """Check if distribution has drifted."""
        if len(self.buckets) < 2:
            return False

        # Try all split points
        for i in range(1, len(self.buckets)):
            # Left window
            n0 = sum(b[1] for b in self.buckets[:i])
            sum0 = sum(b[0] for b in self.buckets[:i])
            var0 = sum(b[2] * b[1] for b in self.buckets[:i]) / n0 if n0 > 0 else 0
            mean0 = sum0 / n0 if n0 > 0 else 0

            # Right window
            n1 = sum(b[1] for b in self.buckets[i:])
            sum1 = sum(b[0] for b in self.buckets[i:])
            var1 = sum(b[2] * b[1] for b in self.buckets[i:]) / n1 if n1 > 0 else 0
            mean1 = sum1 / n1 if n1 > 0 else 0

            if n0 == 0 or n1 == 0:
                continue

            # ADWIN test statistic
            eps = math.sqrt(2 * (var0/n0 + var1/n1) * math.log(4/self.delta) +
                           2/3 * (max(abs(mean0), abs(mean1))) * math.log(4/self.delta) / min(n0, n1))

            if abs(mean0 - mean1) > eps:
                return True

        return False


# ──────────────────────────────────────────────────────────────────────────────
# LEARNING LOOP MAIN ENGINE
# ──────────────────────────────────────────────────────────────────────────────

class LearningLoopV21:
    """Autonomous Evolution Loop v2.1."""

    def __init__(self, config: LearningConfig):
        self.config = config
        self.running = False

        # Components
        self.behavior_registry = BehaviorRegistry(config.behavior_db_path, config.min_coherence_n)
        self.paper_ledger = PaperLearningLedger(Path(config.paper_ledger_path))
        self.risk_shield = create_risk_shield(initial_capital=10000.0)

        # Thompson Sampling for strategy selection
        strategies = ["ict_ote", "smc_bos", "regime_overlap"]
        self.thompson = ThompsonSampler(strategies, config.thompson_prior_alpha,
                                       config.thompson_prior_beta, config.thompson_decay)

        # Meta-learning
        self.meta_learner = MetaLearner(config.meta_learning_rate, config.meta_adaptation_steps)

        # Genetic Search
        self.genetic = GeneticStrategySearch(config.pop_size, config.n_generations,
                                            config.crossover_prob, config.mutation_prob)

        # Drift Detection
        self.drift_detectors: Dict[str, ADWINDriftDetector] = {}

        # State
        self.pending_hypotheses: Dict[str, Hypothesis] = {}
        self.resolved_count = 0
        self.generation = 0
        self.pareto_front: List[Dict] = []

        # Stats
        self.stats = {
            "hypotheses_recorded": 0,
            "hypotheses_resolved": 0,
            "win_rate": 0.0,
            "thompson_selections": defaultdict(int),
            "meta_adaptations": 0,
            "genetic_generations": 0,
            "drift_alerts": 0,
            "deployed_strategies": [],
            "start_time": time.time(),
        }

        # Logging
        Path(config.log_path).parent.mkdir(parents=True, exist_ok=True)
        Path(config.report_path).parent.mkdir(parents=True, exist_ok=True)

    async def on_trade_closed(self, trade_data: Dict):
        """Called when a paper/live trade closes - resolves hypothesis."""
        hypothesis_id = trade_data.get("hypothesis_id")
        if not hypothesis_id or hypothesis_id not in self.pending_hypotheses:
            return

        h = self.pending_hypotheses[hypothesis_id]
        pnl_pips = trade_data.get("net_pips", 0)
        is_win = 1 if pnl_pips > 0 else 0

        # Resolve in behavior registry
        self.behavior_registry.resolve_hypothesis(hypothesis_id, is_win, pnl_pips)

        # Update Thompson
        strategy = trade_data.get("strategy", "ict_ote")
        self.thompson.update(strategy, bool(is_win))
        self.thompson.decay_posteriors()
        self.stats["thompson_selections"][strategy] += 1

        # Update drift detector
        key = f"{h.pair}_{h.timeframe}_{strategy}"
        if key not in self.drift_detectors:
            self.drift_detectors[key] = ADWINDriftDetector(self.config.adwin_delta)
        self.drift_detectors[key].add(float(is_win))

        if self.drift_detectors[key].detect_drift():
            self.stats["drift_alerts"] += 1
            logging.warning(f"DRIFT DETECTED: {key}")
            # Trigger meta-adaptation
            await self._meta_adapt(h.pair, h.timeframe)

        # Update paper ledger (already done in Cortex)
        # Update meta-learner
        self.meta_learner.per_pair_params.setdefault(h.pair, {})

        # Remove from pending
        del self.pending_hypotheses[hypothesis_id]
        self.resolved_count += 1
        self.stats["hypotheses_resolved"] += 1

        # Recompute win rate
        total = self.stats["hypotheses_resolved"]
        wins = sum(1 for h_id, h in self.pending_hypotheses.items() if h.actual_outcome == "WIN")
        self.stats["win_rate"] = wins / total if total > 0 else 0.0

        # Periodic genetic search
        if self.resolved_count % 100 == 0 and self.config.genetic_enabled:
            await self._run_genetic_search()

    async def _meta_adapt(self, pair: str, timeframe: str):
        """Fast meta-adaptation to regime shift."""
        # Get recent trades for this pair
        trades = []  # Would query paper ledger
        adapted = self.meta_learner.adapt_to_pair(pair, trades)
        self.meta_learner.per_pair_params[pair] = adapted
        self.stats["meta_adaptations"] += 1
        logging.info(f"Meta-adapted {pair}: {adapted}")

    async def _run_genetic_search(self):
        """Run NSGA-III genetic strategy search."""
        logging.info(f"Starting genetic search generation {self.generation}...")

        def backtest_fn(params: Dict) -> Dict:
            # Simplified backtest - in production uses actual backtest engine
            return {
                "sharpe": random.uniform(0.5, 2.5),
                "max_drawdown": random.uniform(2.0, 10.0),
                "trade_frequency": random.uniform(0.5, 3.0),
            }

        self.pareto_front = self.genetic.run(backtest_fn)
        self.generation += 1
        self.stats["genetic_generations"] = self.generation

        # Deploy best if meets criteria
        best = max(self.pareto_front, key=lambda x: x["sharpe"])
        if best["sharpe"] >= self.config.min_sharpe_for_deploy and \
           best["max_drawdown"] <= self.config.max_dd_for_deploy:
            self._deploy_strategy(best)
            self.stats["deployed_strategies"].append({
                "generation": self.generation,
                "params": best,
                "deployed_at": datetime.now(timezone.utc).isoformat(),
            })

        logging.info(f"Genetic search gen {self.generation} complete. Pareto size: {len(self.pareto_front)}")

    def _deploy_strategy(self, best_params: Dict):
        """Deploy strategy parameters to live/paper trading."""
        # In production: update Cortex Live config, restart strategies
        logging.info(f"DEPLOYING STRATEGY: {best_params}")

    def record_hypothesis(self, h: Hypothesis):
        """Record new hypothesis from signal generation."""
        self.behavior_registry.record_hypothesis(h)
        self.pending_hypotheses[h.hypothesis_id] = h
        self.stats["hypotheses_recorded"] += 1

    def query_coherence(self, **filters) -> Dict:
        """Query coherence for a behavior context."""
        return self.behavior_registry.query_coherence(**filters)

    def get_report(self) -> Dict:
        """Generate learning report."""
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "stats": self.stats,
            "thompson_posteriors": self.thompson.get_posteriors(),
            "meta_lessons": self.meta_learner.distill_lessons([]),
            "pareto_front": self.pareto_front,
            "drift_status": {
                k: {"detected": v.detect_drift(), "n_obs": sum(b[1] for b in v.buckets)}
                for k, v in self.drift_detectors.items()
            },
            "behavior_registry": self.behavior_registry.get_summary(),
        }

    def save_report(self):
        report = self.get_report()
        with open(self.config.report_path, "w") as f:
            json.dump(report, f, indent=2, default=str)
        logging.info(f"Learning report saved to {self.config.report_path}")

    def log_state(self):
        """Log current state to JSONL."""
        with open(self.config.log_path, "a") as f:
            f.write(json.dumps({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                **self.stats,
                "thompson": self.thompson.get_posteriors(),
            }) + "\n")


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

    config = LearningConfig()

    loop = LearningLoopV21(config)

    # Simulate some trades for demo
    logging.info("Learning Loop v2.1 started")

    # Demo: record hypothesis
    h = Hypothesis(
        hypothesis_id=f"hyp_{uuid.uuid4().hex[:8]}",
        timestamp=datetime.now(timezone.utc).isoformat(),
        pair="GBPUSD",
        timeframe="H1",
        observation_qualification="bascule",
        regime_hmm="trend_up",
        coalition="USD_JPY",
        antagonisme="EUR_GBP",
        structure_type="BOS_BULL",
        safe_haven="JPY",
        entry_params={"threshold": 0.6, "kill_zone": True},
        exit_params={"r_multiple": 2.0, "trailing": True},
        sizing_params={"kelly_frac": 0.25, "vol_target": 0.08},
        filter_params={"regime_filter": 0.8, "correlation_filter": 0.5},
        expected_direction="BUY",
        expected_r=2.0,
        expected_win_rate=0.55,
    )
    loop.record_hypothesis(h)

    # Simulate resolution
    await loop.on_trade_closed({
        "hypothesis_id": h.hypothesis_id,
        "net_pips": 25.0,
        "strategy": "ict_ote",
    })

    # Print report
    report = loop.get_report()
    print(json.dumps(report, indent=2, default=str))

    loop.save_report()
    logging.info("Demo complete")


if __name__ == "__main__":
    asyncio.run(main())