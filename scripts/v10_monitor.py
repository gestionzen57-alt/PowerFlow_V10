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

def format_force(val):
    """Formate une force avec couleur selon valeur"""
    if val >= 70:
        return colorize(f"{val:5.1f}", "\033[92m")
    elif val >= 50:
        return colorize(f"{val:5.1f}", "\033[93m")
    elif val >= 30:
        return colorize(f"{val:5.1f}", "\033[91m")
    else:
        return colorize(f"{val:5.1f}", "\033[90m")

def format_forces(data):
    """Formate les 8 forces pour affichage compact"""
    forces = data.get("forces", {})
    order = ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]
    parts = []
    for ccy in order:
        val = forces.get(ccy, {}).get("value", 0) if isinstance(forces.get(ccy), dict) else forces.get(ccy, 0)
        parts.append(f"{ccy.upper()}={format_force(val)}")
    return " | ".join(parts)

def format_regime(regime):
    colors = {
        "TREND_UP": "\033[92m",
        "TREND_DOWN": "\033[91m",
        "RANGE": "\033[93m",
        "CHOP": "\033[95m",
        "UNKNOWN": "\033[90m"
    }
    color = colors.get(regime, "\033[97m")
    return f"\033[{color}m{regime}\033[0m"

# Couleurs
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
    return f"{color}{text}\033[0m"

def format_force(val):
    if val >= 70:
        return f"\033[92m{val:5.1f}\033[0m"
    elif val >= 50:
        return f"\033[93m{val:5.1f}\033[0m"
    elif val >= 30:
        return f"\033[91m{val:5.1f}\033[0m"
    else:
        return f"\033[90m{val:5.1f}\033[0m"

def format_forces(data):
    forces = data.get("forces", {})
    order = ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]
    parts = []
    for ccy in order:
        val = forces.get(ccy, {}).get("value", 0) if isinstance(forces.get(ccy), dict) else forces.get(ccy, 0)
        # Format force
        val_f = f"{val:5.1f}"
        if val >= 70:
            parts.append(f"\033[92m{ccy.upper()}={val_f}\033[0m")
        elif val >= 50:
            parts.append(f"\033[93m{ccy.upper()}={val_f}\033[0m")
        elif val >= 30:
            parts.append(f"\033[91m{ccy.upper()}={val_f}\033[0m")
        else:
            parts.append(f"\033[90m{ccy.upper()}={val_f}\033[0m")
    return " | ".join(parts)

def format_regime(regime):
    colors = {
        "TREND_UP": "\033[92m",
        "TREND_DOWN": "\033[91m",
        "RANGE": "\033[93m",
        "CHOP": "\033[95m",
        "UNKNOWN": "\033[90m"
    }
    color = {
        "TREND_UP": "\033[92m",
        "TREND_DOWN": "\033[91m",
        "RANGE": "\033[93m",
        "CHOP": "\033[95m",
        "UNKNOWN": "\033[90m"
    }.get(regime, "\033[97m")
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
                topic, msg = self.sub.recv_multipart(flags=zmq.NOBLOCK)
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
        tf = topic.split(".")[1]
        forces = data.get("forces", {})
        regime = data.get("regime", "UNKNOWN")
        context = data.get("context_score", 0)
        warmup = data.get("forces", {}).get("usd", {}).get("warmup_ok", False) if isinstance(data.get("forces"), dict) else False
        
        forces_str = format_forces({"forces": data.get("forces", {})})
        warmup_str = "\033[92mWARM\033[0m" if data.get("forces", {}).get("usd", {}).get("warmup_ok") else "\033[91mCOLD\033[0m"
        regime_str = format_regime(data.get("regime", "UNKNOWN"))
        
        tf_label = f"{tf:>3}"
        print(f"[{datetime.now().strftime('%H:%M:%S')}] FORMING {tf_label} | {forces_str} | {format_regime(regime)} | ctx={context:.1f} | warmup={warmup}")

    def _handle_closed(self, topic, data, ts):
        tf = topic.split(".")[1]
        forces = data.get("forces", {})
        regime = data.get("regime", "UNKNOWN")
        signal_id = data.get("signal_id", 0)
        
        forces_str = ""
        forces = data.get("forces", {})
        order = ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]
        parts = []
        for ccy in order:
            val = forces.get(ccy, {}).get("value", 0) if isinstance(forces.get(ccy), dict) else forces.get(ccy, 0)
            parts.append(f"{ccy.upper()}={forces.get(ccy, {}).get('value', 0):.1f}" if isinstance(forces.get(ccy), dict) else f"{ccy.upper()}={forces.get(ccy, 0):.1f}")
        forces_str = " | ".join(parts)
        
        regime_str = format_regime(data.get("regime", "UNKNOWN"))
        signal_str = f"SIG={data.get('signal_id',0)}" if data.get("signal_id", 0) else ""
        
        tf_label = f"{topic.split('.')[1]:>3}"
        print(f"[{datetime.now().strftime('%H:%M:%S')}] CLOSED  {tf_label} | {forces_str} | {format_regime(regime)} | {signal_str}")

    def _handle_ticks(self, data, ts):
        forces = data.get("forces", {})  # tick mode uses f_usd etc at root level
        forces_dict = {}
        for ccy in ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]:
            val = data.get(f"f_{ccy}", data.get(ccy, 0))
            forces_dict[ccy] = {"value": val}
        
        forces_str = format_forces({"forces": forces_dict})
        v_usd = data.get("v_usd", data.get("v_usd", 0))
        v_gbp = data.get("v_gbp", data.get("v_gbp", 0))
        print(f"[{datetime.now().strftime('%H:%M:%S')}] TICKS  M1  | {forces_str} | v_USD={v_usd:.2f} v_GBP={v_gbp:.2f}")

if __name__ == "__main__":
    monitor = V10Monitor()
    monitor.run()
