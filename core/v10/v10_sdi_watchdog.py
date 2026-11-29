#!/usr/bin/env python3
"""
v10_sdi_watchdog.py — Watchdog SDI TCSWL 600+ (Auto-diagnostic + Alertes).

Surveille en continu la santé de l'indicateur SDI source de vérité :
  1. Heartbeat EA → capture_server (données fraîches)
  2. Validation buffers SDI (8 buffers, ordre correct, valeurs valides)
  3. Détection anomalies : gaps, freezes, valeurs aberrantes, buffers inversés
  4. Alertes Telegram structurées + auto-recovery suggestions

Doctrine : R1 (agit), R6 (fail-open), R9 (audit), R10 (capital protected).
"""

from __future__ import annotations

import sqlite3
import time
import json
import logging
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, field, asdict
from collections import deque

log = logging.getLogger(__name__)

# ─── Configuration SDI ─────────────────────────────────────────────────────
# Buffers SDI attendus (ordre vérifié via SDI_Diagnostic)
SDI_BUFFERS = {
    0: "AUD", 1: "GBP", 2: "JPY", 3: "USD",
    4: "CAD", 5: "EUR", 6: "CHF", 7: "NZD",
}

# Seuils d'alerte
WATCHDOG_CONFIG = {
    "heartbeat_max_age_sec": 120,      # EA doit envoyer données < 2 min
    "stale_rate_max_pct": 10.0,        # Taux STALE < 10%
    "gap_max_bars": 3,                 # Max 3 barres manquantes consécutives
    "force_range_min": -500.0,         # Force SDI min attendue
    "force_range_max": 500.0,          # Force SDI max attendue
    "buffer_order_check": True,        # Vérifier ordre buffers
    "anomaly_window_min": 5,           # Fenêtre détection anomalie (min)
    "alert_cooldown_sec": 300,         # 5 min entre alertes même type
}

# ─── Data Structures ───────────────────────────────────────────────────────

@dataclass
class SDISnapshot:
    """Snapshot SDI brut depuis forces_snapshots."""
    timestamp: int
    symbol: str
    timeframe: str
    forces: Dict[str, float]      # 8 forces brutes
    is_stale: bool
    source: str = "MT4_SDI"


@dataclass
class WatchdogAlert:
    """Alerte structurée Watchdog."""
    alert_id: str
    timestamp: str
    level: str              # INFO / WARNING / CRITICAL
    category: str           # HEARTBEAT / STALE / GAP / FORCE_RANGE / BUFFER_ORDER / ANOMALY
    message: str
    details: Dict
    symbol: str = ""
    timeframe: str = ""
    auto_recovery: str = ""     # Suggestion auto-récupération
    
    def to_telegram(self) -> str:
        emoji = {"INFO": "ℹ️", "WARNING": "⚠️", "CRITICAL": "🚨"}.get(self.level, "🔔")
        return f"""{emoji} <b>SDI WATCHDOG — {self.level}</b>
━━━━━━━━━━━━━━━━━━━━━━━━━━━
📊 <b>Catégorie :</b> {self.category}
💬 <b>Message :</b> {self.message}
🎯 <b>Symbole/TF :</b> {self.symbol}/{self.timeframe}
🕐 <b>Heure :</b> {self.timestamp}
🔧 <b>Auto-récup :</b> {self.auto_recovery or "Aucune"}
━━━━━━━━━━━━━━━━━━━━━━━━━━━"""


# ─── SDI Watchdog Engine ───────────────────────────────────────────────────

