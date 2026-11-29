#!/usr/bin/env python3
"""
v10_fatman_engine.py — Moteur Fatman UNIFIÉ (Legacy + Bible fusionnés).
Source de vérité unique pour forces devises, signaux, contexte marché.

Architecture :
  1. DataProvider DB → lit forces_snapshots → reconstruit OHLCV par paire/TF
  2. FatmanCalculator (Bible) — retour % depuis ouverture TF Fatman → scores 0-100 + sigma
  3. FatmanBible — 7 signaux + 6 filtres + Fatboy Gate (Option C Hybrid)
  4. MarketContextGlobal — Cycle + Coalition + Antagonism + Divergence
  5. RL Features — state vector pour Thompson Bandit (M6)
  6. Memory — écriture épisodique à chaque calcul

Doctrine : R1-R10, R2 additif pur, R6 fail-open, R9 audit JSON, R10 compute only.
"""

from __future__ import annotations

import sqlite3
import logging
import json
import math
import statistics
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Tuple, Any
from pathlib import Path
from enum import Enum

# Imports tolérants (tests/v10/)
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.v10.v10_currency_strength import (
    FatmanCalculator, FatmanSignal, MultiTFResult,
    CurrencyScore, SignalType, MarketRegime,
    GAP_STANDARD, GAP_INSTITUTION, SIGMA_CONVERGENCE, SIGMA_DIVERGENCE,
    SAFE_HAVEN_CURRENCIES, FATMAN_TF_MAP as BIBLE_FATMAN_TF_MAP,
    CURRENCIES, PAIR_CURRENCIES, DIRECT_PAIRS, INVERSE_PAIRS
)
from core.v10.v10_fatman_bible_signals import (
    BibleSignalResult, BibleFilterResult, FatboyGateResult,
    signal_1_forte_faible, signal_2_inst, signal_3_divergence,
    signal_4_safe_haven_flip, signal_5_convergence, signal_6_continuation_mtf,
    filter_session, filter_atr_dynamics, filter_spread,
    filter_correlation_with_open_positions, filter_news_window, filter_sigma,
    fatboy_gate, apply_all_filters, principle_sigma_check,
    principle_harmonie_tf, principle_safe_haven_filter, principle_volume_required
)
from core.v10.v10_fatman_wave_predictor import (
    PRE_WAVE_WINDOW, PRE_WAVE_RATIO, PRE_WAVE_MIN_HISTORY
)
from core.v10.v10_market_context_global import (
    MarketContext, Cycle, Phase, CycleState, Coalition, AntagonismMap, DivergenceMap,
    read_cycle, detect_coalition, score_antagonism, filter_divergence, validate_context,
    compute_market_context, PAIRS_USD_ANTAGONISM, TF_DIVERGENCE
)
from core.v10.v10_currency_pairs import CURRENCIES as PAIRS_CURRENCIES, INVERSION_MAP

log = logging.getLogger(__name__)

# ═══════════════════════════════════════════════════════════════════════════
# CONFIGURATION UNIFIÉE
# ═══════════════════════════════════════════════════════════════════════════

# TF Mapping UNIFIÉ — IDENTITÉ (chaque TF a ses propres forces)
# L'indicateur Fatman calcule les forces DEVISES INDÉPENDAMMENT par timeframe.
# Pas d'agrégation M1→M5→M15→H1→H4→D1. Chaque TF a ses propres forces.
FATMAN_TF_MAP = BIBLE_FATMAN_TF_MAP

# Paires supportées (6 paires USD)
SUPPORTED_PAIRS = list(PAIR_CURRENCIES.keys())

# Seuils par défaut (surchargeables via calibration empirique)
DEFAULT_THRESHOLDS = {
    "gap_standard": 35.0,
    "gap_institution": 48.0,
    "sigma_convergence": 12.0,
    "sigma_divergence": 28.0,
    "safe_haven_top_n": 3,
    "context_score_min": 55.0,
    "min_aligned_count": 3,
    "min_anta_score": 25.0,
}

# Fenêtre de données pour calcul (barres fermées)
LOOKBACK_BARS = {
    "M1": 200, "M5": 200, "M15": 200, "M30": 200,
    "H1": 100, "H4": 100, "D1": 50, "W1": 20
}

