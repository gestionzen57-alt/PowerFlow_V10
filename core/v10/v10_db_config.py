"""Configuration centralisée des chemins DB pour V10.

V10 est autonome dans C:\\projet\\V10. Sa copie de v9_forces.db (1.74 GB,
purgée 2026-08-15) est dans data/v9_forces.db en lecture seule.
Cette config centralise tous les chemins.

Pour rediriger V10 vers une autre instance de V9 :
    set V9_FORCES_DB_PATH=D:\\autre_chemin\\v9_forces.db
"""

import os
from pathlib import Path

# Racine du projet V10
V10_ROOT = Path(__file__).resolve().parents[2]

# DBs propres à V10 (dans C:\\projet\\V10\\data\\)
V10_DECISIONS_DB = str(V10_ROOT / "data" / "v10_decisions.db")
V10_BEHAVIORS_DB = str(V10_ROOT / "data" / "v10_behaviors.db")
V10_LEARNING_DB = str(V10_ROOT / "data" / "v10_learning_state.db")
V10_POWERFLOW_DB = str(V10_ROOT / "data" / "powerflow_v10.db")

# DB V9 (lecture seule, copie locale dans V10/data/)
# Override par env var si V9 est ailleurs
V9_FORCES_DB = os.getenv(
    "V9_FORCES_DB_PATH",
    str(V10_ROOT / "data" / "v9_forces.db"),
)

# DB V9 cycle memory (lecture seule)
V9_CYCLE_MEMORY_DB = os.getenv(
    "V9_CYCLE_MEMORY_DB_PATH",
    str(V10_ROOT / "data" / "v9_cycle_memory.db"),
)


def get_v9_forces_db() -> str:
    """Retourne le chemin de la DB V9 forces (lecture seule)."""
    return V9_FORCES_DB


def v9_forces_db_exists() -> bool:
    """Vérifie que la DB V9 forces existe et fait plus de 1 Mo."""
    return os.path.exists(V9_FORCES_DB) and os.path.getsize(V9_FORCES_DB) > 1_000_000