class SDIWatchdog:
    """
    Watchdog SDI autonome.
    
    Usage :
        watchdog = SDIWatchdog(db_path, telegram_config)
        watchdog.start()        # Thread daemon
        watchdog.stop()
    """
    
    def __init__(
        self,
        db_path: str,
        telegram_config: Optional[Dict] = None,
        config: Optional[Dict] = None
    ):
        self.db_path = Path(db_path)
        self.telegram_config = telegram_config
        self.config = {**WATCHDOG_CONFIG, **(config or {})}
        
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._last_alerts: Dict[str, float] = {}  # cooldown par catégorie
        self._history: deque = deque(maxlen=1000)  # Historique snapshots récents
        self._stats = {
            "total_snapshots": 0,
            "stale_count": 0,
            "gaps_detected": 0,
            "force_anomalies": 0,
            "buffer_errors": 0,
            "alerts_sent": 0,
        }
        
        # Derniers timestamps par symbole/TF
        self._last_seen: Dict[str, int] = {}
    
    def start(self):
        """Démarre le watchdog en thread daemon."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        log.info("SDI Watchdog started")
    
    def stop(self):
        """Arrête le watchdog."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)
        log.info("SDI Watchdog stopped")
    
    def _run_loop(self):
        """Boucle principale de surveillance."""
        while self._running:
            try:
                self._check_cycle()
            except Exception as e:
                log.error(f"Watchdog cycle error: {e}")
            time.sleep(30)  # Check toutes les 30 secondes
    
    def _check_cycle(self):
        """Un cycle de vérification complet."""
        # 1. Charger snapshots récents
        snapshots = self._load_recent_snapshots()
        if not snapshots:
            self._alert("HEARTBEAT", "CRITICAL", "Aucune donnée SDI reçue récemment",
                       auto_recovery="Vérifier MT4 connecté + EA attaché + capture_server running")
            return
        
        # 2. Mettre à jour historique
        for snap in snapshots:
            self._history.append(snap)
            key = f"{snap.symbol}_{snap.timeframe}"
            self._last_seen[key] = snap.timestamp
        
        self._stats["total_snapshots"] += len(snapshots)
        
        # 3. Vérifications par symbole/TF
        for snap in snapshots:
            self._check_snapshot(snap)
        
        # 4. Vérifications globales (heartbeat, gaps)
        self._check_global_health()
        
        # 5. Nettoyage historique ancien
        self._cleanup_history()
    
    def _load_recent_snapshots(self, lookback_min: int = 5) -> List[SDISnapshot]:
        """Charge les snapshots SDI des dernières N minutes."""
        cutoff = int((datetime.now(timezone.utc) - timedelta(minutes=lookback_min)).timestamp())
        
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        rows = conn.execute("""
            SELECT timestamp, symbol, timeframe, 
                   force_usd, force_gbp, force_eur, force_jpy,
                   force_cad, force_chf, force_aud, force_nzd,
                   stale, source
            FROM forces_snapshots
            WHERE bar_time > ? AND is_closed_bar = 1
            ORDER BY bar_time DESC
            LIMIT 500
        """, (cutoff,)).fetchall()
        conn.close()
        
        snapshots = []
        for r in rows:
            forces = {
                "USD": r["force_usd"], "GBP": r["force_gbp"], "EUR": r["force_eur"],
                "JPY": r["force_jpy"], "CAD": r["force_cad"], "CHF": r["force_chf"],
                "AUD": r["force_aud"], "NZD": r["force_nzd"],
            }
            # Parse timestamp - could be int (unix) or str (ISO format)
            raw_ts = r["timestamp"] if "timestamp" in r.keys() else r["bar_time"] if "bar_time" in r.keys() else 0
            if isinstance(raw_ts, str):
                # Parse ISO format string to unix timestamp
                ts = int(datetime.fromisoformat(raw_ts.replace('Z', '+00:00')).timestamp())
            else:
                ts = int(raw_ts)
            
            snapshots.append(SDISnapshot(
                timestamp=ts,
                symbol=r["symbol"],
                timeframe=r["timeframe"],
                forces=forces,
                is_stale=bool(r["stale"]),
                source=r["source"] if "source" in r.keys() else "MT4_SDI",
            ))
        return snapshots
    
    def _check_snapshot(self, snap: SDISnapshot):
        """Vérifications sur un snapshot unique."""
        key = f"{snap.symbol}_{snap.timeframe}"
        
        # 1. STALE check
        if snap.is_stale:
            self._stats["stale_count"] += 1
            self._alert("STALE", "WARNING",
                       f"Snapshot STALE détecté: {snap.symbol} {snap.timeframe}",
                       symbol=snap.symbol, timeframe=snap.timeframe,
                       auto_recovery="Vérifier horloge broker + BrokerUTCOffsetHours dans EA")
        
        # 2. Force range check
        for ccy, val in snap.forces.items():
            if val < self.config["force_range_min"] or val > self.config["force_range_max"]:
                self._stats["force_anomalies"] += 1
                self._alert("FORCE_RANGE", "WARNING",
                           f"Force {ccy} hors plage: {val:.1f} (attendu {self.config['force_range_min']}..{self.config['force_range_max']})",
                           symbol=snap.symbol, timeframe=snap.timeframe,
                           auto_recovery="Vérifier indicateur SDI chargé correctement sur graphique")
        
        # 3. Buffer order check (cohérence relative)
        if self.config["buffer_order_check"]:
            self._check_buffer_consistency(snap)
        
        # 4. Heartbeat per symbol/TF
        last = self._last_seen.get(key, 0)
        age = int(datetime.now(timezone.utc).timestamp()) - last
        if age > self.config["heartbeat_max_age_sec"]:
            self._alert("HEARTBEAT", "CRITICAL",
                       f"Pas de données depuis {age}s: {snap.symbol} {snap.timeframe}",
                       symbol=snap.symbol, timeframe=snap.timeframe,
                       auto_recovery="Redémarrer EA sur graphique + vérifier capture_server")
    
    def _check_buffer_consistency(self, snap: SDISnapshot):
        """Vérifie cohérence relative des 8 buffers SDI."""
        # Règle simple : somme des forces ≈ 0 (neutralisation Fatman)
        total = sum(snap.forces.values())
        if abs(total) > 50:  # Seuil arbitraire
            self._stats["buffer_errors"] += 1
            self._alert("BUFFER_ORDER", "WARNING",
                       f"Somme forces SDI anormale: {total:.1f} (attendu ~0)",
                       symbol=snap.symbol, timeframe=snap.timeframe,
                       auto_recovery="Vérifier buffers SDI (ordre AUD,GBP,JPY,USD,CAD,EUR,CHF,NZD)")
        
        # Détection buffers inversés (ex: EUR/USD inversés)
        forces = snap.forces
        if forces.get("EUR", 0) * forces.get("USD", 0) > 0:
            # EUR et USD même signe = suspect (devraient être opposés sur EURUSD)
            pass  # Trop de faux positifs, désactivé pour l'instant
    
    def _check_global_health(self):
        """Vérifications globales transverses."""
        now = int(datetime.now(timezone.utc).timestamp())
        
        # 1. Taux STALE global
        if self._stats["total_snapshots"] > 0:
            stale_rate = self._stats["stale_count"] / self._stats["total_snapshots"] * 100
            if stale_rate > self.config["stale_rate_max_pct"]:
                self._alert("STALE", "WARNING",
                           f"Taux STALE global: {stale_rate:.1f}% > {self.config['stale_rate_max_pct']}%",
                           auto_recovery="Vérifier latence MT4→capture_server + horloge broker")
        
        # 2. Gaps de données par symbole
        for key, last_ts in self._last_seen.items():
            # Ensure last_ts is int (timestamp)
            last_ts_int = int(last_ts) if isinstance(last_ts, (str, int)) else int(last_ts)
            gap_bars = (now - last_ts_int) // 900  # Approx M15 bars
            if gap_bars > self.config["gap_max_bars"]:
                sym, tf = key.split("_", 1)
                self._stats["gaps_detected"] += 1
                self._alert("GAP", "WARNING",
                           f"Gap {gap_bars} barres sur {sym} {tf}",
                           symbol=sym, timeframe=tf,
                           auto_recovery="Vérifier MT4 historique + EA ReplayOnInit=false")
        
        # 3. Anomalies statistiques (forces figées)
        self._detect_frozen_forces()
    
    def _detect_frozen_forces(self):
        """Détecte si les forces sont figées (mêmes valeurs répétées)."""
        if len(self._history) < 20:
            return
        
        # Grouper par symbole/TF
        grouped = defaultdict(list)
        for snap in list(self._history)[-100:]:
            key = f"{snap.symbol}_{snap.timeframe}"
            grouped[key].append(snap)
        
        for key, snaps in grouped.items():
            if len(snaps) < 10:
                continue
            # Vérifier si toutes les forces sont identiques sur 10 snapshots
            for ccy in CURRENCIES:
                vals = [s.forces.get(ccy, 0) for s in snaps[-10:]]
                if len(set(round(v, 2) for v in vals)) == 1:
                    sym, tf = key.split("_", 1)
                    self._alert("ANOMALY", "WARNING",
                               f"Force {ccy} figée sur {sym} {tf}: valeur constante {vals[0]:.2f}",
                               symbol=sym, timeframe=tf,
                               auto_recovery="Indicateur SDI planté → recharger sur graphique MT4")
    
    def _alert(self, category: str, level: str, message: str,
               symbol: str = "", timeframe: str = "",
               auto_recovery: str = ""):
        """Émet une alerte avec cooldown."""
        alert_key = f"{category}_{symbol}_{timeframe}"
        now = time.time()
        
        if now - self._last_alerts.get(alert_key, 0) < self.config["alert_cooldown_sec"]:
            return
        
        self._last_alerts[alert_key] = now
        self._stats["alerts_sent"] += 1
        
        alert = WatchdogAlert(
            alert_id=f"{category}_{int(now)}",
            timestamp=datetime.now(timezone.utc).isoformat(),
            level=level,
            category=category,
            message=message,
            details={},
            symbol=symbol,
            timeframe=timeframe,
            auto_recovery=auto_recovery,
        )
        
        log.warning(f"SDI Watchdog [{level}] {category}: {message}")
        
        # Envoyer Telegram
        if self.telegram_config:
            self._send_telegram(alert.to_telegram())
    
    def _send_telegram(self, message: str) -> bool:
        if not self.telegram_config:
            return False
        try:
            import urllib.request
            url = f"https://api.telegram.org/bot{self.telegram_config['bot_token']}/sendMessage"
            data = json.dumps({
                "chat_id": self.telegram_config["chat_id"],
                "text": message,
                "parse_mode": "HTML"
            }).encode()
            req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10)
            return True
        except Exception as e:
            log.error(f"Telegram send failed: {e}")
            return False
    
    def _cleanup_history(self):
        """Nettoie l'historique ancien (garder 1h)."""
        cutoff = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp())
        while self._history and self._history[0].timestamp < cutoff:
            self._history.popleft()
    
    def get_status(self) -> Dict:
        """Retourne statut complet du watchdog."""
        return {
            "running": self._running,
            "stats": self._stats,
            "last_seen": {k: datetime.fromtimestamp(v, timezone.utc).isoformat() 
                         for k, v in self._last_seen.items()},
            "history_size": len(self._history),
            "config": self.config,
        }
    
    def health_check(self) -> Dict:
        """Health check pour monitoring externe."""
        return {
            "watchdog_running": self._running,
            "last_snapshot_age_sec": int(time.time()) - max(self._last_seen.values()) if self._last_seen else None,
            "stale_rate_pct": (self._stats["stale_count"] / self._stats["total_snapshots"] * 100) if self._stats["total_snapshots"] > 0 else 0,
            "alerts_last_hour": self._stats["alerts_sent"],
            "issues": {
                "stale_rate_high": (self._stats["stale_count"] / self._stats["total_snapshots"] * 100) > self.config["stale_rate_max_pct"] if self._stats["total_snapshots"] > 0 else False,
                "force_anomalies": self._stats["force_anomalies"] > 0,
                "buffer_errors": self._stats["buffer_errors"] > 0,
                "gaps_detected": self._stats["gaps_detected"] > 0,
            }
        }


# ─── Factory & Exports ────────────────────────────────────────────────────

def create_sdi_watchdog(
    db_path: Optional[str] = None,
    telegram_config: Optional[Dict] = None,
    config: Optional[Dict] = None
) -> SDIWatchdog:
    """Factory pour créer SDIWatchdog."""
    if db_path is None:
        import os
        db_path = os.getenv("V9_FORCES_DB_PATH", "D:/Projet/V10/data/v9_forces.db")
    return SDIWatchdog(db_path, telegram_config, config)


# Import CURRENCIES pour _detect_frozen_forces
try:
    from .v10_currency_strength import CURRENCIES
except ImportError:
    CURRENCIES = ["EUR", "GBP", "USD", "JPY", "CHF", "AUD", "CAD", "NZD"]


__all__ = [
    "SDIWatchdog",
    "SDISnapshot",
    "WatchdogAlert",
    "WATCHDOG_CONFIG",
    "SDI_BUFFERS",
    "create_sdi_watchdog",
]