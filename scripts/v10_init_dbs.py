#!/usr/bin/env python3
"""
v10_init_dbs.py — Initialisation des 3 DBs V10 (forming, closed, ticks_m1)
Architecture : GBPUSD unique, 8 timeframes, ZeroMQ ready, Fatman v2.0.0
"""

import sqlite3
import json
from pathlib import Path
from datetime import datetime, timedelta, timezone

# ──────────────────────────────────────────────────────────────────────────────
# CONFIGURATION
# ──────────────────────────────────────────────────────────────────────────────

V10_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = V10_ROOT / "data"

DB_FORMING = DATA_DIR / "v10_forming.db"
DB_CLOSED = DATA_DIR / "v10_closed.db"
DB_TICKS = DATA_DIR / "v10_ticks_m1.db"

# Timeframes supportés (secondes)
TIMEFRAMES = {
    "m1": 60,
    "m5": 300,
    "m15": 900,
    "m30": 1800,
    "h1": 3600,
    "h4": 14400,
    "d1": 86400,
    "w1": 604800,
}

TF_ORDER = ["m1", "m5", "m15", "m30", "h1", "h4", "d1", "w1"]

# 8 devises Fatman
CURRENCIES = ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]

FATMAN_VERSION = "v2.0.0"
FATMAN_PARAMS = {
    "ema_fast": 8,
    "ema_slow": 34,
    "atr_period": 14,
    "percentile_window": 50,
    "velocity_smooth": 5,
    "warmup_min_bars": 600,
    "neutral_force": 50.0,
    "force_range": [0, 100],
}

# ──────────────────────────────────────────────────────────────────────────────
# SCHÉMAS COMMUNS
# ──────────────────────────────────────────────────────────────────────────────

def build_forces_columns(prefix: str = "f_") -> str:
    """Génère les colonnes des 8 forces devises."""
    return ", ".join([f"{prefix}{c} REAL" for c in CURRENCIES])

def build_common_columns(include_ohlcv: bool = True) -> str:
    """Colonnes communes à toutes les tables forces."""
    cols = [
        "symbol TEXT NOT NULL DEFAULT 'GBPUSD'",
        "bar_time INTEGER NOT NULL",           # epoch UTC (normalisé)
        "bar_close_time INTEGER NOT NULL",     # epoch UTC
        "bar_time_utc INTEGER",
        "bar_time_broker INTEGER NOT NULL",    # epoch broker wall-clock (audit)
        "broker_tz TEXT DEFAULT 'UTC+3'",
        "dst_active BOOLEAN DEFAULT 1",
        "is_forming BOOLEAN NOT NULL DEFAULT 0",  # 0=closed, 1=forming
    ]
    if include_ohlcv:
        cols.extend([
            "open REAL", "high REAL", "low REAL", "close REAL",
            "tick_volume INTEGER", "spread_points INTEGER",
        ])
    cols.append(build_forces_columns("f_"))  # f_usd, f_eur, ...
    # Fatman enrichi
    cols.extend([
        "fatman_gap REAL",
        "fatman_sigma REAL",
        "fatman_regime TEXT",           # TREND_UP, TREND_DOWN, RANGE, CHOP
        "context_score REAL",
        "signal_id INTEGER DEFAULT 0",  # 0=none, 1-4=Bible
        "signal_conf REAL",
        "warmup_ok BOOLEAN DEFAULT 0",
        "warmup_pct REAL DEFAULT 0.0",
        "gap_flag BOOLEAN DEFAULT 0",
        "gap_type TEXT",                # SESSION, WEEKEND, NEWS, RECOVERY
        "event_tag TEXT",               # NFP, CPI, FOMC, etc.
        "fatman_version TEXT DEFAULT 'v2.0.0'",
        "fatman_params TEXT",           # JSON des params
        "capture_latency_ms INTEGER",
        "source_hash TEXT",             # hash OHLCV pour idempotence
        "created_at TEXT DEFAULT (datetime('now'))",
    ])
    return ",\n    ".join(cols)


def get_table_schema(table_name: str, include_ohlcv: bool = True) -> str:
    """Schéma complet pour une table forces (forming ou closed)."""
    pk = "PRIMARY KEY (symbol, bar_time)"  # WITHOUT ROWID implicite
    return f"""
CREATE TABLE IF NOT EXISTS {table_name} (
    {build_common_columns(include_ohlcv)},
    {pk}
) WITHOUT ROWID;
"""


# ──────────────────────────────────────────────────────────────────────────────
# CRÉATION DB FORMING (hot path)
# ──────────────────────────────────────────────────────────────────────────────

