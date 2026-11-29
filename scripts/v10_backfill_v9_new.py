#!/usr/bin/env python3
"""
v10_backfill_v9.py — Backfill V9 → V10 (GBPUSD only, dédupliqué)
- Lit la DB V9 live (D:\Projet\V9\data\v9_forces.db)
- Extrait GBPUSD sur 8 TFs (M1, M5, M15, M30, H1, H4, D1, W1)
- Déduplique : garde le DERNIER snapshot par (symbol, timeframe, bar_time)
- Écrit dans v10_closed.db (partitions mensuelles)
- Annote gaps, warmup, version Fatman
"""

import sqlite3
import json
import os
import sys
from pathlib import Path
from datetime import datetime, timezone, timedelta
from collections import defaultdict

# ──────────────────────────────────────────────────────────────────────────────
# CONFIG
# ──────────────────────────────────────────────────────────────────────────────

V9_DB_PATH = r"D:\Projet\V9\data\v9_forces.db"
V10_CLOSED_DB = r"D:\Projet\V10\data\v10_closed.db"

CURRENCIES = ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]
TF_ORDER = ["m1", "m5", "m15", "m30", "h1", "h4", "d1", "w1"]

FATMAN_VERSION = "v2.0.0"
FATMAN_PARAMS = {
    "ema_fast": 8, "ema_slow": 34, "atr_period": 14,
    "percentile_window": 50, "velocity_smooth": 5,
    "warmup_min_bars": 600, "neutral_force": 50.0,
    "force_range": [0.0, 100.0],
}

# ──────────────────────────────────────────────────────────────────────────────
# DÉDUPLICATION V9
# ──────────────────────────────────────────────────────────────────────────────

def deduplicate_v9_gbpusd():
    """Extrait GBPUSD de V9, déduplique par bar_time, retourne dict par TF."""
    print(f"📖 Reading V9 DB: {V9_DB_PATH}", flush=True)
    
    conn = sqlite3.connect(V9_DB_PATH)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    
    c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='forces_snapshots'")
    if not c.fetchone():
        raise RuntimeError("Table forces_snapshots not found in V9 DB")
    
    print("  Querying GBPUSD snapshots...", flush=True)
    c.execute("""
        SELECT 
            symbol, timeframe, timestamp, bar_time, bar_close_time,
            server_time, capture_time, shift, is_closed_bar,
            open, high, low, close, tick_volume, spread_points, spread_price,
            bid, ask, mid,
            force_usd, force_eur, force_gbp, force_jpy,
            force_cad, force_chf, force_aud, force_nzd,
            direction, vitesse, croisement_detecte, croisement_partenaire,
            croisement_direction, recroisement_detecte, recroisement_contexte,
            rejet_repulsion_detecte, rejet_intensite,
            compression_extension_etat, compression_extension_intensite,
            stale, age_ms, stale_threshold_ms, created_at,
            source, snapshot_id, schema_version
        FROM forces_snapshots
        WHERE symbol = 'GBPUSD'
        ORDER BY timeframe, bar_time, timestamp
    """)
    
    rows = c.fetchall()
    print(f"  Total rows: {len(rows)}", flush=True)
    
    by_tf = defaultdict(list)
    for row in rows:
        tf = row["timeframe"].lower()
        if tf in TF_ORDER:
            by_tf[tf].append(dict(row))
    
    conn.close()
    
    print("\n🔄 Deduplicating...", flush=True)
    deduped = {}
    for tf in TF_ORDER:
        rows_tf = by_tf.get(tf, [])
        if not rows_tf:
            print(f"  {tf}: 0 rows", flush=True)
            deduped[tf] = []
            continue
        
        last_by_bar = {}
        for row in rows_tf:
            bt = row["bar_time"]
            if bt not in last_by_bar or row["timestamp"] > last_by_bar[bt]["timestamp"]:
                last_by_bar[bt] = row
        
        sorted_rows = sorted(last_by_bar.values(), key=lambda x: x["bar_time"])
        deduped[tf] = sorted_rows
        print(f"  {tf}: {len(rows_tf)} → {len(sorted_rows)} (dedup)", flush=True)
    
    return deduped


