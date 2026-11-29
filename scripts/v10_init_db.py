#!/usr/bin/env python3
"""v10_init_db.py — Initialise une DB v9_forces.db fraîche pour V10 autonome.

Sur un nouveau PC sans V9, V10 a besoin d'une DB avec le schéma forces_snapshots
pour fonctionner. Ce script crée la DB avec le schéma correct (48 colonnes)
+ les tables V10 propres.

La DB sera ensuite alimentée soit par :
  1. L'EA V9 (V9_Sonde_M1.mq4 + capture_server port 31685) si V9 est installé
  2. Import de snapshots depuis une autre DB (v10_import_snapshots.py)
  3. Le système attend les données — V10 fonctionne en mode replay sur l'historique

Usage :
    python scripts/v10_init_db.py                    # crée data/v9_forces.db
    python scripts/v10_init_db.py --path D:\\data\\  # crée ailleurs
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCHEMA_FORCES_SNAPSHOTS = """
CREATE TABLE IF NOT EXISTS forces_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id TEXT UNIQUE,
    schema_version TEXT,
    timestamp TEXT,
    source TEXT,
    symbol TEXT,
    timeframe TEXT,
    bar_time INTEGER,
    bar_close_time INTEGER,
    server_time INTEGER,
    capture_time INTEGER,
    shift INTEGER,
    is_closed_bar BOOLEAN,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    tick_volume INTEGER,
    spread_points INTEGER,
    spread_price REAL,
    bid REAL,
    ask REAL,
    mid REAL,
    force_usd REAL,
    force_gbp REAL,
    force_eur REAL,
    force_jpy REAL,
    force_cad REAL,
    force_chf REAL,
    force_aud REAL,
    force_nzd REAL,
    direction TEXT,
    vitesse REAL,
    croisement_detecte BOOLEAN,
    croisement_partenaire TEXT,
    croisement_direction TEXT,
    recroisement_detecte BOOLEAN,
    recroisement_contexte TEXT,
    rejet_repulsion_detecte BOOLEAN,
    rejet_intensite REAL,
    compression_extension_etat TEXT,
    compression_extension_intensite REAL,
    stale BOOLEAN,
    age_ms INTEGER,
    stale_threshold_ms INTEGER,
    created_at TEXT,
    cvd_delta INTEGER,
    cvd_cumul INTEGER
);
"""

INDEXES_FORCES = [
    "CREATE INDEX IF NOT EXISTS idx_fs_symbol_tf_bar ON forces_snapshots(symbol, timeframe, bar_time);",
    "CREATE INDEX IF NOT EXISTS idx_fs_closed ON forces_snapshots(is_closed_bar);",
    "CREATE INDEX IF NOT EXISTS idx_fs_bar_time ON forces_snapshots(bar_time);",
]

SCHEMA_PAPER_TRADES = """
CREATE TABLE IF NOT EXISTS paper_trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id TEXT UNIQUE,
    timestamp TEXT,
    symbol TEXT,
    direction TEXT,
    signal_level TEXT,
    confidence REAL,
    entry_price REAL,
    exit_price REAL,
    tp_price REAL,
    sl_price REAL,
    lot_size REAL,
    pnl_pips REAL,
    pnl_usd REAL,
    status TEXT DEFAULT 'open',
    opened_at TEXT,
    closed_at TEXT,
    outcome TEXT,
    profit_usd REAL,
    resolved_at TEXT,
    audit_json TEXT
);
"""

SCHEMA_SIGNALS = """
CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT,
    symbol TEXT,
    timeframe TEXT,
    signal_type TEXT,
    direction TEXT,
    confidence REAL,
    level TEXT,
    audit_json TEXT
);
"""

SCHEMA_DECISIONS = """
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id TEXT UNIQUE,
    timestamp TEXT,
    symbol TEXT,
    timeframe TEXT,
    direction TEXT,
    confidence REAL,
    signal_level TEXT,
    filtered_level TEXT,
    action TEXT,
    audit_json TEXT
);
"""


def init_db(db_path: str | Path) -> dict:
    """Crée la DB avec tous les schémas nécessaires à V10."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    if db_path.exists() and db_path.stat().st_size > 1000:
        return {
            "status": "exists",
            "path": str(db_path),
            "size_mb": round(db_path.stat().st_size / 1024 / 1024, 1),
            "message": "DB existe déjà — utilisez --force pour recréer (ATTENTION: perte de données)",
        }

    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()

    tables_created = []

    # Table forces_snapshots (schéma V9 — V10 lit cette table)
    cur.execute(SCHEMA_FORCES_SNAPSHOTS)
    tables_created.append("forces_snapshots")
    for idx in INDEXES_FORCES:
        cur.execute(idx)

    # Table paper_trades (V10 lit pour comparaison V9 vs V10)
    cur.execute(SCHEMA_PAPER_TRADES)
    tables_created.append("paper_trades")

    # Table signals (V10 lit)
    cur.execute(SCHEMA_SIGNALS)
    tables_created.append("signals")

    # Table decisions (V10 lit)
    cur.execute(SCHEMA_DECISIONS)
    tables_created.append("decisions")

    conn.commit()
    conn.close()

    return {
        "status": "created",
        "path": str(db_path),
        "tables": tables_created,
        "message": "DB créée — alimentez-la via EA V9 ou import de snapshots",
    }


def main(argv=None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Initialise une DB v9_forces.db fraîche pour V10")
    parser.add_argument("--path", default=str(ROOT / "data" / "v9_forces.db"),
                        help="Chemin de la DB à créer")
    parser.add_argument("--force", action="store_true",
                        help="Écrase la DB existante (ATTENTION: perte de données)")
    args = parser.parse_args(argv)

    db_path = Path(args.path)
    if args.force and db_path.exists():
        db_path.unlink()
        print(f"DB supprimée: {db_path}")

    result = init_db(db_path)
    print(f"\n{'='*60}")
    print(f"V10 DB INIT")
    print(f"{'='*60}")
    print(f"Statut : {result['status']}")
    print(f"Path   : {result['path']}")
    if 'tables' in result:
        print(f"Tables : {', '.join(result['tables'])}")
    if 'size_mb' in result:
        print(f"Taille : {result['size_mb']} MB")
    print(f"Message : {result['message']}")
    print(f"{'='*60}")

    return 0 if result['status'] in ('created', 'exists') else 1


if __name__ == "__main__":
    sys.exit(main())