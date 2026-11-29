#!/usr/bin/env bash
# =============================================================================
# V10_CLEANUP.sh — Nettoyage DB + arrêt processus avant redémarrage VPS
# À exécuter à 23:00 Paris (21:00 UTC) après fermeture du marché.
# =============================================================================
set -uo pipefail

echo "=== V10 CLEANUP $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="

# 1. Arrêter le capture_server V9 (port 31685) s'il tourne
echo "[1/5] Arrêt capture_server..."
PID=$(netstat -ano 2>/dev/null | grep ":31685" | grep LISTENING | awk '{print $NF}' | head -1)
if [ -n "$PID" ] && [ "$PID" != "0" ]; then
    taskkill //PID "$PID" //F 2>/dev/null && echo "  capture_server PID=$PID arrêté" || echo "  WARN: échec arrêt PID=$PID"
else
    echo "  capture_server non trouvé sur port 31685"
fi

# 2. Arrêter les processus Python V9/V10 résiduels
echo "[2/5] Arrêt processus Python..."
TASK_LIST=$(tasklist 2>/dev/null | grep -i python | awk '{print $2}')
for PID in $TASK_LIST; do
    CMD=$(wmic process where ProcessId=$PID get CommandLine 2>/dev/null | grep -i "projet" || true)
    if [ -n "$CMD" ]; then
        taskkill //PID "$PID" //F 2>/dev/null && echo "  Python PID=$PID arrêté" || true
    fi
done

# 3. Compacter v9_forces.db (32 GB → VACUUM)
echo "[3/5] Compactage v9_forces.db (32 GB)..."
SQLITE3=$(which sqlite3 2>/dev/null || echo "sqlite3")
cd "$(dirname "$0")/.." || exit 2
SIZE_BEFORE=$(stat -c%s data/v9_forces.db 2>/dev/null || echo 0)
echo "  Taille avant: $(( SIZE_BEFORE / 1024 / 1024 )) MB"
$SQLITE3 data/v9_forces.db "VACUUM;" 2>&1 && echo "  VACUUM OK" || echo "  WARN: VACUUM échoué"
SIZE_AFTER=$(stat -c%s data/v9_forces.db 2>/dev/null || echo 0)
echo "  Taille après: $(( SIZE_AFTER / 1024 / 1024 )) MB"

# 4. Nettoyer les vieux reports (>7 jours)
echo "[4/5] Nettoyage vieux reports..."
cd "$(dirname "$0")/.." || exit 2
find reports/ -name "*.json" -mtime +7 -delete 2>/dev/null && echo "  Vieux reports supprimés" || echo "  Rien à nettoyer"
cd /c/projet/V10 || exit 2
find reports/ -name "*.json" -mtime +7 -delete 2>/dev/null && echo "  V10 vieux reports supprimés" || echo "  Rien à nettoyer"

# 5. Nettoyer les caches Python
echo "[5/5] Nettoyage caches Python..."
find "$(dirname "$0")/.." -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null
find /c/projet/V10 -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null
echo "  __pycache__ nettoyés"

echo "=== CLEANUP TERMINÉ — Prêt pour redémarrage VPS ==="
echo "Après reboot : cd C:\\projet\\V10 && python -m pytest tests/test_v10_*.py -q"
