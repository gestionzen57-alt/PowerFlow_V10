#!/usr/bin/env python3
"""
v10_telegram_interface.py — Interface Telegram unique pour V10.

Seule UI du système — Commandes typées + Alertes structurées + Monitoring.

Doctrine : R1 (agit), R6 (explique), R9 (auditable), R10 (capital protected).
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any, Callable
from dataclasses import dataclass, field
from enum import Enum

log = logging.getLogger(__name__)

# ─── Configuration ─────────────────────────────────────────────────────────

TELEGRAM_API = "https://api.telegram.org/bot{token}/{method}"

COMMAND_TIMEOUT_SEC = 10
POLL_INTERVAL_SEC = 2
MAX_MESSAGE_LEN = 4096

# ─── Command Definitions ───────────────────────────────────────────────────

class CommandType(Enum):
    STATUS = "status"
    FORCES = "forces"
    COALITIONS = "coalitions"
    POSITIONS = "positions"
    RISK = "risk"
    HEALTH = "health"
    PAUSE = "pause"
    RESUME = "resume"
    KILL = "kill"
    SCALE = "scale"
    AUDIT = "audit"
    HELP = "help"


@dataclass
class TelegramCommand:
    command: CommandType
    args: List[str] = field(default_factory=list)
    chat_id: str = ""
    user_id: str = ""
    timestamp: str = ""
    raw_text: str = ""


@dataclass
class CommandResult:
    success: bool
    message: str
    data: Optional[Dict] = None


# ─── Telegram Interface ────────────────────────────────────────────────────

class TelegramInterface:
    """
    Interface Telegram bidirectionnelle pour V10.

    Responsabilités :
      - Envoi alertes structurées (Fatman, Health, Risk, Kill Switch)
      - Réception commandes typées (CEO only)
      - Authentification chat_id/user_id
      - Rate limiting + cooldown
      - Audit trail commandes (R9)
    """

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        daemon_ref: Optional[Any] = None,
        allowed_users: Optional[List[str]] = None
    ):
        self.bot_token = bot_token
        self.chat_id = str(chat_id)
        self.daemon = daemon_ref
        self.allowed_users = set(allowed_users or [chat_id])

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._last_update_id = 0
        self._command_handlers: Dict[CommandType, Callable] = {}
        self._cooldowns: Dict[str, float] = {}  # cmd -> last_exec_time
        self._command_cooldown_sec = 5

        # Register default handlers
        self._register_default_handlers()

        log.info(f"TelegramInterface initialized for chat_id={chat_id}")

    def _register_default_handlers(self):
        """Enregistre les handlers de commandes par défaut."""
        self._command_handlers = {
            CommandType.STATUS: self._cmd_status,
            CommandType.FORCES: self._cmd_forces,
            CommandType.COALITIONS: self._cmd_coalitions,
            CommandType.POSITIONS: self._cmd_positions,
            CommandType.RISK: self._cmd_risk,
            CommandType.HEALTH: self._cmd_health,
            CommandType.PAUSE: self._cmd_pause,
            CommandType.RESUME: self._cmd_resume,
            CommandType.KILL: self._cmd_kill,
            CommandType.SCALE: self._cmd_scale,
            CommandType.AUDIT: self._cmd_audit,
            CommandType.HELP: self._cmd_help,
        }

    def start(self):
        """Démarre le polling Telegram en thread daemon."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()
        log.info("TelegramInterface polling started")

    def stop(self):
        """Arrête le polling."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)
        log.info("TelegramInterface stopped")

    def _poll_loop(self):
        """Boucle de polling Telegram (long polling simulé)."""
        while self._running:
            try:
                updates = self._get_updates()
                for update in updates:
                    self._process_update(update)
            except Exception as e:
                log.error(f"Telegram poll error: {e}")
            time.sleep(POLL_INTERVAL_SEC)

    def _get_updates(self) -> List[Dict]:
        """Récupère les nouveaux messages via getUpdates."""
        url = TELEGRAM_API.format(token=self.bot_token, method="getUpdates")
        params = f"?offset={self._last_update_id + 1}&timeout=10&allowed_updates=[\"message\"]"

        try:
            req = urllib.request.Request(url + params)
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode())
                if data.get("ok"):
                    updates = data.get("result", [])
                    if updates:
                        self._last_update_id = max(u["update_id"] for u in updates)
                    return updates
        except Exception as e:
            log.error(f"getUpdates failed: {e}")
        return []

    def _process_update(self, update: Dict):
        """Traite un message entrant."""
        message = update.get("message", {})
        chat_id = str(message.get("chat", {}).get("id", ""))
        user_id = str(message.get("from", {}).get("id", ""))
        text = message.get("text", "").strip()

        # Auth check
        if chat_id != self.chat_id or user_id not in self.allowed_users:
            log.warning(f"Unauthorized access attempt: chat={chat_id}, user={user_id}")
            self._send_message(chat_id, "🚫 Accès non autorisé.")
            return

        if not text.startswith("/"):
            return

        # Parse commande
        parts = text.split()
        cmd_str = parts[0][1:].lower()
        args = parts[1:]

        try:
            cmd_type = CommandType(cmd_str)
        except ValueError:
            self._send_message(chat_id, f"❌ Commande inconnue: /{cmd_str}\nTapez /help pour la liste.")
            return

        # Cooldown check
        cooldown_key = f"{cmd_str}_{chat_id}"
        now = time.time()
        if now - self._cooldowns.get(cooldown_key, 0) < self._command_cooldown_sec:
            self._send_message(chat_id, f"⏳ Cooldown actif pour /{cmd_str}")
            return

        # Execute
        self._cooldowns[cooldown_key] = now
        self._execute_command(cmd_type, args, chat_id, user_id)

    def _execute_command(self, cmd_type: CommandType, args: List[str], chat_id: str, user_id: str):
        """Exécute une commande et renvoie le résultat."""
        handler = self._command_handlers.get(cmd_type)
        if not handler:
            self._send_message(chat_id, f"❌ Handler manquant pour /{cmd_type.value}")
            return

        try:
            result = handler(args)
            if result.success:
                self._send_message(chat_id, result.message, parse_mode="HTML")
            else:
                self._send_message(chat_id, f"❌ {result.message}")
        except Exception as e:
            log.error(f"Command {cmd_type} failed: {e}")
            self._send_message(chat_id, f"❌ Erreur interne: {e}")

    def _send_message(self, chat_id: str, text: str, parse_mode: str = "") -> bool:
        """Envoie un message Telegram."""
        url = TELEGRAM_API.format(token=self.bot_token, method="sendMessage")
        data = {
            "chat_id": chat_id,
            "text": text[:MAX_MESSAGE_LEN],
        }
        if parse_mode:
            data["parse_mode"] = parse_mode

        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(data).encode(),
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode()).get("ok", False)
        except Exception as e:
            log.error(f"sendMessage failed: {e}")
            return False

    # ═══════════════════════════════════════════════════════════════════════════
    # COMMAND HANDLERS
    # ═══════════════════════════════════════════════════════════════════════════

    def _cmd_status(self, args: List[str]) -> CommandResult:
        """Status global du système."""
        if not self.daemon:
            return CommandResult(False, "Daemon non disponible")

        state = self.daemon.state
        fatman = state.last_fatman_result or {}

        msg = f"""📊 <b>V10 STATUS</b>
