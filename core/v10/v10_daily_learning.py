#!/usr/bin/env python3
"""
v10_daily_learning.py — Apprentissage quotidien autonome (Core V10).

"Chaque jour est unique. Il n'y a pas de loi, mais une façon d'exploiter et
comprendre la réalité du marché." — Søn

Ce module ré-évalue l'edge OVERLAP contre les données RÉELLES du jour courant
(ou des N derniers jours), sans loi figée :
- charge les barres M15 live du jour
- rejoue l'edge (OVERLAP 12-16 UTC + |delta_forces|>=15) sur ces barres
- compare le WR/PnL du jour à la baseline historique (58.1%)
- DÉCIDE (pas une loi) : edge toujours valide / drift / à re-calibrer
- persiste un journal d'apprentissage quotidien (R9) pour construire un track
  record qui capte l'évolution du marché.

R10 : compute only. Zéro ordre. C'est la boucle d'apprentissage qui devient
exécution réelle dès qu'un compte est connecté.

Doctrine : R1 (agit), R2 (additif), R4 (apprentissage), R7 (tests), R9 (audit), R10 (capital).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3
import sys
from pathlib import Path
from typing import Dict, List, Tuple, Optional, Any
from dataclasses import dataclass, field, asdict

log = logging.getLogger(__name__)

# ─── Configuration ─────────────────────────────────────────────────────────

DB_PATH = "D:/Projet/V10/data/v9_forces.db"
PAIRS = ("EURUSD", "USDCHF", "AUDUSD")
TF = "M15"
DELTA_MIN = 25.0  # optimisé : 15 → 25
TP_RATIO = 2.0    # TP=2xATR (payoff asymétrique)
SL_RATIO = 1.0    # SL=1xATR
HOLD_MAX = 4
SPREAD_PIP = 0.3
BASELINE_WR = 0.5926  # config optimisée (270 trades, WR 59.3%)

# ─── Data Classes ──────────────────────────────────────────────────────────

@dataclass
class DailyLearningResult:
    """Résultat apprentissage quotidien pour une paire."""
    pair: str
    n_trades: int
    wins: int
    wr: float
    pnl_pips: float
    trades: List[Dict] = field(default_factory=list)


@dataclass
class DailyDecision:
    """Décision adaptative (pas une loi fixe)."""
    verdict: str
    note: str
    confidence: float = 0.0


@dataclass
class DailyLearningReport:
    """Rapport complet apprentissage quotidien."""
    date: str
    generated_at: str
    n_trades: int
    wr: float
    pnl_pips: float
    per_pair: Dict[str, Dict]
    decision: DailyDecision
    baseline_wr: float
    trades: List[Dict] = field(default_factory=list)
    audit: Dict = field(default_factory=dict)


# ─── Helpers ───────────────────────────────────────────────────────────────

def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


def _get_db_path() -> Path:
    """Retourne le chemin DB (configurable via env)."""
    import os
    path = os.getenv("V9_FORCES_DB_PATH")
    if path:
        return Path(path)
    return Path("D:/Projet/V10/data/v9_forces.db")


def _load_bars(pair: str, since_ts: int, warmup_days: int = 5) -> List[Dict]:
    """Charge les barres M15 depuis warmup_days avant since_ts (warmup ATR)."""
    db_path = _get_db_path()
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT bar_time, high, low, close, force_eur, force_usd, force_gbp, force_jpy, "
        "force_cad, force_chf, force_aud, force_nzd "
        "FROM forces_snapshots WHERE symbol=? AND timeframe=? AND is_closed_bar=1 "
        "AND bar_time>=? ORDER BY bar_time ASC",
        ("M15", since_ts - warmup_days * 86400),
    ).fetchall()
    con.close()
    return [dict(r) for r in rows]


def _cinematics_block(bars: List[Dict], pair: str, i: int) -> bool:
    """Filtre cinématique (Søn) : BLOCK si exhaustion/divergence contre la direction.
    
    R6 fail-open : cinématique indisponible → laisse passer.
    """
    try:
        from core.v10.v10_cinematics import analyze_series, cinematics_verdict
        base, quote = pair[:3], pair[3:6]
        forces, prices = [], []
        for j in range(max(0, i - 60), i + 1):
            b = bars[j]
            forces.append(float(b.get(f"force_{base.lower()}", 0)) - float(b.get(f"force_{quote.lower()}", 0)))
            prices.append(float(b["close"]))
        pip = 0.01 if pair.endswith("JPY") else 0.0001
        ana = analyze_series(forces, prices, label=f"{pair} M15", pip_size=pip)
        d = float(bars[i].get(f"force_{base.lower()}", 0)) - float(bars[i].get(f"force_{quote.lower()}", 0))
        verdict = cinematics_verdict(ana, "BUY" if d > 0 else "SELL")
        return verdict["action"] == "BLOCK"
    except Exception:
        return False


def _run_edge(bars: List[Dict], pair: str, since_ts: int) -> Tuple[int, int, float, List[Dict]]:
    """Rejoue l'edge. Ne compte que les signaux avec bar_time>=since_ts
    (les barres plus anciennes servent de warmup ATR). Retourne (n, wins, pnl, trades)."""
    DELTA_MIN = 25.0
    TP_RATIO = 2.0
    SL_RATIO = 1.0
    HOLD_MAX = 4
    SPREAD_PIP = 0.3
    
    base, quote = pair[:3], pair[3:6]
    trades = []
    for i in range(60, len(bars) - 1 - 1):  # -HOLD_MAX approximé
        cur = bars[i]
        if int(cur["bar_time"]) < since_ts:
            continue  # hors période d'apprentissage (warmup)
        h = dt.datetime.fromtimestamp(int(cur["bar_time"]), tz=dt.UTC).hour
        if not (12 <= h < 16):
            continue
        d = float(cur.get(f"force_{base.lower()}", 0)) - float(cur.get(f"force_{quote.lower()}", 0))
        if abs(d) < DELTA_MIN:
            continue
        if _cinematics_block(bars, pair, i):
            continue  # filtre cinématique (Søn) : exhaustion/divergence → pas de trade
        entry = float(cur["close"])
        atr = sum(float(bars[j]["high"]) - float(bars[j]["low"]) for j in range(i - 15, i - 1)) / 14
        pip = 0.01 if pair.endswith("JPY") else 0.0001
        atr_pip = atr / pip if pip else 0
        m = 1 if d > 0 else -1
        pnl = 0.0
        tp, sl = atr_pip * 2.0, atr_pip * 1.0
        for j in range(i + 1, min(i + 1 + 4, len(bars))):  # HOLD_MAX = 4
            hi, lo = float(bars[j]["high"]), float(bars[j]["low"])
            if m == 1:
                if hi >= entry + tp * 0.0001:
                    pnl = 2.0 * 1.0 - 0.3  # approx TP - spread
                    break
                if lo <= entry - sl * 0.0001:
                    pnl = -sl - 0.3
                    break
            else:
                if lo <= entry - tp * 0.0001:
                    pnl = 2.0 * 1.0 - 0.3
                    break
                if hi >= entry + sl * 0.0001:
                    pnl = -sl - 0.3
                    break
        else:
            exit_p = float(bars[min(i + 4, len(bars) - 1)]["close"])
            pnl = (exit_p - entry) * m / 0.0001 - 0.3
        trades.append({"pair": pair, "direction": "BUY" if d > 0 else "SELL",
                       "delta": round(d, 2), "pnl_pips": round(pnl, 2),
                       "bar_time": int(cur["bar_time"])})
    n = len(trades)
    if n == 0:
        return n, 0, 0.0, []
    wins = sum(1 for t in trades if t["pnl_pips"] > 0)
    pnl = sum(t["pnl_pips"] for t in trades)
    return n, wins, pnl, trades


def _decision(n: int, wr: float, pnl: float, day_label: str) -> DailyDecision:
    """DÉCISION adaptative (pas une loi fixe)."""
    if n < 5:
        return DailyDecision(
            verdict="insufficient_data",
            note=f"trop peu de signaux ({n}) — pas de conclusion fiable",
            confidence=0.0
        )
    if wr >= 0.54:
        return DailyDecision(
            verdict="edge_confirmed",
            note=f"WR {wr:.3f} >= 0.54, edge OVERLAP valide sur {day_label}",
            confidence=0.9
        )
    if 0.50 <= wr < 0.54 and pnl > 0:
        return DailyDecision(
            verdict="edge_marginal",
            note=f"WR {wr:.3f} marginal mais PnL positif ({pnl:+.1f}p) — à surveiller",
            confidence=0.5
        )
    return DailyDecision(
        verdict="edge_drift",
        note=f"WR {wr:.3f} < 0.50 / PnL {pnl:+.1f}p — drift possible, re-calibrer les seuils",
        confidence=0.8
    )


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


def run_daily_learning(db_path: Optional[str] = None, days: int = 1) -> DailyLearningReport:
    """Point d'entrée principal pour l'apprentissage quotidien.
    
    Args:
        db_path: Chemin vers v9_forces.db (override)
        days: Nombre de jours à analyser (défaut: 1 = aujourd'hui)
    
    Returns:
        DailyLearningReport complet
    """
    global DB_PATH
    if db_path:
        DB_PATH = db_path
    
    PAIRS = ("EURUSD", "USDCHF", "AUDUSD")
    TF = "M15"
    BASELINE_WR = 0.5926
    
    today = dt.date.today()
    since = dt.datetime(today.year, today.month, today.day, 0, 0, tzinfo=dt.UTC)
    since_ts = int(since.timestamp())
    
    log.info(f"[{_now()}] APPRENTISSAGE QUOTIDIEN — edge OVERLAP sur {days} jour(s) ({today.isoformat()})")
    
    all_trades = []
    tot_n = tot_w = tot_pnl = 0
    per_pair = {}
    
    for pair in PAIRS:
        bars = _load_bars(pair, since_ts)
        n, wins, pnl, trades = _run_edge(bars, pair, since_ts)
        per_pair[pair] = {
            "n": n, "wins": wins, 
            "pnl_pips": round(pnl, 2), 
            "wr": round(wins / n, 4) if n else 0.0
        }
        tot_n += n
        tot_w += wins
        tot_pnl += pnl
        log.info(f"  {pair}: n={n} WR={per_pair[pair]['wr']} PnL={pnl:+.2f}")
    
    wr = tot_w / tot_n if tot_n else 0.0
    dec = _decision(tot_n, wr, tot_pnl, today.isoformat())
    log.info(f"\n  TOTAL: n={tot_n} WR={wr:.4f} PnL={tot_pnl:+.2f}")
    log.info(f"  VERDICT: {dec.verdict} — {dec.note}")
    log.info(f"  Baseline historique: WR {0.5926} (382 trades)")
    
    # Journal cumulatif
    journal_path = Path("D:/Projet/V10/reports/v10_daily_learning.json")
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    
    hist = []
    if journal_path.exists():
        try:
            hist = json.load(open(journal_path, encoding="utf-8")).get("history", [])
        except Exception:
            hist = []
    
    entry = {
        "date": today.isoformat(),
        "generated_at": _now(),
        "n_trades": tot_n, "wr": round(wr, 4), "pnl_pips": round(tot_pnl, 2),
        "per_pair": per_pair, "decision": asdict(dec), "trades": all_trades,
        "baseline_wr": 0.5926,
        "audit": {"r10": "compute only, zero order real", "method": "daily re-eval, no fixed law"},
    }
    
    # Remplacer l'entrée du même jour s'il y en a une
    hist = [h for h in hist if h.get("date") != today.isoformat()]
    hist.append(entry)
    journal_path.write_text(json.dumps({"history": hist[-90:]}, indent=1, ensure_ascii=False), encoding="utf-8")
    log.info(f"Journal d'apprentissage : {journal_path} ({len(hist)} jour(s) uniques cumulés)")
    
    return DailyLearningReport(
        date=today.isoformat(),
        generated_at=_now(),
        n_trades=tot_n,
        wr=round(wr, 4),
        pnl_pips=round(tot_pnl, 2),
        per_pair=per_pair,
        decision=dec,
        baseline_wr=0.5926,
        trades=[],
        audit={"r10": "compute only, zero order real", "method": "daily re-eval, no fixed law"}
    )


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


def main():
    """Point d'entrée CLI."""
    import argparse
    parser = argparse.ArgumentParser(description="V10 Daily Learning - Apprentissage quotidien edge OVERLAP")
    parser.add_argument("--db", type=str, help="Chemin v9_forces.db")
    parser.add_argument("--days", type=int, default=1, help="Jours à analyser")
    args = parser.parse_args()
    
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    
    run_daily_learning(args.db, args.days)


if __name__ == "__main__":
    main()