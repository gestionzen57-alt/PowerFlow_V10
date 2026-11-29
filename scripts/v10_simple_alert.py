#!/usr/bin/env python3
"""
v10_simple_alert.py — Alertes simples basées sur FatmanEngine unifié.
Lit v9_forces.db → FatmanEngine (scores + signaux Bible + contexte) → Envoie Telegram
"""

from __future__ import annotations

import os
import sys
import json
import time
import argparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Import FatmanEngine
try:
    from core.v10.v10_fatman_engine import create_fatman_engine, FatmanResult
except ImportError:
    print("❌ FatmanEngine non disponible")
    sys.exit(1)

# ─── Config ──────────────────────────────────────────────────────────────
SUPPORTED_PAIRS = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD"]
CURRENCIES = ["EUR", "GBP", "USD", "JPY", "CHF", "AUD", "CAD", "NZD"]
PAIR_TO_CURRENCIES = {
    "EURUSD": ("EUR", "USD"),
    "GBPUSD": ("GBP", "USD"),
    "USDJPY": ("USD", "JPY"),
    "USDCHF": ("USD", "CHF"),
    "AUDUSD": ("AUD", "USD"),
    "USDCAD": ("USD", "CAD"),
    "NZDUSD": ("NZD", "USD"),
}

# Seuils d'alerte (surchargeables par calibration)
ALERT_CONFIG = {
    "min_confidence": 50.0,        # Confiance min pour alerter (baissé pour test)
    "min_gap": 25.0,               # Gap min pour signal valide
    "min_sigma": 12.0,             # Sigma min (éviter zone grise si possible)
    "max_sigma": 35.0,             # Sigma max (filtre bruit)
    "require_fatboy": False,       # Exiger Fatboy Gate passed
    "require_context_tradeable": True,  # Exiger market context tradeable
    "cooldown_sec": 300,           # 5 min entre alertes même paire/direction
}

# ─── DB Path ─────────────────────────────────────────────────────────────
def get_v9_db_path() -> Path:
    path = os.getenv("V9_FORCES_DB_PATH")
    if path:
        return Path(path)
    return ROOT / "data" / "v9_forces.db"

# ─── Telegram ────────────────────────────────────────────────────────────
def load_telegram_config() -> Optional[dict]:
    cfg_path = ROOT / "config" / "telegram.json"
    if not cfg_path.exists():
        return None
    with open(cfg_path) as f:
        cfg = json.load(f)
    return {
        "bot_token": cfg.get("bot_token") or cfg.get("BOT_TOKEN"),
        "chat_id": str(cfg.get("chat_id") or cfg.get("CHAT_ID")),
    }

def send_telegram(message: str, config: dict) -> bool:
    try:
        import urllib.request
        url = f"https://api.telegram.org/bot{config['bot_token']}/sendMessage"
        data = json.dumps({
            "chat_id": config["chat_id"],
            "text": message,
            "parse_mode": "HTML"
        }).encode()
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)
        return True
    except Exception as e:
        print(f"[Telegram] Erreur: {e}")
        return False

