#!/usr/bin/env python3
"""v10_import_snapshots.py — Import de snapshots forces_snapshots depuis une DB source.

Sur un nouveau PC, V10 a besoin de données dans forces_snapshots pour fonctionner.
Ce script copie les N derniers jours de snapshots depuis une DB V9 source.

Usage :
    python scripts/v10_import_snapshots.py --source C:\\projet\\V9\\data\\v9_forces.db --days 30
    python scripts/v10_import_snapshots.py --source /mnt/usb/v9_forces.db --all
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.v10.v10_db_config import V9_FORCES_DB, v9_forces_db_exists


def import_snapshots(source_db: str, dest_db: str, days: int | None = None,
                     all_data: bool = False) -> dict:
    """Importe les snapshots depuis source_db vers dest_db."""

    if not os.path.exists(source_db):
        return {"status": "error", "message": f"DB source non trouvée: {source_db}"}

    src_conn = sqlite3.connect(source_db)
    src_conn.execute("PRAGMA journal_mode=WAL")
    src_cur = src_conn.cursor()

    # Compter les snapshots disponibles
    if all_data:
        count_query = "SELECT COUNT(*) FROM forces_snapshots"
        select_query = "SELECT * FROM forces_snapshots"
    else:
        cutoff = int(time.time()) - (days * 86400)
        count_query = f"SELECT COUNT(*) FROM forces_snapshots WHERE bar_time >= {cutoff}"
        select_query = f"SELECT * FROM forces_snapshots WHERE bar_time >= {cutoff}"

    try:
        total = src_cur.execute(count_query).fetchone()[0]
    except sqlite3.OperationalError:
        src_conn.close()
        return {"status": "error", "message": "Table forces_snapshots non trouvée dans la DB source"}

    if total == 0:
        src_conn.close()
        return {"status": "empty", "message": "Aucun snapshot à importer"}

    print(f"  {total:,} snapshots à importer...", end=" ", flush=True)

    # Connecter destination
    dst_conn = sqlite3.connect(dest_db)
    dst_cur = dst_conn.cursor()

    # Récupérer les noms de colonnes
    src_cur.execute("SELECT * FROM forces_snapshots LIMIT 1")
    columns = [d[0] for d in src_cur.description]
    col_str = ",".join(columns)
    placeholders = ",".join(["?"] * len(columns))

    # Importer par chunks
    chunk_size = 5000
    imported = 0
    errors = 0

    src_cur.execute(select_query)
    while True:
        rows = src_cur.fetchmany(chunk_size)
        if not rows:
            break
        try:
            dst_cur.executemany(
                f"INSERT OR IGNORE INTO forces_snapshots ({col_str}) VALUES ({placeholders})",
                rows
            )
            imported += len(rows)
            if imported % 10000 == 0:
                print(f"{imported:,}...", end=" ", flush=True)
        except Exception as e:
            errors += len(rows)

    dst_conn.commit()
    dst_conn.close()
    src_conn.close()

    print("fait.")
    return {
        "status": "ok",
        "imported": imported,
        "errors": errors,
        "total_available": total,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Import de snapshots depuis une DB V9 source")
    parser.add_argument("--source", required=True, help="Chemin de la DB source (v9_forces.db)")
    parser.add_argument("--dest", default=V9_FORCES_DB, help="Chemin de la DB destination")
    parser.add_argument("--days", type=int, default=30, help="Nombre de jours à importer (défaut: 30)")
    parser.add_argument("--all", action="store_true", help="Importer toute la DB")
    args = parser.parse_args(argv)

    print(f"\n{'='*60}")
    print(f"V10 IMPORT SNAPSHOTS")
    print(f"{'='*60}")
    print(f"Source : {args.source}")
    print(f"Dest   : {args.dest}")
    if args.all:
        print(f"Mode   : Toutes les données")
    else:
        print(f"Mode   : {args.days} derniers jours")
    print(f"{'='*60}\n")

    # S'assurer que la DB dest existe avec le bon schéma
    if not os.path.exists(args.dest) or os.path.getsize(args.dest) < 1000:
        print("  DB destination absente — initialisation...")
        subprocess.run([sys.executable, str(ROOT / "scripts" / "v10_init_db.py"),
                       "--path", args.dest], check=True)

    result = import_snapshots(args.source, args.dest, days=args.days, all_data=args.all)

    print(f"\n{'='*60}")
    print(f"RÉSULTAT")
    print(f"{'='*60}")
    if result["status"] == "ok":
        print(f"  Importés : {result['imported']:,} snapshots")
        if result["errors"]:
            print(f"  Erreurs  : {result['errors']:,} (lignes ignorées)")
        print(f"  Dispo    : {result['total_available']:,} dans la source")
    elif result["status"] == "empty":
        print(f"  {result['message']}")
    else:
        print(f"  ERREUR : {result['message']}")
    print(f"{'='*60}")

    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())