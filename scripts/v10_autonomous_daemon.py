#!/usr/bin/env python3
"""
v10_autonomous_daemon.py — CŒUR DU RÉACTEUR H24 — Agent Autonome V10.

Architecture unifiée :
  1. FatmanEngine — Forces devises + Signaux Bible + Contexte marché
  2. SDIWatchdog — Surveillance source de vérité (EA MT4 → capture_server)
  3. V10Memory — Mémoire permanente (Episodic + Semantic + Procedural)
  4. RiskShield — R10 Kill Switch (DD 10%, Pos 2%, Lev 5x)
  5. TelegramInterface — Seule UI (commandes typées + alertes)
  6. IBKRBridge — Exécution micro-lot live (Phase 184+)

Boucle principale (toutes les 60s par défaut) :
  1. Health check global (Watchdog + Engine + Memory + Risk)
  2. FatmanEngine.compute("M15") → scores, signaux, contexte, features RL
  3. Filtrage alertes → Envoi Telegram si actionnable
  4. Mise à jour mémoire (episodic: signaux/trades, semantic: patterns, procedural: skills)
  5. Risk Shield check (R10) → Kill switch si dépassement
  6. Daily tasks (23h) : Calibration Bayésienne + Daily Learning + Cleanup mémoire
  7. RL Update (chaque trade clos) → Thompson Bandit + ADWIN drift
  8. Persistance état + Audit trail (R9)

Doctrine : R1-R10 — Autonomie totale, 0 permission CEO pour micro-décisions.
CEO seulement : Capital scaling, Kill switch manuel, Bilan mensuel.
"""

from __future__ import annotations

import sys
import os
import json
import time
import signal
import threading
import logging
import argparse
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Any, Callable
from dataclasses import dataclass, field, asdict
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Imports core V10
try:
    from core.v10.v10_fatman_engine import create_fatman_engine, FatmanResult
    from core.v10.v10_sdi_watchdog import create_sdi_watchdog, SDIWatchdog
    from core.v10.v10_memory_schema import create_memory, V10Memory
    from core.v10.v10_risk_shield import RiskShield, create_risk_shield
    from core.v10.v10_telegram_interface import TelegramInterface, create_telegram_interface
    from core.v10.v10_rl_adapter import RLAdapter, create_rl_adapter
    from core.v10.v10_daily_learning import run_daily_learning
except ImportError as e:
    print(f"⚠️ Import partiel: {e}")
    # Fallbacks pour modules pas encore créés
    create_fatman_engine = None
    create_sdi_watchdog = None
    create_memory = None
    create_risk_shield = None
    create_telegram_interface = None
    create_rl_adapter = None
    run_daily_learning = None

log = logging.getLogger(__name__)

# ─── Configuration Daemon ──────────────────────────────────────────────────

DAEMON_CONFIG = {
    "cycle_interval_sec": 60,           # Boucle principale toutes les 60s
    "health_check_interval_sec": 300,   # Health check complet toutes les 5 min
    "daily_learning_hour": 23,          # Daily learning à 23h UTC
    "memory_cleanup_hour": 3,           # Nettoyage mémoire 3h UTC
    "audit_export_hour": 4,             # Export audit 4h UTC
    "rl_update_on_trade": True,         # RL update à chaque trade clos
    "persistence_interval_sec": 600,    # Sauvegarde état toutes les 10 min
    "max_consecutive_errors": 5,        # Max erreurs consécutives avant restart
    "startup_grace_sec": 30,            # Grâce démarrage (pas d'alertes)
    "require_fatboy_gate": False,       # Exiger Fatboy Gate pour alerter
    "require_context_tradeable": True,  # Exiger market context tradeable
}

# ─── State Management ──────────────────────────────────────────────────────