━━━━━━━━━━━━━━━━━━━━━━━
🔄 Cycles: {state.total_cycles}
⚡ Signaux: {state.total_signals}
📬 Alertes: {state.total_alerts_sent}
❌ Erreurs: {state.total_errors}
⏰ Dernier cycle: {state.last_cycle}
🏥 Santé: {"🟢 OK" if state.consecutive_errors == 0 else f"🔴 {state.consecutive_errors} erreurs"}

📈 <b>FATMAN (dernier)</b>
  Sigma: {fatman.get('sigma', 'N/A')}
  Gap: {fatman.get('gap', 'N/A')}
  Régime: {fatman.get('regime', 'N/A')}
  Signal: {fatman.get('active_signal', {}).get('pair', 'Aucun')} {fatman.get('active_signal', {}).get('direction', '')}
  Fatboy: {'✅ PASS' if fatman.get('fatboy_gate', {}).get('passed') else '❌ FAIL'}
  Contexte: {'✅ Tradeable' if fatman.get('market_context', {}).get('tradeable') else '❌ Bloqué'}
"""
        return CommandResult(True, msg)

    def _cmd_forces(self, args: List[str]) -> CommandResult:
        """Forces devises — Affichage par TF (Identity mapping) avec historique.
        
        Usage: /forces [TF]  (ex: /forces M15, /forces H1, /forces H4, /forces D1)
        Sans argument: affiche le dernier snapshot pour le TF par défaut (M15).
        """
        if not self.daemon or not self.daemon.state.last_fatman_result:
            return CommandResult(False, "Données Fatman non disponibles")

        fatman = self.daemon.state.last_fatman_result
        scores = fatman.get("scores", {})
        sigma = fatman.get("sigma", 0)
        gap = fatman.get("gap", 0)
        regime = fatman.get("regime", "UNKNOWN")
        tf_chart = fatman.get("tf_chart", "M15")
        tf_fatman = fatman.get("tf_fatman", tf_chart)

        # Parse timeframe argument
        requested_tf = args[0].upper() if args else tf_chart
        valid_tfs = ["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1"]
        if requested_tf not in valid_tfs:
            return CommandResult(False, f"Timeframe invalide. Valides: {', '.join(valid_tfs)}")

        # Identity mapping: chaque TF lit ses propres forces
        lines = [
            f"💪 <b>FORCES DEVISES (Identity TF Mapping)</b>",
            f"TF Demandé: {requested_tf} → TF Fatman: {requested_tf} (Identity)",
            f"σ={sigma:.1f} | Gap={gap:.1f} | Regime: {regime}",
            "━━━━━━━━━━━━━━━━━━"
        ]

        # 1. Afficher le snapshot actuel pour le TF demandé
        tf_scores = fatman.get("tf_scores", {})
        if requested_tf in fatman.get("tf_scores", {}):
            scores_tf = fatman["tf_scores"][requested_tf]
            lines.append(f"\n<b>Snapshot actuel {requested_tf}:</b> σ={scores_tf.get('sigma', 0):.1f} Gap={scores_tf.get('gap', 0):.1f}")
            for ccy, val in sorted(scores_tf.get("scores", {}).items(), key=lambda x: x[1], reverse=True):
                emoji = "🟢" if val >= 50 else "🔴"
                lines.append(f"  {'🟢' if val >= 50 else '🔴'} {ccy}: {val:.1f}")

        # 2. Historique / évolution sur les 20 dernières barres pour ce TF
        lines.append(f"\n📈 <b>Évolution {requested_tf} (dernières 20 barres):</b>")
        history_lines = self._get_forces_history(requested_tf, limit=20)
        if history_lines:
            lines.extend(history_lines)
        else:
            lines.append("  Pas d'historique disponible pour ce TF")

        return CommandResult(True, "\n".join(lines))

    def _cmd_coalitions(self, args: List[str]) -> CommandResult:
        """Coalitions détectées — Logique Identity TF par timeframe."""
        if not self.daemon or not self.daemon.state.last_fatman_result:
            return CommandResult(False, "Données Fatman non disponibles")

        fatman = self.daemon.state.last_fatman_result
        ctx = fatman.get("market_context", {})

        if not ctx:
            return CommandResult(False, "Contexte marché non disponible")

        # Coalitions par timeframe (Identity TF)
        tf_coalitions = fatman.get("tf_coalitions", {})

        lines = [
            "🤝 <b>COALITIONS (Identity TF — par TF)</b>",
            "━━━━━━━━━━━━━━━━━━"
        ]

        if tf_coalitions:
            for tf in ["M15", "M30", "H1", "H4"]:
                if tf in tf_coalitions:
                    coal = tf_coalitions[tf]
                    lines.append(f"\n<b>{tf}:</b>")
                    lines.append(f"  🐂 Bull: {', '.join(coal.get('bull_currencies', [])) or 'Aucune'}")
                    lines.append(f"  🐻 Bear: {', '.join(coal.get('bear_currencies', [])) or 'Aucune'}")
                    lines.append(f"  🤝 Solidarité: {coal.get('solidarity_score', 0):.2f}")
                    lines.append(f"  ⚔️ Divergents: {', '.join(coal.get('divergent_currencies', [])) or 'Aucun'}")
        else:
            # Fallback: coalition globale (legacy)
            lines.append(f"🐂 Bull: {', '.join(ctx.get('coalition_bull', [])) or 'Aucune'}")
            lines.append(f"🐻 Bear: {', '.join(ctx.get('coalition_bear', [])) or 'Aucune'}")
            lines.append(f"🤝 Solidarité: {ctx.get('coalition_solidarity', 0):.2f}")
            lines.append(f"⚔️ Divergents: {', '.join(ctx.get('divergent_currencies', [])) or 'Aucun'}")

        lines.append(f"\n🎯 <b>Paires tradeables:</b> {', '.join(ctx.get('tradeable_pairs', [])) or 'Aucune'}")
        lines.append(f"🚫 <b>Paires divergentes:</b> {', '.join(ctx.get('divergent_pairs', [])) or 'Aucune'}")
        lines.append(f"Score: {ctx.get('context_score', 0):.0f}/100 | Tradeable: {'✅' if ctx.get('tradeable') else '❌'}")

        if ctx.get("block_reason"):
            lines.append(f"\n🚫 Blocage: {ctx['block_reason']}")

        return CommandResult(True, "\n".join(lines))

    def _cmd_positions(self, args: List[str]) -> CommandResult:
        """Positions ouvertes."""
        if not self.daemon or not self.daemon.risk_shield:
            return CommandResult(False, "Risk Shield non disponible")

        positions = self.daemon.risk_shield.get_positions()
        if not positions:
            return CommandResult(True, "📭 Aucune position ouverte")

        lines = ["📈 <b>POSITIONS OUVERTES</b>", "━━━━━━━━━━━━━━━━━━"]
        for p in positions:
            pnl_emoji = "🟢" if p.unrealized_pnl_pips >= 0 else "🔴"
            lines.append(
                f"{pnl_emoji} {p.pair} {p.direction} {p.size} lots | "
                f"Entry: {p.entry_price:.5f} | PnL: {p.unrealized_pnl_pips:+.1f} pips"
            )

        return CommandResult(True, "\n".join(lines))

    def _cmd_risk(self, args: List[str]) -> CommandResult:
        """Métriques risque."""
        if not self.daemon or not self.daemon.risk_shield:
            return CommandResult(False, "Risk Shield non disponible")

        status = self.daemon.risk_shield.get_status()

        msg = f"""🛡️ <b>RISK SHIELD R10</b>