# ──────────────────────────────────────────────────────────────────────────────
# DÉTECTION GAPS
# ──────────────────────────────────────────────────────────────────────────────

def detect_gaps(rows: list, tf_seconds: int) -> list:
    if not rows:
        return rows
    
    GAP_TYPES = {
        "SESSION": "session_open",
        "WEEKEND": "weekend_gap",
        "NEWS": "news_event",
        "RECOVERY": "recovery_after_crash",
        "NONE": "none",
    }
    
    result = []
    last_bar_time = None
    spread_median = 1.0
    crash_recovery_mode = False
    bars_since_crash = 0
    
    for row in rows:
        gap_flag = False
        gap_type = GAP_TYPES["NONE"]
        event_tag = ""
        bt = row["bar_time"]
        
        spread = row.get("spread_points", 0) * 0.00001
        
        if last_bar_time is not None:
            time_diff = bt - last_bar_time
            expected = tf_seconds
            
            if time_diff > expected * 2 and time_diff < 3600 * 12:
                gap_flag = True
                gap_type = GAP_TYPES["SESSION"]
                event_tag = "SESSION_OPEN"
            
            elif time_diff > 3600 * 12:
                gap_flag = True
                gap_type = GAP_TYPES["WEEKEND"]
                event_tag = "WEEKEND_GAP"
                crash_recovery_mode = True
                bars_since_crash = 0
            
            elif spread > spread_median * 3 and row.get("tick_volume", 0) > 0:
                gap_flag = True
                gap_type = GAP_TYPES["NEWS"]
                hour = datetime.fromtimestamp(bt, tz=timezone.utc).hour
                if hour == 12:
                    event_tag = "US_MORNING_NEWS"
                elif hour == 13:
                    event_tag = "US_FOMC_SPEECH"
                elif hour == 14:
                    event_tag = "US_DATA"
                elif hour in [7, 8, 9]:
                    event_tag = "EU_NEWS"
                elif hour in [23, 0, 1]:
                    event_tag = "ASIA_NEWS"
                else:
                    event_tag = "NEWS_UNKNOWN"
            
            if crash_recovery_mode:
                bars_since_crash += 1
                if bars_since_crash <= 3:
                    gap_flag = True
                    gap_type = GAP_TYPES["RECOVERY"]
                    event_tag = "RECOVERY"
                else:
                    crash_recovery_mode = False
        
        if spread > 0:
            if spread_median == 0:
                spread_median = spread
            else:
                spread_median = 0.99 * spread_median + 0.01 * spread
        
        last_bar_time = bt
        
        row["gap_flag"] = gap_flag
        row["gap_type"] = gap_type
        row["event_tag"] = event_tag
        result.append(row)
    
    return result


# ──────────────────────────────────────────────────────────────────────────────
# WARMUP TRACKING
# ──────────────────────────────────────────────────────────────────────────────

def add_warmup_info(rows: list, tf_seconds: int) -> list:
    WARMUP_MIN = 600
    
    if not rows:
        return rows
    
    result = []
    for i, row in enumerate(rows):
        warmup_pct = min(1.0, (i + 1) / WARMUP_MIN)
        warmup_ok = (i + 1) >= WARMUP_MIN
        
        row["warmup_ok"] = warmup_ok
        row["warmup_pct"] = warmup_pct
        result.append(row)
    
    return result


# ──────────────────────────────────────────────────────────────────────────────
# ÉCRITURE V10 CLOSED DB
# ──────────────────────────────────────────────────────────────────────────────

def write_to_v10_closed(deduped: dict):
    print(f"\n💾 Writing to V10 closed DB: {V10_CLOSED_DB}", flush=True)
    print(f"DEBUG: deduped keys = {list(deduped.keys())}", flush=True)
    for tf in deduped:
        print(f"DEBUG: {tf} has {len(deduped[tf])} rows", flush=True)
    
    conn = sqlite3.connect(V10_CLOSED_DB)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    
    TF_SECONDS = {
        "m1": 60, "m5": 300, "m15": 900, "m30": 1800,
 