# ─── Format Alerte ───────────────────────────────────────────────────────
def format_alert(result: FatmanResult, config: Dict) -> Optional[str]:
    """Formate une alerte Telegram depuis le résultat FatmanEngine."""
    
    # Vérifier s'il y a un signal actif
    active = result.active_signal
    if not active:
        return None
    
    # Filtres de qualité
    confidence = active.get("confidence", 0)
    gap = active.get("gap", 0)
    sigma = result.sigma
    
    if confidence < config["min_confidence"]:
        return None
    if gap < config["min_gap"]:
        return None
    if sigma < config["min_sigma"] and sigma > 0:
        return None
    if sigma > config["max_sigma"] and sigma > 0:
        return None
    
    # Fatboy Gate check
    if config["require_fatboy"] and result.fatboy_gate:
        if not result.fatboy_gate.get("passed", False):
            return None
    
    # Market Context check
    if config["require_context_tradeable"] and result.market_context:
        if not result.market_context.get("tradeable", False):
            return None
    
    # Construire message
    pair = active.get("pair", "?")
    direction = active.get("direction", "?")
    is_institutional = active.get("is_institutional", False)
    is_safe_haven = active.get("is_safe_haven", False)
    is_aligned_mtf = active.get("is_aligned_mtf", False)
    wr_target = active.get("wr_target", 0)
    rr_target = active.get("rr_target", 0)
    notes = active.get("notes", [])
    
    # Forces pour le message
    scores = result.scores
    base, quote = PAIR_TO_CURRENCIES.get(pair, ("?", "?"))
    base_score = scores.get(base, 0)
    quote_score = scores.get(quote, 0)
    
    # Devises fortes/faibles (top 3 / bottom 3)
    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    strong = [f"{ccy} {score:+.1f}" for ccy, score in sorted_scores[:3]]
    weak = [f"{ccy} {score:+.1f}" for ccy, score in sorted_scores[-3:]]
    
    # TF alignés (depuis multi-TF si dispo)
    aligned_tfs = []
    if result.fatboy_gate:
        if result.fatboy_gate.get("harmonie_ok"):
            aligned_tfs.append("M30=H1")
    
    emoji = "🟢" if direction == "LONG" else "🔴"
    inst_flag = " 🏛️ INST" if is_institutional else ""
    sh_flag = " 🛡️ SAFE-HAVEN" if is_safe_haven else ""
    mtf_flag = " 📊 MTF" if is_aligned_mtf else ""
    
    # Entrée/SL/TP basiques (à améliorer avec ATR)
    entry = 0.0  # Sera rempli si dispo
    sl = 0.0
    tp = 0.0
    
    msg = f"""{emoji} <b>FATMAN SIGNAL {inst_flag}{sh_flag}{mtf_flag}</b> — {datetime.now(timezone.utc).strftime('%H:%M UTC')}
━━━━━━━━━━━━━━━━━━━━━━━━━━━
📊 <b>PAIRE :</b> {pair} ({direction})
🎯 <b>CONFIANCE :</b> {confidence:.0f}% | WR cible: {wr_target:.0f}% | R:R {rr_target:.1f}
💪 <b>FORCES :</b> {' | '.join(strong)}
💨 <b>FAIBLES :</b> {' | '.join(weak)}
⚡ <b>SIGMA :</b> {sigma:.1f} | <b>GAP :</b> {gap:.1f} | <b>REGIME :</b> {result.regime}
📍 <b>ENTRY :</b> {entry:.5f} | <b>SL :</b> {sl:.5f} | <b>TP :</b> {tp:.5f}
━━━━━━━━━━━━━━━━━━━━━━━━━━━"""
    
    if notes:
        msg += f"\n📝 <b>NOTES :</b> {'; '.join(notes)}"
    
    # Contexte marché
    if result.market_context:
        ctx = result.market_context
        msg += f"\n🌍 <b>CONTEXTE :</b> {ctx.get('cycle','?')} / {ctx.get('phase','?')} | Score: {ctx.get('context_score',0):.0f}/100 | Tradeable: {'✅' if ctx.get('tradeable') else '❌'}"
        if ctx.get("block_reason"):
            msg += f" | Blocage: {ctx['block_reason']}"
    
    # Fatboy Gate
    if result.fatboy_gate:
        gate = result.fatboy_gate
        status = "✅ PASS" if gate.get("passed") else f"❌ FAIL ({gate.get('downgrade_reason','')})"
        msg += f"\n🚪 <b>FATBOY GATE :</b> {status}"
    
    return msg