━━━━━━━━━━━━━━━━━━
💰 Equity: {status.equity:.2f} | Balance: {status.balance:.2f}
📉 DD: {status.drawdown_pct:.2f}% / Max: {status.max_drawdown_pct:.2f}%
📅 Daily PnL: {status.daily_pnl_pct:+.2f}%
📊 Exposition: {status.total_exposure_pct:.1f}% | Levier: {status.leverage:.2f}x
🔓 Marge libre: {status.free_margin_pct:.1f}%
📦 Positions: {status.open_positions}
🚨 Kill Switch: {'🔴 ACTIF' if status.kill_switch_triggered else '🟢 INACTIF'}
"""
        if status.kill_switch_triggered:
            msg += f"🚨 Raison: {status.kill_switch_reason}\n"

        if status.alerts:
            msg += "\n⚠️ <b>Alertes:</b>\n" + "\n".join(status.alerts)

        return CommandResult(True, msg)

    def _cmd_health(self, args: List[str]) -> CommandResult:
        """Health check complet."""
        if not self.daemon:
            return CommandResult(False, "Daemon non disponible")

        # Déclencher health check manuel
        self.daemon._health_check()

        return CommandResult(True, "🏥 Health check déclenché — voir logs pour détails")

    def _cmd_pause(self, args: List[str]) -> CommandResult:
        """Pause composant."""
        if not args:
            return CommandResult(False, "Usage: /pause <module> (fatman|sdi|alerts|all)")

        module = args[0].lower()
        # TODO: implémenter pause réelle via daemon
        return CommandResult(True, f"⏸️ Module '{module}' mis en pause (simulation)")

    def _cmd_resume(self, args: List[str]) -> CommandResult:
        """Reprend composant."""
        if not args:
            return CommandResult(False, "Usage: /resume <module> (fatman|sdi|alerts|all)")

        module = args[0].lower()
        return CommandResult(True, f"▶️ Module '{module}' repris (simulation)")

    def _cmd_kill(self, args: List[str]) -> CommandResult:
        """Kill switch manuel R10 — CEO ONLY."""
        if not self.daemon or not self.daemon.risk_shield:
            return CommandResult(False, "Risk Shield non disponible")

        # Validation stricte : raison obligatoire
        if not args:
            return CommandResult(False, "Usage: /kill <raison_obligatoire>")

        reason = " ".join(args)
        if len(reason.strip()) < 3:
            return CommandResult(False, "Raison trop courte (min 3 caractères)")

        self.daemon.risk_shield.manual_kill_switch(reason)

        return CommandResult(True, f"🚨 <b>KILL SWITCH ACTIVÉ</b>\nRaison: {reason}")

    def _cmd_scale(self, args: List[str]) -> CommandResult:
        """Scaling capital (CEO only)."""
        if not args:
            return CommandResult(False, "Usage: /scale <montant_USD>")

        # Validation stricte : un seul argument, numérique, positif
        if len(args) != 1:
            return CommandResult(False, "Usage: /scale <montant_USD> (ex: /scale 25000)")

        try:
            amount = float(args[0])
        except ValueError:
            return CommandResult(False, "Montant invalide (doit être numérique)")

        if amount <= 0:
            return CommandResult(False, "Montant doit être positif")
        if amount > 10_000_000:
            return CommandResult(False, "Montant trop élevé (max 10,000,000 USD)")

        if self.daemon and self.daemon.risk_shield:
            self.daemon.risk_shield.set_initial_capital(amount)
            return CommandResult(True, f"💰 Capital mis à jour: ${amount:,.2f}")

        return CommandResult(False, "Risk Shield non disponible")

    def _cmd_audit(self, args: List[str]) -> CommandResult:
        """Export audit trail."""
        if not self.daemon or not self.daemon.memory:
            return CommandResult(False, "Mémoire non disponible")

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        path = f"D:/Projet/V10/data/audit_{timestamp}.json"

        count = self.daemon.memory.audit_export(path)
        return CommandResult(True, f"📋 Audit exporté: {count} enregistrements → {path}")

    def _cmd_help(self, args: List[str]) -> CommandResult:
        """Aide commandes."""
        msg = """🤖 <b>V10 TELEGRAM COMMANDS</b>
