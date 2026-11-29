# =============================================================================
# conftest.py — PowerFlow V10 (autonome)
# Séparé de V9 le 2026-08-14.
#
# Skip automatique des tests nécessitant v9_forces.db (1.74 GB) quand absente
# du projet V10. V10 est autonome : sa copie de v9_forces.db est dans data/.
# =============================================================================

import os
import pytest

V10_ROOT = os.path.dirname(os.path.abspath(__file__))
V9_FORCES_DB = os.path.join(V10_ROOT, "data", "v9_forces.db")

# Vérifie que la DB existe ET fait plus de 1 MB (pas un fichier vide/stub)
_HAS_HEAVY_DB = os.path.exists(V9_FORCES_DB) and os.path.getsize(V9_FORCES_DB) > 1_000_000

# Fichiers de test qui nécessitent v9_forces.db (paper_trades, forces_snapshots, etc.)
_DB_HEAVY_FILES = {
    "test_v10_backtest.py",
    "test_v10_currency_behavior.py",
    "test_v10_dashboard_backtest.py",
    "test_v10_live_pipeline.py",
    "test_v10_market_regime.py",
    "test_v10_phase_a_audit.py",
    "test_v10_phase_b_risk.py",
    "test_v10_phase_c_exec.py",
    "test_v10_phase_d_portfolio.py",
    "test_v10_sigma_oracle.py",
}


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "v10_live: Tests nécessitant une connexion live MT5 ou Telegram réel"
    )
    config.addinivalue_line(
        "markers",
        "v10_db_heavy: Tests nécessitant v9_forces.db (1.74 GB) — skip si absente"
    )
    config.addinivalue_line(
        "markers",
        "slow: Tests lents (skip en CI rapide)"
    )


def pytest_collection_modifyitems(config, items):
    """Skip automatique des tests qui nécessitent v9_forces.db si absente."""
    if not _HAS_HEAVY_DB:
        skip_db = pytest.mark.skip(
            reason="v9_forces.db (1.74 GB) non présente dans V10/data/ — "
                   "projet V10 autonome, copier la DB depuis V9 si nécessaire."
        )
        for item in items:
            test_file = item.nodeid.split("::")[0].replace("\\", "/").split("/")[-1]
            if test_file in _DB_HEAVY_FILES:
                item.add_marker(skip_db)
            elif item.get_closest_marker("v10_db_heavy"):
                item.add_marker(skip_db)