def create_forming_db(path=None):
    """Crée v10_forming.db avec 8 tables (une par TF)."""
    print(f"📦 Creating {DB_FORMING}...")
    conn = sqlite3.connect(path or DB_FORMING)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA mmap_size=268435456;")  # 256 MB mmap
    
    for tf in TF_ORDER:
        table = f"forming_{tf}"
        sql = get_table_schema(table, include_ohlcv=True)
        conn.execute(sql)
        if "bar_time_utc" not in {col[1] for col in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN bar_time_utc INTEGER")
        # Index pour scan temporel descendant (Cortex Live)
        conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_time_desc ON {table}(bar_time DESC);")
        # Index pour gaps
        conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_gap ON {table}(gap_flag, gap_type) WHERE gap_flag=1;")
        # Index warmup
        conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_warmup ON {table}(warmup_ok) WHERE warmup_ok=0;")
    
    # Table metadata globale
    conn.execute("""
    CREATE TABLE IF NOT EXISTS meta (
        key TEXT PRIMARY KEY,
        value TEXT,
        updated_at TEXT DEFAULT (datetime('now'))
    );
    """)
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('fatman_version', ?)", (FATMAN_VERSION,))
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('fatman_params', ?)", (json.dumps(FATMAN_PARAMS),))
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', '1.0')")
    conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('created_at', datetime('now'))")
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('pair', 'GBPUSD')")
    
    conn.commit()
    conn.close()
    print(f"✅ {DB_FORMING} created with {len(TF_ORDER)} tables")


# ──────────────────────────────────────────────────────────────────────────────
# CRÉATION DB CLOSED (cold path, partitions mensuelles)
# ──────────────────────────────────────────────────────────────────────────────

def create_closed_db(path=None):
    """Crée v10_closed.db avec tables partitionnées par mois."""
    print(f"📦 Creating {DB_CLOSED}...")
    conn = sqlite3.connect(path or DB_CLOSED)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    
    # Tables de base (template) - seront partitionnées par mois via vues
    for tf in TF_ORDER:
        table = f"closed_{tf}"
        sql = get_table_schema(table, include_ohlcv=True)
        conn.execute(sql)
        if "bar_time_utc" not in {col[1] for col in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN bar_time_utc INTEGER")
        conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_time_desc ON {table}(bar_time DESC);")
        conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_gap ON {table}(gap_flag, gap_type) WHERE gap_flag=1;")
    
    # Table de partitionnement (une entrée par partition mensuelle créée)
    conn.execute("""
    CREATE TABLE IF NOT EXISTS partitions (
        table_name TEXT NOT NULL,
        partition_month TEXT NOT NULL,  -- '2026-11'
        partition_table TEXT NOT NULL,  -- 'closed_m15_2026_11'
        row_count INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now')),
        PRIMARY KEY (table_name, partition_month)
    );
    """)
    
    for tf in TF_ORDER:
        table = f"closed_{tf}"
        for start, in conn.execute(f"SELECT min(bar_time) FROM {table} GROUP BY strftime('%Y-%m',bar_time,'unixepoch')").fetchall():
            ensure_partition(conn, table, start)
        
    # Meta
    conn.execute("""
    CREATE TABLE IF NOT EXISTS meta (
        key TEXT PRIMARY KEY,
        value TEXT,
        updated_at TEXT DEFAULT (datetime('now'))
    );
    """)
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('fatman_version', ?)", (FATMAN_VERSION,))
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('fatman_params', ?)", (json.dumps(FATMAN_PARAMS),))
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', '1.0')")
    conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('created_at', datetime('now'))")
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('pair', 'GBPUSD')")
    
    conn.commit()
    conn.close()
    print(f"✅ {DB_CLOSED} created with {len(TF_ORDER)} tables + partitioning support")


# ──────────────────────────────────────────────────────────────────────────────
# CRÉATION DB TICKS_M1 (scalping, partition jour, compression)
# ──────────────────────────────────────────────────────────────────────────────

def create_ticks_db(path=None):
    """Crée v10_ticks_m1.db avec tables partitionnées par jour + TTL 7j."""
    print(f"📦 Creating {DB_TICKS}...")
    conn = sqlite3.connect(path or DB_TICKS)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    
    # Table template pour ticks M1 (partitionnée par jour)
    # Colonnes : timestamp_ms (PK), bid, ask, mid, spread_pts, 8 forces, 8 velocities, nb_ticks_window
    forces_cols = ", ".join([f"f_{c} REAL" for c in CURRENCIES])
    vel_cols = ", ".join([f"v_{c} REAL" for c in CURRENCIES])
    
    tick_schema = f"""
    CREATE TABLE IF NOT EXISTS {{table}} (
        tick_time_ms INTEGER NOT NULL,      -- epoch ms UTC
        tick_sequence INTEGER NOT NULL DEFAULT 0,
        bid REAL, ask REAL, mid REAL,
        spread_points INTEGER,
        {forces_cols},
        {vel_cols},
        nb_ticks_window INTEGER,
        fatman_version TEXT DEFAULT 'v2.0.0',
        created_at TEXT DEFAULT (datetime('now')),
        PRIMARY KEY (tick_time_ms, tick_sequence)
    ) WITHOUT ROWID;
    """
    
    def _migrate_ticks(conn, schema):
        """Create or migrate ticks template table."""
        conn.execute(schema.format(table="ticks_m1_template"))
    
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        _migrate_ticks(conn, tick_schema)

    # Table de tracking des partitions jour
    conn.execute("""
    CREATE TABLE IF NOT EXISTS daily_partitions (
        partition_date TEXT NOT NULL,        -- '2026-11-27'
        table_name TEXT NOT NULL,            -- 'ticks_m1_20261127'
        row_count INTEGER DEFAULT 0,
        size_bytes INTEGER DEFAULT 0,
        compressed BOOLEAN DEFAULT 0,
        ttl_expires_at TEXT,                 -- date + 7 jours
        created_at TEXT DEFAULT (datetime('now')),
        PRIMARY KEY (partition_date)
    );
    """)
    
    for start, in conn.execute("SELECT min(tick_time_ms) FROM ticks_m1_template GROUP BY strftime('%Y-%m-%d',tick_time_ms/1000,'unixepoch')").fetchall():
        ensure_partition(conn, "ticks_m1_template", start)

    # Index pour nettoyage TTL
    conn.execute("CREATE INDEX IF NOT EXISTS idx_daily_partitions_ttl ON daily_partitions(ttl_expires_at);")
    
    # Meta
    conn.execute("""
    CREATE TABLE IF NOT EXISTS meta (
        key TEXT PRIMARY KEY,
        value TEXT,
        updated_at TEXT DEFAULT (datetime('now'))
    );
    """)
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('fatman_version', ?)", (FATMAN_VERSION,))
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('fatman_params', ?)", (json.dumps(FATMAN_PARAMS),))
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', '1.0')")
    conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('created_at', datetime('now'))")
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('pair', 'GBPUSD')")
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ttl_days', '7')")
    
    conn.commit()
    conn.close()
    print(f"✅ {DB_TICKS} created with template + daily partitioning + TTL 7j")


# ──────────────────────────────────────────────────────────────────────────────
# VÉRIFICATION
# ──────────────────────────────────────────────────────────────────────────────

def verify_databases():
    """Vérifie que les 3 DBs sont créées correctement."""
    print("\n🔍 Vérification des DBs...")
    
    for db_path, name in [(DB_FORMING, "FORMING"), (DB_CLOSED, "CLOSED"), (DB_TICKS, "TICKS_M1")]:
        if not db_path.exists():
            print(f"❌ {name}: {db_path} NOT FOUND")
            continue
        
        size_mb = db_path.stat().st_size / 1024 / 1024
        conn = sqlite3.connect(db_path)
        c = conn.cursor()
        
        # Liste tables
        c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
        tables = [row[0] for row in c.fetchall()]
        
        print(f"✅ {name}: {size_mb:.2f} MB | {len(tables)} tables: {', '.join(tables)}")
        
        # Vérifier meta
        c.execute("SELECT key, value FROM meta;")
        for k, v in c.fetchall():
            print(f"   meta.{k} = {v[:80]}")
        
        conn.close()


# ──────────────────────────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────────────────────────

def main():
    print("=" * 70)
    print("V10 DATABASE INITIALIZATION — GBPUSD Single Pair Architecture")
    print("=" * 70)
    print(f"Root: {V10_ROOT}")
    print(f"Data: {DATA_DIR}")
    print(f"Fatman: {FATMAN_VERSION} | Params: {FATMAN_PARAMS}")
    print()
    
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # Créer les 3 DBs
    create_forming_db()
    create_closed_db()
    create_ticks_db()
    
    # Vérifier
    verify_databases()
    
    print("\n" + "=" * 70)
    print("✅ V10 DATABASES READY — Next: Fatman Engine + Bridge")
    print("=" * 70)


if __name__ == "__main__":
    main()