# ─── Main Loop ───────────────────────────────────────────────────────────
def run_once(engine, tg_config: Optional[dict], last_alerts: Dict[str, float], config: Dict) -> Dict[str, float]:
    print(f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] Scan FatmanEngine...")
    
    try:
        # Calcul complet
        result = engine.compute("M15")
        
        print(f"  TF: {result.tf_chart}→{result.tf_fatman} | Sigma: {result.sigma:.1f} | Gap: {result.gap:.1f} | Regime: {result.regime}")
        print(f"  Scores: " + " | ".join([f"{k}={v:.1f}" for k,v in result.scores.items()]))
        
        if result.active_signal:
            print(f"  🎯 Signal actif: {result.active_signal['pair']} {result.active_signal['direction']} (conf={result.active_signal['confidence']:.0f}%)")
        
        # Formater et envoyer alerte
        msg = format_alert(result, config)
        if msg:
            key = f"{result.active_signal['pair']}_{result.active_signal['direction']}"
            now = time.time()
            if now - last_alerts.get(key, 0) >= config["cooldown_sec"]:
                print(f"  🔔 ENVOI ALERTE: {result.active_signal['pair']} {result.active_signal['direction']}")
                if tg_config:
                    if send_telegram(msg, tg_config):
                        print(f"  ✅ Telegram envoyé")
                    else:
                        print(f"  ❌ Échec Telegram")
                last_alerts[key] = now
            else:
                print(f"  ⏳ Cooldown actif pour {key}")
        else:
            print("  Aucune alerte (filtres non passés)")
        
        if result.fatboy_gate:
            gate = result.fatboy_gate
            print(f"  🚪 Fatboy: {'PASS' if gate.get('passed') else 'FAIL (' + gate.get('downgrade_reason', '') + ')'}")
        
        if result.market_context:
            ctx = result.market_context
            print(f"  🌍 Contexte: {ctx.get('cycle')}/{ctx.get('phase')} | Score: {ctx.get('context_score',0):.0f} | Tradeable: {ctx.get('tradeable')}")
        
    except Exception as e:
        print(f"  ❌ Erreur compute: {e}")
        import traceback
        traceback.print_exc()
    
    return last_alerts


def main():
    parser = argparse.ArgumentParser(description="Alertes FatmanEngine unifié")
    parser.add_argument("--watch", action="store_true", help="Boucle continue")
    parser.add_argument("--interval", type=int, default=60, help="Intervalle scan (sec)")
    parser.add_argument("--test", action="store_true", help="Test unique + affichage complet")
    parser.add_argument("--db", type=str, help="Chemin v9_forces.db (override)")
    args = parser.parse_args()

    # DB Path
    if args.db:
        db_path = Path(args.db)
    else:
        db_path = get_v9_db_path()

    if not db_path.exists():
        print(f"❌ DB introuvable: {db_path}")
        return 1

    # Telegram
    tg_config = load_telegram_config()
    if tg_config:
        print("✅ Telegram configuré")
    else:
        print("⚠️  Telegram non configuré")

    # Config alertes
    config = ALERT_CONFIG.copy()

    print(f"📊 DB: {db_path}")
    print(f"🔍 FatmanEngine M15→H1")
    print(f"⚙️  Seuils: conf>={config['min_confidence']} gap>={config['min_gap']} sigma∈[{config['min_sigma']},{config['max_sigma']}]")
    print("─" * 60)

    # Créer engine
    engine = create_fatman_engine(str(db_path))
    
    # Health check
    health = engine.health_check()
    print(f"🏥 Health: calc_ok={health.get('calc_ok')} symbols={health.get('symbols')}")

    last_alerts = {}

    if args.test:
        print("\n🧪 MODE TEST — Calcul complet:")
        result = engine.compute("M15")
        print(f"  Scores: {result.scores}")
        print(f"  Sigma: {result.sigma:.1f} | Gap: {result.gap:.1f} | Regime: {result.regime}")
        print(f"  Bible signals: {len(result.bible_signals)}")
        for s in result.bible_signals:
            print(f"    S{s['signal_id']}: {s['pair']} {s['direction']} conf={s['confidence']:.0f}% gap={s['gap']:.1f}")
        print(f"  Active: {result.active_signal}")
        print(f"  Fatboy: {result.fatboy_gate}")
        print(f"  Context: {result.market_context}")
        print(f"  RL features: {len(result.rl_features)} dims")
        engine.close()
        return 0

    if args.watch:
        print(f"👀 Mode surveillance — scan toutes les {args.interval}s (Ctrl+C pour arrêter)")
        try:
            while True:
                last_alerts = run_once(engine, tg_config, last_alerts, config)
                time.sleep(args.interval)
        except KeyboardInterrupt:
            print("\n👋 Arrêt")
        finally:
            engine.close()
    else:
        run_once(engine, tg_config, last_alerts, config)
        engine.close()

    return 0


if __name__ == "__main__":
    import time
    sys.exit(main())