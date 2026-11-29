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
from pathlib import Path
from datetime import datetime, timezone, timedelta
from collections import defaultdict

# ──────────────────────────────────────────────────────────────────────────────
# CONFIG
# ──────────────────────────────────────────────────────────────────────────────

V9_DB_PATH = r"D:\\Projet\\V9\\data\\v9_forces.db"
V10_CLOSED_DB = r"D:\\Projet\\V10\\data\\v10_closed.db"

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
    print(f"📖 Reading V9 DB: {V9_DB_PATH}")
    
    conn = sqlite3.connect(V9_DB_PATH)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    
    c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='forces_snapshots'")
    if not c.fetchone():
        raise RuntimeError("Table forces_snapshots not found in V9 DB")
    
    print("  Querying GBPUSD snapshots...")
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
    print(f"  Total rows: {len(rows)}")
    
    by_tf = defaultdict(list)
    for row in rows:
        tf = row["timeframe"].lower()
        if tf in TF_ORDER:
            by_tf[tf].append(dict(row))
    
    conn.close()
    
    print("\n🔄 Deduplicating...")
    deduped = {}
    for tf in TF_ORDER:
        rows_tf = by_tf.get(tf, [])
        if not rows_tf:
            print(f"  {tf}: 0 rows")
            deduped[tf] = []
            continue
        
        last_by_bar = {}
        for row in rows_tf:
            bt = row["bar_time"]
            if bt not in last_by_bar or row["timestamp"] > last_by_bar[bt]["timestamp"]:
                last_by_bar[bt] = row
        
        sorted_rows = sorted(last_by_bar.values(), key=lambda x: x["bar_time"])
        deduped[tf] = sorted_rows
        print(f"  {tf}: {len(rows_tf)} → {len(sorted_rows)} (dedup)")
    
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
    print(f"\n💾 Writing to V10 closed DB: {V10_CLOSED_DB}")
    
    conn = sqlite3.connect(V10_CLOSED_DB)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    
    TF_SECONDS = {
        "m1": 60, "m5": 300, "m15": 900, "m30": 1800,
        "h1": 3600, "h4": 14400, "d1": 86400, "w1": 604800,
    }
    
    total_written = 0
    
    for tf in TF_ORDER:
        rows = deduped.get(tf, [])
        if not rows:
            print(f"  {tf}: 0 rows (skipped)")
            continue
        
        rows = detect_gaps(rows, TF_SECONDS[tf])
        rows = add_warmup_info(rows, TF_SECONDS[tf])
        
        table = f"closed_{tf}"
        
        forces_cols = [f"f_{ccy}" for ccy in CURRENCIES]
        
        cols = [
            "symbol", "bar_time", "bar_close_time", "bar_time_broker",
            "broker_tz", "dst_active", "is_forming",
            "open", "high", "low", "close", "tick_volume", "spread_points",
            *forces_cols,
            "fatman_gap", "fatman_sigma", "fatman_regime", "context_score",
            "signal_id", "signal_conf",
            "warmup_ok", "warmup_pct",
            "gap_flag", "gap_type", "event_tag",
            "fatman_version", "fatman_params",
            "capture_latency_ms", "source_hash",
            "bar_time_utc",
        ]
        
        placeholders = ", ".join(["?"] * len(cols))
        sql = f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({placeholders})"
        
        month_counts = defaultdict(int)
        
        batch = []
        for idx, row in enumerate(rows):
            bar_time = row["bar_time"]
            dt = datetime.fromtimestamp(bar_time, tz=timezone.utc)
            month_key = dt.strftime("%Y-%m")
            month_counts[month_key] += 1
            
            bar_close_time_raw = row.get("bar_close_time")
            
            # Handle None, 0, or missing - fallback to bar_time + TF duration
            if bar_close_time_raw is None or bar_close_time_raw == 0:
                bar_close_time_val = bar_time + TF_SECONDS[tf]
            else:
                bar_close_time_val = bar_close_time_raw
            
            vals = [
                "GBPUSD",
                bar_time,                                        # bar_time
                bar_close_time_val,                              # bar_close_time
                row.get("bar_time_broker", bar_time),           # bar_time_broker
                "UTC+3", 1, 0,
                row.get("open", 0.0),
                row.get("high", 0.0),
                row.get("low", 0.0),
                row.get("close", 0.0),
                row.get("tick_volume", 0),
                row.get("spread_points", 0),
            ]
            
            for ccy in CURRENCIES:
                force_val = row.get(f"force_{ccy}", 50.0)
                vals.append(force_val)
            
            vals.extend([
                0.0, 0.0, "unknown", 50.0, 0, 0.0,
                1 if row.get("warmup_ok", False) else 0,
                row.get("warmup_pct", 0.0),
                1 if row.get("gap_flag", False) else 0,
                row.get("gap_type", "none"),
                row.get("event_tag", ""),
                FATMAN_VERSION,
                json.dumps(FATMAN_PARAMS),
                0, "",
                bar_time,  # bar_time_utc
            ])
            
            if tf == "m1" and idx == 0:
                print(f"DEBUG m1: len(vals) = {len(vals)}", flush=True)
                print(f"DEBUG m1: vals[2] = {vals[2]} (bar_close_time)", flush=True)
                print(f"DEBUG m1: vals[3] = {vals[3]} (bar_time_broker)", flush=True)
                print(f"DEBUG m1: vals[13] = {vals[13]} (should be f_usd)", flush=True)
            
            batch.append(vals)
            
            if len(batch) >= 1000:
                conn.executemany(sql, batch)
                conn.commit()
                total_written += len(batch)
                batch = []
        
        if batch:
            conn.executemany(sql, batch)
            conn.commit()
            total_written += len(batch)
        
        for month, count in month_counts.items():
            partition_table = f"closed_{tf}_{month.replace('-', '_')}"
            conn.execute("""
                INSERT OR REPLACE INTO partitions (table_name, partition_month, partition_table, row_count)
                VALUES (?, ?, ?, ?)
            """, (f"closed_{tf}", month, partition_table, count))
        
        print(f"  {tf}: {len(rows)} bars written ({total_written} total)")
    
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('last_backfill', datetime('now'))")
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('fatman_version', ?)", (FATMAN_VERSION,))
    conn.commit()
    conn.close()
    
    print(f"\n✅ Backfill complete: {total_written} total bars written")
    return total_written


# ──────────────────────────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────────────────────────

def main():
    print("=" * 70)
    print("V10 BACKFILL V9 → V10 (GBPUSD Only, Deduplicated)")
    print("=" * 70)
    
    if not Path(V9_DB_PATH).exists():
        print(f"❌ V9 DB not found: {V9_DB_PATH}")
        return 1
    
    if not Path(V10_CLOSED_DB).exists():
        print(f"❌ V10 closed DB not found: {V10_CLOSED_DB}")
        print("   Run v10_init_dbs.py first")
        return 1
    
    deduped = deduplicate_v9_gbpusd()
    total = write_to_v10_closed(deduped)
    
    print("\n" + "=" * 70)
    print(f"✅ BACKFILL COMPLETE — {total} bars written to V10 closed DB")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    exit(main())