@dataclass
class DaemonState:
    """État persistant du daemon (sauvé/restauré)."""
    version: str = "1.0"
    started_at: str = ""
    last_cycle: str = ""
    last_health_check: str = ""
    last_daily_learning: str = ""
    last_memory_cleanup: str = ""
    last_audit_export: str = ""
    total_cycles: int = 0
    total_signals: int = 0
    total_alerts_sent: int = 0
    total_errors: int = 0
    consecutive_errors: int = 0
    last_fatman_result: Optional[Dict] = None
    active_positions: Dict = field(default_factory=dict)
    risk_metrics: Dict = field(default_factory=dict)
    rl_state: Dict = field(default_factory=dict)
    
    def to_dict(self) -> Dict:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict) -> "DaemonState":
        return cls(**data)


class StatePersistence:
    """Persistance état daemon (JSON file)."""
    
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
    
    def save(self, state: DaemonState):
        with open(self.path, "w") as f:
            json.dump(state.to_dict(), f, indent=2)
    
    def load(self) -> Optional[DaemonState]:
        if not self.path.exists():
            return None
        try:
            with open(self.path) as f:
                data = json.load(f)
            return DaemonState.from_dict(data)
        except Exception as e:
            log.error(f"Failed to load state: {e}")
            return None


# ─── Autonomous Daemon ─────────────────────────────────────────────────────

