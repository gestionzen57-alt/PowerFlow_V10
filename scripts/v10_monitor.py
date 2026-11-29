#!/usr/bin/env python3
"""
v10_monitor.py — Real-time V10 Bridge Monitor (ZeroMQ SUB)
Affiche en temps réel les forces, régimes, signaux depuis le bridge V10.
"""

import zmq
import json
import sys
import signal
from datetime import datetime
from collections import defaultdict
from typing import Any, Dict, Union

# ──────────────────────────────────────────────────────────────────────────────
ZMQ_ADDR = "tcp://127.0.0.1:5555"
TOPICS = ["forming.", "closed.", "ticks."]

# Couleurs ANSI
class Colors:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"
    GRAY = "\033[90m"

def colorize(text, color):
    return f"{color}{text}{Colors.RESET}"

def _extract_force(forces: Any, ccy: str) -> float:
    """
    Extrait la valeur de force pour une devise.
    Gère: dict {"value": ...}, float/int, None, absent.
    Retourne 50.0 par défaut.
    """
    if forces is None:
        return 50.0
    if not isinstance(forces, dict):
        return 50.0
    val = forces.get(ccy, 50.0)
    if isinstance(val, dict):
        return float(val.get("value", 50.0))
    elif isinstance(val, (int, float)):
        return float(val)
    return 50.0

def format_force(val: float) -> str:
    """Formate une force avec couleur selon valeur"""
    val_f = f"{val:5.1f}"
    if val >= 70:
        return f"\033[92m{val_f}\033[0m"
    elif val >= 50:
        return f"\033[93m{val_f}\033[0m"
    elif val >= 30:
        return f"\033[91m{val_f}\033[0m"
    else:
        return f"\033[90m{val_f}\033[0m"

def format_forces(data: Dict[str, Any]) -> str:
    """Formate les 8 forces pour affichage compact"""
    forces = data.get("forces", {})
    order = ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]
    parts = []
    for ccy in order:
        val = _extract_force(forces, ccy)
        parts.append(f"{ccy.upper()}={format_force(val)}")
    return " | ".join(parts)

def format_regime(regime: str) -> str:
    colors = {
        "TREND_UP": "\033[92m",
        "TREND_DOWN": "\033[91m",
        "RANGE": "\033[93m",
        "CHOP": "\033[95m",
        "UNKNOWN": "\033[90m"
    }
    color = colors.get(regime, "\033[97m")
    return f"{color}{regime}\033[0m"

# ──────────────────────────────────────────────────────────────────────────────
class V10Monitor:
    def __init__(self):
        self.ctx = zmq.Context()
        self.sub = self.ctx.socket(zmq.SUB)
        self.sub.connect("tcp://127.0.0.1:5555")
        self.sub.setsockopt_string(zmq.SUBSCRIBE, "")
        self.sub.setsockopt(zmq.RCVTIMEO, 1000)
        self.running = True

        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)

        self.stats = defaultdict(int)
        self.last_forces = {}
        self.last_regime = {}

    def _signal_handler(self, signum, frame):
        self.running = False
        print("\n\n🛑 Arrêt demandé...")

    def run(self):
        print(f"\n{'='*70}")
        print(f"  V10 MONITOR — ZeroMQ SUB on tcp://127.0.0.1:5555")
        print(f"  Topics: forming.*, closed.*, ticks.*")
        print(f"{'='*70}\n")

        while self.running:
            try:
                topic, msg = self.sub.recv_multipart()  # RCVTIMEO=1000 handles timeout, no NOBLOCK
                topic_str = topic.decode()
                data = json.loads(msg.decode())

                ts = datetime.now().strftime('%H:%M:%S')

                if topic_str.startswith("forming."):
                    self._handle_forming(topic_str, data, ts)
                elif topic_str.startswith("closed."):
                    self._handle_closed(topic_str, data, ts)
                elif topic_str == "ticks.m1":
                    self._handle_ticks(data, ts)
                else:
                    print(f"[{datetime.now().strftime('%H:%M:%S')}] UNKNOWN: {topic_str}")

            except zmq.Again:
                pass
            except json.JSONDecodeError:
                pass
            except Exception as e:
                print(f"[{datetime.now().strftime('%H:%M:%S')}] ERROR: {e}")

    def _handle_forming(self, topic, data, ts):
        tf = topic.split(".")[1].upper()
        forces = data.get("forces") or {}
        regime = data.get("regime", "UNKNOWN")
        context = data.get("context_score", 0)
        regime_prob = data.get("regime_prob")

        forces_str = format_forces(data)

        # Check warmup - handle both dict and flat formats
        usd_force = forces.get("usd", 50.0)
        if isinstance(usd_force, dict):
            warmup = usd_force.get("warmup_ok", False)
        else:
            warmup = False

        warmup_str = "\033[92mWARM\033[0m" if warmup else "\033[91mCOLD\033[0m"

        # Build output with regime_prob if present
        regime_str = format_regime(regime)
        extra = f" | prob={regime_prob:.2f}" if regime_prob is not None else ""

        print(f"[{datetime.now().strftime('%H:%M:%S')}] FORMING {tf:>3} | {forces_str} | {regime_str} | ctx={context:.1f} | warmup={warmup_str}{extra}")

    def _handle_closed(self, topic, data, ts):
        tf = topic.split(".")[1].upper()
        forces = data.get("forces") or {}
        regime = data.get("regime", "UNKNOWN")
        signal_id = data.get("signal_id", 0)
        regime_prob = data.get("regime_prob")

        forces_str = format_forces(data)

        regime_str = format_regime(regime)
        signal_str = f"SIG={signal_id}" if signal_id else ""
        extra = f" | prob={regime_prob:.2f}" if regime_prob is not None else ""

        print(f"[{datetime.now().strftime('%H:%M:%S')}] CLOSED {tf:>3} | {forces_str} | {regime_str}{extra} | {signal_str}")

    def _handle_ticks(self, data, ts):
        # For ticks, forces are at root level as f_usd, f_eur, etc.
        forces = {}
        for ccy in ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]:
            # Try f_ccy first (bridge format), then ccy, then default 50.0
            val = data.get(f"f_{ccy}", data.get(ccy, 50.0))
            if isinstance(val, dict):
                forces[ccy] = val.get("value", 50.0)
            else:
                forces[ccy] = float(val) if isinstance(val, (int, float)) else 50.0

        forces_str = format_forces({"forces": forces})

        v_usd = data.get("v_usd", data.get("v_usd", 0))
        v_gbp = data.get("v_gbp", data.get("v_gbp", 0))
        print(f"[{datetime.now().strftime('%H:%M:%S')}] TICKS  M1  | {forces_str} | v_USD={v_usd:.2f} v_GBP={v_gbp:.2f}")

if __name__ == "__main__":
    monitor = V10Monitor()
    monitor.run()