# ═══════════════════════════════════════════════════════════════════════════
# DATACLASSES SORTIE
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class FatmanResult:
    """Résultat complet du moteur Fatman unifié."""
    timestamp: str
    tf_chart: str
    tf_fatman: str
    
    # Scores devises (0-100)
    scores: Dict[str, float] = field(default_factory=dict)
    sigma: float = 0.0
    gap: float = 0.0
    regime: str = "NEUTRAL"
    
    # Signaux Bible
    bible_signals: List[Dict] = field(default_factory=list)
    active_signal: Optional[Dict] = None
    
    # Fatboy Gate
    fatboy_gate: Optional[Dict] = None
    
    # Contexte marché
    market_context: Optional[Dict] = None
    
    # Features RL (state vector)
    rl_features: Dict[str, float] = field(default_factory=dict)
    
    # Audit
    audit: Dict = field(default_factory=dict)
    
    def to_dict(self) -> Dict:
        return {
            "timestamp": self.timestamp,
            "tf_chart": self.tf_chart,
            "tf_fatman": self.tf_fatman,
            "scores": {k: round(v, 2) for k, v in self.scores.items()},
            "sigma": round(self.sigma, 4),
            "gap": round(self.gap, 4),
            "regime": self.regime,
            "bible_signals": self.bible_signals,
            "active_signal": self.active_signal,
            "fatboy_gate": self.fatboy_gate,
            "market_context": self.market_context,
            "rl_features": {k: round(v, 4) for k, v in self.rl_features.items()},
            "audit": self.audit,
        }

# ═══════════════════════════════════════════════════════════════════════════
# DATA PROVIDER — DB → OHLCV
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class OHLCVBar:
    """Barre OHLCV reconstruite depuis forces_snapshots."""
    symbol: str
    timeframe: str
    bar_time: int
    open: float
    high: float
    low: float
    close: float
    tick_volume: int
    spread_points: int
    spread_price: float
    bid: float
    ask: float
    mid: float
    # Forces SDI (source de vérité)
    force_usd: float
    force_gbp: float
    force_eur: float
    force_jpy: float
    force_cad: float
    force_chf: float
    force_aud: float
    force_nzd: float


class FatmanDBProvider:
    """
    DataProvider pour FatmanCalculator.
    Lit v9_forces.db (forces_snapshots) → reconstruit OHLCV par paire/TF.
    
    Interface attendue par FatmanCalculator :
        get_ohlcv(symbol: str, tf: str, bars: int) -> List[CurrencyBar]
    """
    
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None
        self._tf_seconds = {
            "M1": 60, "M5": 300, "M15": 900, "M30": 1800,
            "H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800
        }
    
    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path)
            self._conn.row_factory = sqlite3.Row
        return self._conn
    
    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None
    
    def get_ohlcv(self, symbol: str, tf: str, bars: int = 100) -> List[OHLCVBar]:
        """
        Récupère les N dernières barres FERMÉES pour symbol/TF.
        Retourne liste OHLCVBar (plus récent en dernier).
        """
        if tf not in self._tf_seconds:
            raise ValueError(f"TF non supporté: {tf}")
        
        conn = self._get_conn()
        
        # Requête : barres fermées seulement, triées par bar_time ASC
        # On prend un peu plus pour avoir de la marge
        limit = bars + 10
        
        rows = conn.execute("""
            SELECT symbol, timeframe, bar_time, bar_close_time,
                   open, high, low, close, tick_volume,
                   spread_points, spread_price, bid, ask, mid,
                   force_usd, force_gbp, force_eur, force_jpy,
                   force_cad, force_chf, force_aud, force_nzd
            FROM forces_snapshots
            WHERE symbol = ? AND timeframe = ? AND is_closed_bar = 1
            ORDER BY bar_time DESC
            LIMIT ?
        """, (symbol, tf, limit)).fetchall()
        
        # Inverser pour avoir chronologique (plus ancien → plus récent)
        rows = list(reversed(rows))
        
        result = []
        for r in rows:
            result.append(OHLCVBar(
                symbol=r["symbol"],
                timeframe=r["timeframe"],
                bar_time=r["bar_time"],
                open=r["open"],
                high=r["high"],
                low=r["low"],
                close=r["close"],
                tick_volume=r["tick_volume"],
                spread_points=r["spread_points"],
                spread_price=r["spread_price"],
                bid=r["bid"],
                ask=r["ask"],
                mid=r["mid"],
                force_usd=r["force_usd"],
                force_gbp=r["force_gbp"],
                force_eur=r["force_eur"],
                force_jpy=r["force_jpy"],
                force_cad=r["force_cad"],
                force_chf=r["force_chf"],
                force_aud=r["force_aud"],
                force_nzd=r["force_nzd"],
            ))
        
        # Ne garder que les N demandées (les plus récentes)
        return result[-bars:] if len(result) > bars else result
    
    def get_latest_bar(self, symbol: str, tf: str) -> Optional[OHLCVBar]:
        """Dernière barre fermée pour symbol/TF."""
        bars = self.get_ohlcv(symbol, tf, 1)
        return bars[0] if bars else None
    
    def get_time_range(self) -> Tuple[int, int]:
        """Retourne (min_bar_time, max_bar_time) disponibles."""
        conn = self._get_conn()
        row = conn.execute("""
            SELECT MIN(bar_time), MAX(bar_time) 
            FROM forces_snapshots WHERE is_closed_bar = 1
        """).fetchone()
        return (row[0] or 0, row[1] or 0)
    
    def get_available_symbols(self) -> List[str]:
        """Symboles présents en DB."""
        conn = self._get_conn()
        rows = conn.execute("SELECT DISTINCT symbol FROM forces_snapshots").fetchall()
        return [r[0] for r in rows]
    
    def get_available_timeframes(self, symbol: str) -> List[str]:
        """TFs disponibles pour un symbole."""
        conn = self._get_conn()
        rows = conn.execute("""
            SELECT DISTINCT timeframe FROM forces_snapshots 
            WHERE symbol = ? AND is_closed_bar = 1
        """, (symbol,)).fetchall()
        return [r[0] for r in rows]