class V10AutonomousDaemon:
    """
    Agent autonome V10 — Cœur du réacteur H24.
    
    Usage :
        daemon = V10AutonomousDaemon(config)
        daemon.start()        # Bloquant (Ctrl+C pour arrêter)
        daemon.stop()         # Arrêt propre
    """
    
    def __init__(self, config: Optional[Dict] = None):
        self.config = {**DAEMON_CONFIG, **(config or {})}
        self.running = False
        self._shutdown_event = threading.Event()
        
        # Paths
        self.data_dir = ROOT / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.data_dir / "v10_daemon_state.json"
        self.log_dir = ROOT / "logs"
        self.log_dir.mkdir(parents=True, exist_ok=True)
        
        # Components (lazy init)
        self.fatman_engine = None
        self.sdi_watchdog = None
        self.memory = None
        self.risk_shield = None
        self.telegram = None
        self.rl_adapter = None
        
        # State
        self.state = DaemonState()
        self.persistence = StatePersistence(self.state_path)
        
        # DB Path
        self.db_path = os.getenv("V9_FORCES_DB_PATH", str(self.data_dir / "v9_forces.db"))
        
        # Callbacks pour signaux système
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
        
        log.info("V10AutonomousDaemon initialized")
    
    def _signal_handler(self, signum, frame):
        log.info(f"Signal {signum} received — initiating graceful shutdown")
        self.stop()
    
    # ══════════════════════════════════════════════════════════════════════
    # INITIALIZATION
    # ═══════════════════════════════════════════════════════════════════════
    
    def initialize(self) -> bool:
        """Initialise tous les composants."""
        log.info("🔧 Initializing V10 Autonomous Daemon...")
        
        # 1. Load persisted state
        loaded_state = self.persistence.load()
        if loaded_state:
            self.state = loaded_state
            log.info(f"📂 State restored: {self.state.total_cycles} cycles, started {self.state.started_at}")
        else:
            self.state.started_at = datetime.now(timezone.utc).isoformat()
            log.info("🆕 Fresh start")
        
        # 2. Initialize FatmanEngine
        if create_fatman_engine:
            try:
                self.fatman_engine = create_fatman_engine(self.db_path)
                health = self.fatman_engine.health_check()
                if not health.get("calc_ok"):
                    log.error("❌ FatmanEngine health check failed")
                    return False
                log.info(f"✅ FatmanEngine ready: {health.get('symbols')}")
            except Exception as e:
                log.error(f"❌ FatmanEngine init failed: {e}")
                return False
        else:
            log.warning("⚠️ FatmanEngine not available (import failed)")
        
        # 3. Initialize SDI Watchdog
        if create_sdi_watchdog:
            try:
                self.sdi_watchdog = create_sdi_watchdog(self.db_path)
                self.sdi_watchdog.start()
                log.info("✅ SDI Watchdog started")
            except Exception as e:
                log.error(f"❌ SDI Watchdog init failed: {e}")
        else:
            log.warning("⚠️ SDI Watchdog not available")
        
        # 4. Initialize Memory
        if create_memory:
            try:
                self.memory = create_memory()
                stats = self.memory.stats()
                log.info(f"✅ Memory ready: {stats}")
            except Exception as e:
                log.error(f"❌ Memory init failed: {e}")
        else:
            log.warning("⚠️ Memory not available")
        
        # 5. Initialize Risk Shield (R10)
        if create_risk_shield:
            try:
                self.risk_shield = create_risk_shield()
                log.info("✅ Risk Shield (R10) active")
            except Exception as e:
                log.error(f"❌ Risk Shield init failed: {e}")
        else:
            log.warning("⚠️ Risk Shield not available")
        
        # 6. Initialize Telegram Interface
        if create_telegram_interface:
            try:
                telegram_cfg = self._load_telegram_config()
                if telegram_cfg:
                    self.telegram = create_telegram_interface(
                        bot_token=telegram_cfg["bot_token"],
                        chat_id=telegram_cfg["chat_id"],
                        daemon_ref=self
                    )
                    self.telegram.start()
                    log.info("✅ Telegram Interface started")
                else:
                    log.warning("⚠️ Telegram config not found")
            except Exception as e:
                log.error(f"❌ Telegram Interface init failed: {e}")
        else:
            log.warning("⚠️ Telegram Interface not available")
        
        # 7. Initialize RL Adapter
        if create_rl_adapter:
            try:
                self.rl_adapter = create_rl_adapter(config={})
                log.info("✅ RL Adapter ready")
            except Exception as e:
                log.error(f"❌ RL Adapter init failed: {e}")
        else:
            log.warning("⚠️ RL Adapter not available")
        
        log.info("🚀 V10 Autonomous Daemon READY")
        return True
    
    def _load_telegram_config(self) -> Optional[Dict]:
        cfg_path = ROOT / "config" / "telegram.json"
        if not cfg_path.exists():
            return None
        try:
            with open(cfg_path) as f:
                cfg = json.load(f)
            return {
                "bot_token": str(cfg.get("bot_token") or cfg.get("BOT_TOKEN", "")),
                "chat_id": str(cfg.get("chat_id") or cfg.get("CHAT_ID", "")),
            }
        except Exception:
            return None
    
    # ═══════════════════════════════════════════════════════════════════════
    # MAIN LOOP
    # ═══════════════════════════════════════════════════════════════════════
    
    def start(self):
        """Démarre la boucle principale (bloquant)."""
        if not self.initialize():
            log.error("❌ Initialization failed — aborting")
            return
        
        self.running = True
        self._shutdown_event.clear()
        log.info("▶️  Starting main loop...")
        
        # Grace period
        startup_end = time.time() + self.config["startup_grace_sec"]
        
        while self.running and not self._shutdown_event.is_set():
            cycle_start = time.time()
            
            try:
                self._main_cycle(startup_grace=(time.time() < startup_end))
                self.state.consecutive_errors = 0
            except Exception as e:
                self.state.consecutive_errors += 1
                self.state.total_errors += 1
                log.error(f"Cycle error ({self.state.consecutive_errors}/{self.config['max_consecutive_errors']}): {e}")
                
                if self.state.consecutive_errors >= self.config["max_consecutive_errors"]:
                    log.critical("❌ Max consecutive errors reached — emergency stop")
                    self._emergency_stop()
                    break
            
            # Persist state periodically
            if self.state.total_cycles % 10 == 0:
                self._persist_state()
            
            # Sleep until next cycle
            elapsed = time.time() - cycle_start
            sleep_time = max(0, self.config["cycle_interval_sec"] - elapsed)
            if sleep_time > 0:
                self._shutdown_event.wait(sleep_time)
        
        log.info("🛑 Daemon stopped")
    
    def _main_cycle(self, startup_grace: bool = False):
        """Un cycle complet de la boucle principale."""
        cycle_start = time.time()
        now = datetime.now(timezone.utc)
        self.state.last_cycle = now.isoformat()
        self.state.total_cycles += 1
        
        log.debug(f"🔄 Cycle #{self.state.total_cycles} started")
        
        # 1. HEALTH CHECK (toutes les 5 min)
        if (not hasattr(self, '_last_health_check') or 
            (now - (self._last_health_check if isinstance(self._last_health_check, datetime) else datetime.fromisoformat(self._last_health_check))).total_seconds() >= self.config["health_check_interval_sec"]):
            self._health_check()
            self._last_health_check = now
        
        # 2. DAILY LEARNING (23h UTC)
        if self._should_run_daily(now):
            self._run_daily_tasks(now)
        
        # 3. FATMAN ENGINE COMPUTE
        if self.fatman_engine:
            result = self.fatman_engine.compute("M15")
            self.state.last_fatman_result = result.to_dict()
            self._process_fatman_result(result, startup_grace)
        
        # 4. RISK SHIELD CHECK (R10) — TOUS LES CYCLES
        if self.risk_shield:
            self._risk_check()
        
        # 5. RL UPDATE (si trades clos)
        if self.rl_adapter and self.config["rl_update_on_trade"]:
            self._update_rl()
        
        # 6. MEMORY PERSISTENCE (toutes les 10 min)
        if self.state.total_cycles % (self.config["persistence_interval_sec"] // self.config["cycle_interval_sec"]) == 0:
            self._persist_state()
        
        cycle_time = time.time() - cycle_start
        log.debug(f"Cycle #{self.state.total_cycles} completed in {cycle_time:.2f}s")
    
    def _process_fatman_result(self, result: FatmanResult, startup_grace: bool):
        """Traite le résultat FatmanEngine : alertes, mémoire, trades."""
        
        # Log résumé
        log.info(f"📊 Fatman: σ={result.sigma:.1f} gap={result.gap:.1f} regime={result.regime} | "
                 f"Signals: {len(result.bible_signals)} | Active: {result.active_signal['pair'] if result.active_signal else 'None'}")
        
        # Mémoire : signal généré
        if self.memory and result.active_signal:
            self.memory.remember_signal({
                "pair": result.active_signal.get("pair"),
                "direction": result.active_signal.get("direction"),
                "confidence": result.active_signal.get("confidence"),
                "gap": result.gap,
                "sigma": result.sigma,
                "regime": result.regime,
                "tf_chart": result.tf_chart,
                "tf_fatman": result.tf_fatman,
                "fatboy_gate": result.fatboy_gate,
                "market_context": result.market_context,
            })
        
        # Alerte Telegram (si pas startup grace)
        if not startup_grace and self.telegram and result.active_signal:
            self._check_and_send_alert(result)
        
        # Mémoire : contexte marché
        if self.memory and result.market_context and result.market_context.get("tradeable"):
            self.memory.learn_pattern(
                pattern_key=f"context_{result.regime}_{result.tf_chart}",
                pattern_data=result.market_context,
                confidence=result.market_context.get("context_score", 0) / 100,
                source_episodes=[]
            )
    
    def _check_and_send_alert(self, result: FatmanResult):
        """Vérifie filtres et envoie alerte Telegram."""
        active = result.active_signal
        if not active:
            return
        
        confidence = active.get("confidence", 0)
        gap = active.get("gap", 0)
        sigma = result.sigma
        
        # Filtres configurables
        if confidence < 50:  # TODO: rendre configurable
            return
        if gap < 25:
            return
        if sigma < 12 and sigma > 0:
            return
        if sigma > 35 and sigma > 0:
            return
        
        # Fatboy Gate
        if self.config["require_fatboy_gate"] and result.fatboy_gate:
            if not result.fatboy_gate.get("passed", False):
                return
        
        # Context tradeable
        if self.config["require_context_tradeable"] and result.market_context:
            if not result.market_context.get("tradeable", False):
                return
        
        # Cooldown (5 min par paire/direction)
        key = f"{active['pair']}_{active['direction']}"
        now = time.time()
        last_alert = getattr(self, '_last_alerts', {}).get(key, 0)
        if now - last_alert < 300:
            return
        
        # Envoyer
        if not hasattr(self, '_last_alerts'):
            self._last_alerts = {}
        self._last_alerts[key] = now
        
        # Construire message via TelegramInterface
        if self.telegram:
            self.telegram.send_fatman_alert(result)
            self.state.total_alerts_sent += 1
    
    def _health_check(self):
        """Health check complet tous les 5 min."""
        log.info("🏥 Health check...")
        
        health = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "daemon": {"running": self.running, "cycles": self.state.total_cycles},
            "fatman": {},
            "sdi_watchdog": {},
            "memory": {},
            "risk": {},
            "telegram": {},
        }
        
        # Fatman
        if self.fatman_engine:
            health["fatman"] = self.fatman_engine.health_check()
        
        # SDI Watchdog
        if self.sdi_watchdog:
            health["sdi_watchdog"] = self.sdi_watchdog.health_check()
        
        # Memory
        if self.memory:
            health["memory"] = self.memory.stats()
        
        # Risk Shield
        if self.risk_shield:
            risk_status = self.risk_shield.get_status()
            health["risk"] = risk_status
        
        # Telegram
        if self.telegram:
            health["telegram"] = {"connected": True}
        
        # Log résumé
        issues = []
        if health["fatman"].get("calc_ok") is False:
            issues.append("FatmanEngine calc failed")
        if health["sdi_watchdog"].get("issues", {}).get("stale_rate_high"):
            issues.append("SDI stale rate high")
        # Risk is a RiskMetrics object, access attributes directly
        if hasattr(health.get("risk", None), "kill_switch_triggered") and health["risk"].kill_switch_triggered:
            issues.append("R10 Kill Switch ACTIVE")
        
        if issues:
            log.warning(f"⚠️ Health issues: {', '.join(issues)}")
        else:
            log.info("✅ All systems nominal")
        
        # Alerte si critique
        if issues and self.telegram:
            self.telegram.send_health_alert(health, issues)
    
    def _should_run_daily(self, now: datetime) -> bool:
        """Vérifie si daily learning doit tourner."""
        if not hasattr(self, '_last_daily_check'):
            self._last_daily_check = now.replace(hour=0, minute=0, second=0, microsecond=0)
        
        target = now.replace(hour=self.config["daily_learning_hour"], minute=0, second=0, microsecond=0)
        if now >= target and self._last_daily_check < target:
            self._last_daily_check = target
            return True
        return False
    
    def _run_daily_tasks(self, now: datetime):
        """Tâches quotidiennes (23h UTC)."""
        log.info("🌙 Running daily tasks...")
        
        # 1. Daily Learning (RL + Bayesian recalibration)
        if run_daily_learning:
            try:
                run_daily_learning(self.db_path)
                log.info("✅ Daily learning completed")
            except Exception as e:
                log.error(f"Daily learning failed: {e}")
        
        # 2. Bayesian Recalibration (via FatmanEngine thresholds update)
        if self.fatman_engine and self.memory:
            self._run_bayesian_recalibration()
        
        # 3. Memory Cleanup (3h UTC)
        if now.hour == self.config["memory_cleanup_hour"]:
            if self.memory:
                self.memory.cleanup()
                log.info("✅ Memory cleanup done")
        
        # 4. Audit Export (4h UTC)
        if now.hour == self.config["audit_export_hour"]:
            if self.memory:
                audit_path = self.data_dir / f"audit_{now.strftime('%Y%m%d')}.json"
                count = self.memory.audit_export(str(audit_path))
                log.info(f"✅ Audit exported: {count} records to {audit_path}")
        
        # 5. State persistence
        self._persist_state()
    
    def _run_bayesian_recalibration(self):
        """Lance recalibration Bayésienne des seuils via Memory."""
        # Récupérer seuils appris en mémoire
        thresholds_learned = self.memory.recall("threshold", min_confidence=0.6)
        if thresholds_learned:
            # Appliquer à FatmanEngine
            for t in thresholds_learned:
                key = t.get("key", "").replace("threshold:", "")
                val = t.get("value", {})
                if key and val:
                    log.info(f"🎯 Applying learned threshold: {key} = {val}")
                    # TODO: update fatman_engine thresholds dynamically
    
    def _risk_check(self):
        """Vérification Risk Shield R10 — tous les cycles."""
        if not self.risk_shield:
            return
        
        status = self.risk_shield.get_status()
        self.state.risk_metrics = status
        
        # Kill switch check - status is a RiskMetrics dataclass
        if status.kill_switch_triggered:
            log.critical("🚨 R10 KILL SWITCH TRIGGERED — Emergency stop!")
            self._emergency_stop()
            if self.telegram:
                self.telegram.send_kill_switch_alert(status)
    
    def _update_rl(self):
        """Met à jour RL Adapter avec trades clos récents."""
        if not self.rl_adapter or not self.memory:
            return
        
        # Récupérer trades clos récents depuis mémoire
        recent_trades = self.memory.store.query_episodes(
            episode_type="trade_close",
            start_time=(datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
            limit=50
        )
        
        for trade in recent_trades:
            payload = json.loads(trade["payload"]) if isinstance(trade["payload"], str) else trade["payload"]
            outcome = trade["outcome"]
            pnl = trade["pnl_pips"]
            
            if outcome and pnl is not None:
                # Update RL
                reward = pnl / 100.0  # Normaliser
                self.rl_adapter.update(reward, payload.get("pair", ""))
    
    def _persist_state(self):
        """Sauvegarde état daemon."""
        self.persistence.save(self.state)
        log.debug(f"💾 State persisted (cycle {self.state.total_cycles})")
    
    def _emergency_stop(self):
        """Arrêt d'urgence complet."""
        log.critical("🛑 EMERGENCY STOP INITIATED")
        self.running = False
        self._shutdown_event.set()
        
        # Fermer composants
        if self.fatman_engine:
            self.fatman_engine.close()
        if self.sdi_watchdog:
            self.sdi_watchdog.stop()
        if self.telegram:
            self.telegram.stop()
        
        self._persist_state()
    
    def stop(self):
        """Arrêt propre."""
        log.info("🛑 Stopping daemon gracefully...")
        self.running = False
        self._shutdown_event.set()
        
        # Wait for loop to exit
        time.sleep(2)
        
        # Cleanup
        if self.fatman_engine:
            self.fatman_engine.close()
        if self.sdi_watchdog:
            self.sdi_watchdog.stop()
        if self.telegram:
            self.telegram.stop()
        
        self._persist_state()
        log.info("✅ Daemon stopped cleanly")


# ─── Factory & CLI ─────────────────────────────────────────────────────────

def create_daemon(config: Optional[Dict] = None) -> V10AutonomousDaemon:
    return V10AutonomousDaemon(config)


def main():
    parser = argparse.ArgumentParser(description="V10 Autonomous Daemon — Cœur du réacteur H24")
    parser.add_argument("--config", type=str, help="Fichier config JSON")
    parser.add_argument("--foreground", action="store_true", help="Run in foreground (default)")
    parser.add_argument("--daemon", action="store_true", help="Run as daemon (background)")
    args = parser.parse_args()
    
    # Setup logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(ROOT / "logs" / "v10_daemon.log", encoding="utf-8"),
        ]
    )
    
    config = {}
    if args.config:
        with open(args.config) as f:
            config = json.load(f)
    
    daemon = create_daemon(config)
    
    if args.daemon:
        # TODO: proper daemonization (double-fork, PID file, etc.)
        import daemon
        with daemon.DaemonContext():
            daemon.start()
    else:
        daemon.start()


if __name__ == "__main__":
    main()