━━━━━━━━━━━━━━━━━━
📊 <b>/status</b> — État global système
💪 <b>/forces [TF]</b> — Forces devises (Fatman) + historique
🤝 <b>/coalitions</b> — Coalitions + contexte marché
📈 <b>/positions</b> — Positions ouvertes
🛡️ <b>/risk</b> — Métriques Risk Shield R10
🏥 <b>/health</b> — Health check complet
⏸️ <b>/pause <module></b> — Pause (fatman|sdi|alerts|all)
▶️ <b>/resume <module></b> — Reprise
🚨 <b>/kill [raison]</b> — KILL SWITCH R10 (CEO)
💰 <b>/scale <USD></b> — Capital scaling (CEO)
📋 <b>/audit</b> — Export audit trail
📜 <b>/history [TF]</b> — Historique forces par TF
❓ <b>/help</b> — Cette aide

⚠️ Commandes CEO uniquement: /kill, /scale
"""
        return CommandResult(True, msg)

    # ═══════════════════════════════════════════════════════════════════════════
    # ALERT SENDERS (called by daemon)
    # ═════════════════════════════════════════════════════════════════════════

    def send_fatman_alert(self, result: Any):
        """Envoie alerte Fatman signal."""
        active = result.active_signal
        if not active:
            return

        pair = active.get("pair", "")
        direction = active.get("direction", "")
        confidence = active.get("confidence", 0)
        gap = active.get("gap", 0)
        sigma = result.sigma

        emoji = "🟢" if direction == "LONG" else "🔴"
        msg = f"""{emoji} <b>FATMAN SIGNAL</b>
