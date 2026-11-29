CREATE TABLE daily_partitions (
        partition_date TEXT NOT NULL,        -- '2026-11-27'
        table_name TEXT NOT NULL,            -- 'ticks_m1_20261127'
        row_count INTEGER DEFAULT 0,
        size_bytes INTEGER DEFAULT 0,
        compressed BOOLEAN DEFAULT 0,
        ttl_expires_at TEXT,                 -- date + 7 jours
        created_at TEXT DEFAULT (datetime('now')),
        PRIMARY KEY (partition_date)
    );
CREATE TABLE meta (
        key TEXT PRIMARY KEY,
        value TEXT,
        updated_at TEXT DEFAULT (datetime('now'))
    );
CREATE TABLE ticks_m1_template (
        tick_time_ms INTEGER NOT NULL,      -- epoch ms UTC
        bid REAL, ask REAL, mid REAL,
        spread_points INTEGER,
        f_usd REAL, f_eur REAL, f_gbp REAL, f_jpy REAL, f_cad REAL, f_chf REAL, f_aud REAL, f_nzd REAL,
        v_usd REAL, v_eur REAL, v_gbp REAL, v_jpy REAL, v_cad REAL, v_chf REAL, v_aud REAL, v_nzd REAL,
        nb_ticks_window INTEGER,
        fatman_version TEXT DEFAULT 'v2.0.0',
        created_at TEXT DEFAULT (datetime('now')),
        PRIMARY KEY (tick_time_ms)
    ) WITHOUT ROWID;
CREATE INDEX idx_daily_partitions_ttl ON daily_partitions(ttl_expires_at);