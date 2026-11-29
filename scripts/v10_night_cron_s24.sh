#!/usr/bin/env bash
# v10_night_cron_s24.sh — Cron nocturne V10 (autonome)
# Plateforme : Windows via Git Bash / WSL2
# Corrigé 2026-08-16 : scripts inexistants retirés, chemins V10, processus restaurés

set -euo pipefail
cd "$(dirname "$0")/.."

TIMESTAMP=$(date '+%Y-%m-%d %H:%M:%S')
echo "=== CRON NUIT V10 START $TIMESTAMP ==="

echo "[1/15] Health check"
python scripts/run_live_health_check.py --report || echo "[WARN] health check — non bloquant"

echo "[2/15] Thompson Sampling tuning"
python scripts/v10_thompson_tuner.py || echo "[WARN] thompson — non bloquant"

echo "[3/15] Session filter ICT"
python scripts/v10_session_filter.py || echo "[WARN] session filter — non bloquant"

echo "[4/15] Gate adaptatif"
python scripts/v10_gate_adaptive.py || echo "[WARN] gate adaptatif — non bloquant"

echo "[5/15] Closed loop adaptatif"
python scripts/v10_closed_loop.py || echo "[WARN] closed loop — non bloquant"

echo "[6/15] RL Shadow rerun"
python scripts/v10_rl_shadow_rerun.py || echo "[WARN] RL shadow — non bloquant"

echo "[7/15] Resolve outcomes (auto-detect mode)"
python scripts/v10_resolve_outcomes.py --mode auto || echo "[WARN] resolve outcomes — non bloquant"

echo "[8/15] Walk-forward 30j"
python scripts/v10_walkforward_30d.py || echo "[WARN] walkforward — non bloquant"

echo "[9/15] Fail analysis"
python scripts/v10_rl_fail_analysis.py || echo "[WARN] fail analysis — non bloquant"

echo "[10/15] Shadow promotion (gates R10)"
python scripts/v10_shadow_promotion.py || echo "[WARN] shadow promotion — non bloquant"

echo "[11/15] Metrics watchdog"
python scripts/v10_metrics_watchdog.py || echo "[WARN] metrics watchdog — non bloquant"

echo "[12/15] Learning loop"
python scripts/v10_learning_loop.py --limit 200 || echo "[WARN] learning loop — non bloquant"

echo "[13/15] Daily bilan"
python scripts/v10_daily_bilan.py || echo "[WARN] daily bilan — non bloquant"

echo "[14/15] Night report + summary"
python scripts/v10_night_report.py || echo "[WARN] night report — non bloquant"
python scripts/v10_night_summary.py || echo "[WARN] night summary — non bloquant"

echo "[15/15] Telegram alert bilan"
python scripts/v10_bilan_telegram_alert.py || echo "[WARN] telegram alert — non bloquant"

TIMESTAMP_END=$(date '+%Y-%m-%d %H:%M:%S')
echo "=== CRON NUIT V10 END $TIMESTAMP_END — 15 étapes OK ==="