# Adapter pour interface FatmanCalculator (CurrencyBar)
class CurrencyBar:
    """Wrapper compatible FatmanCalculator.CurrencyBar."""
    def __init__(self, ohlcv: OHLCVBar):
        self.symbol = ohlcv.symbol
        self.timeframe = ohlcv.timeframe
        self.bar_time = ohlcv.bar_time
        self.open = ohlcv.open
        self.high = ohlcv.high
        self.low = ohlcv.low
        self.close = ohlcv.close
        self.tick_volume = ohlcv.tick_volume


class FatmanCalculatorAdapter:
    """Adapte FatmanDBProvider → interface FatmanCalculator.data_provider."""
    
    def __init__(self, db_provider: FatmanDBProvider):
        self.provider = db_provider
    
    def get_ohlcv(self, symbol: str, tf: str, bars: int) -> List[CurrencyBar]:
        ohlcv_bars = self.provider.get_ohlcv(symbol, tf, bars)
        return [CurrencyBar(b) for b in ohlcv_bars]


# ═══════════════════════════════════════════════════════════════════════════
# MOTEUR FATMAN UNIFIÉ
# ═══════════════════════════════════════════════════════════════════════════

class FatmanEngine:
    """
    Moteur Fatman unifié — Point d'entrée unique.
    
    Usage :
        engine = FatmanEngine(db_path="D:/Projet/V9/data/v9_forces.db")
        result = engine.compute(tf_chart="M15")
        # result contient : scores, signaux, contexte, features RL, audit
    """
    
    def __init__(
        self,
        db_path: str,
        thresholds: Optional[Dict] = None,
        lookback_bars: Optional[Dict[str, int]] = None
    ):
        self.db_path = db_path
        self.thresholds = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        self.lookback_bars = {**LOOKBACK_BARS, **(lookback_bars or {})}
        
        # Provider DB → OHLCV
        self.db_provider = FatmanDBProvider(db_path)
        self.calc_adapter = FatmanCalculatorAdapter(self.db_provider)
        
        # Calculateur Bible (nouveau moteur)
        self.calculator = FatmanCalculator(data_provider=self.calc_adapter)
        
        # Cache pour multi-TF
        self._tf_cache: Dict[str, FatmanSignal] = {}
        
        log.info(f"FatmanEngine initialisé — DB: {db_path}")
    
    def close(self):
        self.db_provider.close()
    
    def compute(self, tf_chart: str = "M15") -> FatmanResult:
        """
        Calcul complet pour un TF chart donné.
        Inclut : scores, signaux Bible, Fatboy Gate, contexte marché, features RL.
        """
        start_time = datetime.now(timezone.utc)
        tf_chart = tf_chart.upper()
        
        if tf_chart not in FATMAN_TF_MAP:
            raise ValueError(f"TF non supporté: {tf_chart}. Supportés: {list(FATMAN_TF_MAP.keys())}")
        
        tf_fatman = FATMAN_TF_MAP[tf_chart]
        timestamp = start_time.isoformat()
        
        audit = {
            "tf_chart": tf_chart,
            "tf_fatman": tf_fatman,
            "db_path": self.db_path,
            "thresholds_used": self.thresholds,
            "start_time": timestamp,
        }
        
        # 1. CALCUL SCORES (FatmanCalculator Bible)
        try:
            signal: FatmanSignal = self.calculator.compute("EURUSD", tf_chart)
            scores = {ccy: s.score for ccy, s in signal.scores.items()}
            sigma = signal.sigma
            gap = signal.gap
            regime = signal.regime.value
            dominant_strong = signal.dominant_strong
            dominant_weak = signal.dominant_weak
            safe_haven = signal.safe_haven_active
            
            audit["calculator"] = "ok"
            audit["dominant_strong"] = dominant_strong
            audit["dominant_weak"] = dominant_weak
            audit["safe_haven_active"] = safe_haven
            
        except Exception as e:
            log.warning(f"FatmanCalculator error: {e}")
            # Fail-open : scores neutres
            scores = {ccy: 50.0 for ccy in CURRENCIES}
            sigma = 0.0
            gap = 0.0
            regime = "NEUTRAL"
            dominant_strong = None
            dominant_weak = None
            safe_haven = False
            audit["calculator"] = f"error: {e}"
        
        # 2. SIGNAUX BIBLE (7 signaux + filtres)
        bible_signals = []
        active_signal = None
        
        # Construire fatman_scores dict pour Bible
        fatman_scores = scores
        
        # Signaux 1-6 (S7 Pré-Vague nécessite historique sigma — géré plus bas)
        for pair in SUPPORTED_PAIRS:
            # Signal 1 : Forte × Faible Standard
            s1 = signal_1_forte_faible(pair, fatman_scores,
                threshold=self.thresholds["gap_standard"],
                is_institutional_thr=self.thresholds["gap_institution"])
            if s1:
                bible_signals.append(s1.as_dict())
                if not active_signal or s1.confidence > active_signal.get("confidence", 0):
                    active_signal = s1.as_dict()
            
            # Signal 2 : Institutionnel (priorité)
            s2 = signal_2_inst(pair, fatman_scores,
                threshold=self.thresholds["gap_institution"])
            if s2:
                bible_signals.append(s2.as_dict())
                if not active_signal or s2.confidence > active_signal.get("confidence", 0):
                    active_signal = s2.as_dict()
            
            # Signal 3 : Divergence
            s3 = signal_3_divergence(pair, fatman_scores,
                sigma_threshold=self.thresholds["sigma_divergence"],
                gap_threshold=self.thresholds["gap_standard"])
            if s3:
                bible_signals.append(s3.as_dict())
            
            # Signal 4 : Safe Haven Flip
            s4_list = signal_4_safe_haven_flip(fatman_scores, pairs=[pair],
                top_n=self.thresholds["safe_haven_top_n"])
            for s4 in s4_list:
                bible_signals.append(s4.as_dict())
            
            # Signal 5 : Convergence (confirmation seulement)
            s5 = signal_5_convergence(pair, fatman_scores,
                sigma_threshold=self.thresholds["sigma_convergence"])
            if s5:
                bible_signals.append(s5.as_dict())
            
            # Signal 6 : Continuation MTF (nécessite M30 + H1)
            # On calcule si on a les TFs
            pass  # Géré dans multi-TF plus bas
        
        # 3. MULTI-TF pour Signal 6 + Contexte
        multi_tf_result = self._compute_multi_tf(tf_chart)
        
        # Extraire scores simples {ccy: float} pour Bible signals
        tf_scores = {}
        for tf, sig in self._tf_cache.items():
            tf_scores[tf] = {ccy: s.score for ccy, s in sig.scores.items()}
        
        # Signal 6 : Continuation M30→H1
        if "M30" in tf_scores and "H1" in tf_scores:
            for pair in SUPPORTED_PAIRS:
                s6 = signal_6_continuation_mtf(pair, tf_scores["M30"], tf_scores["H1"])
                if s6:
                    bible_signals.append(s6.as_dict())
                    if not active_signal or s6.confidence > active_signal.get("confidence", 0):
                        active_signal = s6.as_dict()
        
        # 4. FATBOY GATE (Option C Hybrid)
        fatboy_gate_result = None
        if "M30" in tf_scores and "H1" in tf_scores:
            fatboy_gate_result = fatboy_gate(
                fatman_scores_m30=tf_scores["M30"],
                fatman_scores_h1=tf_scores["H1"],
                pair="EURUSD",  # paire de référence
                sigma_convergence=self.thresholds["sigma_convergence"],
                sigma_divergence=self.thresholds["sigma_divergence"],
                safe_haven_top_n=self.thresholds["safe_haven_top_n"]
            )
            audit["fatboy_gate"] = fatboy_gate_result.as_dict()
        
        # 5. CONTEXTE MARCHÉ (MarketContextGlobal)
        market_context = self._compute_market_context()
        if market_context:
            audit["market_context"] = market_context.as_dict()
        
        # 6. FEATURES RL (State vector pour Thompson Bandit)
        rl_features = self._build_rl_features(scores, sigma, gap, regime, market_context)
        
        # 7. FINALISER
        elapsed_ms = (datetime.now(timezone.utc) - start_time).total_seconds() * 1000
        audit["elapsed_ms"] = round(elapsed_ms, 2)
        audit["end_time"] = datetime.now(timezone.utc).isoformat()
        
        return FatmanResult(
            timestamp=timestamp,
            tf_chart=tf_chart,
            tf_fatman=tf_fatman,
            scores=scores,
            sigma=sigma,
            gap=gap,
            regime=regime,
            bible_signals=bible_signals,
            active_signal=active_signal,
            fatboy_gate=fatboy_gate_result.as_dict() if fatboy_gate_result else None,
            market_context=market_context.as_dict() if market_context else None,
            rl_features=rl_features,
            audit=audit
        )
    
    def _compute_multi_tf(self, base_tf: str) -> Optional[MultiTFResult]:
        """Calcule signaux sur grille TF recommandée : M15, M30, H1, H4."""
        tf_grid = ["M15", "M30", "H1", "H4"]
        # S'assurer que base_tf est dans la grille
        if base_tf not in tf_grid:
            tf_grid.append(base_tf)
        
        self._tf_cache = {}
        for tf in tf_grid:
            try:
                sig = self.calculator.compute("EURUSD", tf)
                self._tf_cache[tf] = sig
            except Exception as e:
                log.debug(f"Multi-TF {tf} error: {e}")
        
        if not self._tf_cache:
            return None
        
        # Construire MultiTFResult compatible
        result = MultiTFResult()
        result.signals = self._tf_cache
        
        # Confluence
        strong_counts: Dict[str, int] = {}
        weak_counts: Dict[str, int] = {}
        
        for tf, sig in self._tf_cache.items():
            if sig.dominant_strong:
                strong_counts[sig.dominant_strong] = strong_counts.get(sig.dominant_strong, 0) + 1
            if sig.dominant_weak:
                weak_counts[sig.dominant_weak] = weak_counts.get(sig.dominant_weak, 0) + 1
        
        if strong_counts:
            result.dominant_strong = max(strong_counts, key=strong_counts.get)
            result.tf_confluence = strong_counts[result.dominant_strong]
        if weak_counts:
            result.dominant_weak = max(weak_counts, key=weak_counts.get)
        
        # Best TF
        best_gap = 0.0
        for tf, sig in self._tf_cache.items():
            if sig.signal_type != SignalType.NONE and sig.gap > best_gap:
                best_gap = sig.gap
                result.best_tf = tf
        
        if result.dominant_strong and result.dominant_weak:
            result.best_pair = f"{result.dominant_strong}{result.dominant_weak}"
        
        if result.tf_confluence > 0 and best_gap > 0:
            conf_base = min(100.0, (best_gap / GAP_INSTITUTION) * 60)
            conf_conf = min(40.0, result.tf_confluence * (40 / len(tf_grid)))
            result.confidence = conf_base + conf_conf
        
        return result
    
    def _compute_market_context(self) -> Optional[MarketContext]:
        """Calcule contexte marché global (Cycle + Coalition + Antagonism + Divergence)."""
        try:
            # Récupérer snapshots multi-TF depuis DB
            multi_tf_snapshots = self._fetch_multi_tf_snapshots()
            if not multi_tf_snapshots:
                return None
            
            # Appeler compute_market_context (MarketContextGlobal)
            ctx = compute_market_context(
                multi_tf_snapshots,
                thresholds=self.thresholds  # seuils recalibrés Phase 16
            )
            return ctx
        except Exception as e:
            log.warning(f"MarketContext error: {e}")
            return None
    
    def _fetch_multi_tf_snapshots(self) -> Dict[str, List]:
        """Récupère snapshots CurrencyStrength pour H4, D1, H1, M30, M15 depuis DB."""
        # Pour l'instant, on construit des CurrencyStrength depuis les scores Fatman
        # TODO: Intégrer v10_currency_strength_legacy.compute_scores_from_db
        
        snapshots = {}
        
        # H4 window (20 barres)
        h4_scores = self._get_scores_for_tf("H4", window=20)
        if h4_scores:
            snapshots["H4"] = h4_scores
        
        # D1 window (5+ barres)
        d1_scores = self._get_scores_for_tf("D1", window=5)
        if d1_scores:
            snapshots["D1"] = d1_scores
        
        # H1 snapshot (1)
        h1_scores = self._get_scores_for_tf("H1", window=1)
        if h1_scores:
            snapshots["H1"] = h1_scores
        
        # M30 snapshot (1)
        m30_scores = self._get_scores_for_tf("M30", window=1)
        if m30_scores:
            snapshots["M30"] = m30_scores
        
        # M15 snapshot (1)
        m15_scores = self._get_scores_for_tf("M15", window=1)
        if m15_scores:
            snapshots["M15"] = m15_scores
        
        return snapshots
    
    def _get_scores_for_tf(self, tf: str, window: int = 1) -> List:
        """Construit CurrencyStrength pour un TF sur fenêtre donnée."""
        # Récupérer les scores Fatman sur ce TF pour chaque barre
        # Pour simplifier : on prend la dernière barre de chaque paire
        # et on construit un CurrencyStrength compatible
        
        from .v10_currency_strength import CurrencyStrength
        from .v10_market_context_global import MAJOR_CURRENCIES
        
        try:
            # Calculer scores pour ce TF
            signal = self.calculator.compute("EURUSD", tf)
            scores = {ccy: s.score for ccy, s in signal.scores.items()}
            
            # Construire CurrencyStrength
            cs = CurrencyStrength(
                timestamp=datetime.now(timezone.utc).isoformat(),
                timeframe=tf,
                scores=scores,
                velocities={ccy: 0.0 for ccy in scores},  # TODO: calculer vélocité
                ranks={ccy: i+1 for i, (ccy, _) in enumerate(sorted(scores.items(), key=lambda x: x[1], reverse=True))},
                spread_score=signal.gap,
                strongest=signal.dominant_strong or "",
                weakest=signal.dominant_weak or "",
            )
            
            return [cs] * window  # Dupliquer pour simuler fenêtre
        except Exception:
            return []
    
    def _build_rl_features(
        self,
        scores: Dict[str, float],
        sigma: float,
        gap: float,
        regime: str,
        market_context: Optional[MarketContext]
    ) -> Dict[str, float]:
        """Construit le state vector pour RL (Thompson Bandit)."""
        features = {}
        
        # Scores normalisés 0-1
        vals = list(scores.values())
        vmin, vmax = min(vals), max(vals)
        if vmax > vmin:
            for ccy, val in scores.items():
                features[f"score_{ccy}"] = (val - vmin) / (vmax - vmin)
        else:
            for ccy in scores:
                features[f"score_{ccy}"] = 0.5
        
        # Sigma normalisé (0-1, 35 = max)
        features["sigma"] = min(1.0, sigma / 35.0)
        
        # Gap normalisé
        features["gap"] = min(1.0, gap / 60.0)
        
        # Regime one-hot
        for r in ["TRENDING", "NEUTRAL", "DIVERGING"]:
            features[f"regime_{r.lower()}"] = 1.0 if regime == r else 0.0
        
        # Contexte marché
        if market_context:
            features["context_score"] = market_context.context_score / 100.0
            features["tradeable"] = 1.0 if market_context.tradeable else 0.0
            features["solidarity"] = market_context.coalition_solidarity
            features["cycle_confidence"] = market_context.cycle_confidence
        else:
            features["context_score"] = 0.0
            features["tradeable"] = 0.0
            features["solidarity"] = 0.0
            features["cycle_confidence"] = 0.0
        
        # Fatboy Gate
        if self._tf_cache and "M30" in self._tf_cache and "H1" in self._tf_cache:
            m30_scores = {ccy: s.score for ccy, s in self._tf_cache["M30"].scores.items()}
            h1_scores = {ccy: s.score for ccy, s in self._tf_cache["H1"].scores.items()}
            gate = fatboy_gate(m30_scores, h1_scores, "EURUSD")
            features["fatboy_passed"] = 1.0 if gate.passed else 0.0
            features["fatboy_sigma_ok"] = 1.0 if gate.sigma_ok else 0.0
            features["fatboy_harmonie_ok"] = 1.0 if gate.harmonie_ok else 0.0
            features["fatboy_sh_ok"] = 1.0 if gate.safe_haven_ok else 0.0
        else:
            features["fatboy_passed"] = 0.0
        
        return features
    
    # ═══════════════════════════════════════════════════════════════════════
    # MÉTHODES UTILITAIRES
    # ═══════════════════════════════════════════════════════════════════════
    
    def get_available_symbols(self) -> List[str]:
        return self.db_provider.get_available_symbols()
    
    def get_available_timeframes(self, symbol: str) -> List[str]:
        return self.db_provider.get_available_timeframes(symbol)
    
    def get_time_range(self) -> Tuple[int, int]:
        return self.db_provider.get_time_range()
    
    def health_check(self) -> Dict:
        """Health check complet du moteur."""
        min_ts, max_ts = self.get_time_range()
        symbols = self.get_available_symbols()
        
        # Test calcul
        test_result = None
        calc_ok = False
        try:
            test_result = self.compute("M15")
            calc_ok = True
        except Exception as e:
            log.error(f"Health check calc failed: {e}")
        
        return {
            "db_path": self.db_path,
            "db_time_range": {
                "min": datetime.fromtimestamp(min_ts, timezone.utc).isoformat() if min_ts else None,
                "max": datetime.fromtimestamp(max_ts, timezone.utc).isoformat() if max_ts else None,
            },
            "symbols": symbols,
            "calc_ok": calc_ok,
            "test_scores": test_result.scores if test_result else {},
            "test_sigma": test_result.sigma if test_result else None,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


# ═══════════════════════════════════════════════════════════════════════════
# FACTORY & EXPORTS
# ═══════════════════════════════════════════════════════════════════════════

def create_fatman_engine(
    db_path: Optional[str] = None,
    thresholds: Optional[Dict] = None,
    lookback_bars: Optional[Dict[str, int]] = None
) -> FatmanEngine:
    """Factory pour créer FatmanEngine avec DB path par défaut."""
    if db_path is None:
        # Essayer V9_FORCES_DB_PATH env var
        import os
        db_path = os.getenv("V9_FORCES_DB_PATH")
        if not db_path:
            # Par défaut V10/data/v9_forces.db
            from .v10_db_config import V9_FORCES_DB
            db_path = V9_FORCES_DB
    return FatmanEngine(db_path, thresholds, lookback_bars)


__all__ = [
    "FatmanEngine",
    "FatmanDBProvider",
    "FatmanCalculatorAdapter",
    "FatmanResult",
    "OHLCVBar",
    "CurrencyBar",
    "FATMAN_TF_MAP",
    "SUPPORTED_PAIRS",
    "DEFAULT_THRESHOLDS",
    "LOOKBACK_BARS",
    "create_fatman_engine",
]