━━━━━━━━━━━━━━━━━━
📊 {pair} {direction} | Conf: {confidence:.0f}%
💪 Gap: {gap:.1f} | σ: {sigma:.1f}
🎯 Regime: {result.regime}
"""
        self._send_message(self.chat_id, msg, parse_mode="HTML")

    def send_health_alert(self, health: Dict, issues: List[str]):
        """Envoie alerte health check."""
        msg = f"""⚠️ <b>HEALTH ALERT</b>
━━━━━━━━━━━━━━━━━━
{len(issues)} problème(s) détecté(s):
{chr(10).join(f'• {i}' for i in issues)}
"""
        self._send_message(self.chat_id, msg, parse_mode="HTML")

    def send_kill_switch_alert(self, status: Any):
        """Envoie alerte kill switch."""
        msg = f"""🚨 <b>R10 KILL SWITCH ACTIVÉ</b>
━━━━━━━━━━━━━━━━━━
Raison: {status.kill_switch_reason}
DD: {status.drawdown_pct:.2f}% / Max: 10%
Daily PnL: {status.daily_pnl_pct:+.2f}%
Toutes positions fermées.
"""
        self._send_message(self.chat_id, msg, parse_mode="HTML")


# ─── Factory ────────────────────────────────────────────────────────────────

def create_telegram_interface(
    bot_token: str,
    chat_id: str,
    daemon_ref: Optional[Any] = None,
    allowed_users: Optional[List[str]] = None
) -> TelegramInterface:
    return TelegramInterface(bot_token, chat_id, daemon_ref, allowed_users)


__all__ = [
    "TelegramInterface",
    "TelegramCommand",
    "CommandResult",
    "CommandType",
    "create_telegram_interface",
]