#!/usr/bin/env python3
"""
PowerFlow V10 — Health Check
Verifies bridge, databases, ZeroMQ, EA files for production readiness.
"""
from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.v10.v10_db_lens import cold_snapshot

# Configuration
BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 31685
ZMQ_PORT = 5555
DB_FORMING = "data/v10_forming.db"
DB_CLOSED = "data/v10_closed.db"
DB_TICKS = "data/v10_ticks_m1.db"
EA_SOURCE = "ea/V10_EA.mq4"
EA_COMPILED = "ea/V10_EA.ex4"

TIMEFRAMES = ["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1"]
# Minutes since the latest bar's opening time: green limit, then red limit.
FRESHNESS_LIMITS_MIN = {
    "M1": (10, 60),
    "M5": (15, 60),
    "M15": (30, 90),
    "M30": (60, 120),
    "H1": (120, 180),
    "H4": (480, 720),
    "D1": (5760, 7200),  # Allow the normal weekend gap.
    "W1": (20160, 30240),
}
SYMBOL = "GBPUSD"


def check_port(host: str, port: int, name: str) -> tuple[bool, str]:
    """Test TCP connection to a port."""
    try:
        s = socket.socket()
        s.settimeout(2)
        result = s.connect_ex((host, port))
        s.close()
        if result == 0:
            return True, f"✅ {name}: OPEN on {host}:{port}"
        else:
            return False, f"❌ {name}: CLOSED on {host}:{port}"
    except Exception as e:
        return False, f"❌ {name}: ERROR - {e}"


def check_zmq(require_live: bool = False) -> tuple[bool, str]:
    """Test ZeroMQ connection."""
    # First check if TCP port is open
    port_ok, port_msg = check_port(BRIDGE_HOST, ZMQ_PORT, "ZeroMQ TCP")
    if not port_ok:
        return False, f"❌ ZeroMQ: CLOSED on {BRIDGE_HOST}:{ZMQ_PORT}"

    try:
        import zmq
        ctx = zmq.Context()
        sub = ctx.socket(zmq.SUB)
        sub.setsockopt_string(zmq.SUBSCRIBE, "")
        sub.connect(f"tcp://{BRIDGE_HOST}:{ZMQ_PORT}")
        sub.setsockopt(zmq.RCVTIMEO, 3000)
        try:
            topic, msg = sub.recv_multipart()  # Let RCVTIMEO=3000 handle timeout
            sub.close()
            ctx.term()
            return True, f"✅ ZeroMQ: CONNECTED | Topic: {topic.decode()}"
        except zmq.Again:
            sub.close()
            ctx.term()
            if require_live:
                return False, "❌ ZeroMQ: PORT OPEN but NO MESSAGES received in 3s (require-live=True)"
            return True, "⚠️ ZeroMQ: PORT OPEN, NO MESSAGES YET (silence non prouve live)"
        except Exception as e:
            sub.close()
            ctx.term()
            return False, f"❌ ZeroMQ: ERROR - {e}"
    except ImportError:
        return False, "❌ ZeroMQ: pyzmq not installed"
    except Exception as e:
        return False, f"❌ ZeroMQ: ERROR - {e}"


def check_db(db_path: str, db_name: str) -> tuple[bool, str]:
    """Inspect a temporary consistent copy, never the active SQLite file."""
    if not os.path.exists(db_path):
        return False, f"❌ {db_name}: NOT FOUND at {db_path}"
    try:
        with cold_snapshot(db_path) as snapshot:
            return _check_db_snapshot(str(snapshot), db_name)
    except Exception as exc:
        return False, f"❌ {db_name}: ERROR - {exc}"


def _check_db_snapshot(db_path: str, db_name: str) -> tuple[bool, str]:
    """Check database exists, size, tables, freshness. Read-only mode with PRAGMA query_only=ON."""
    try:
        if not os.path.exists(db_path):
            return False, f"❌ {db_name}: NOT FOUND at {db_path}"

        size_mb = os.path.getsize(db_path) / (1024 * 1024)

        # Read-only URI + PRAGMA query_only=ON (Windows compatible)
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
        conn.execute("PRAGMA query_only = ON")
        conn.row_factory = sqlite3.Row

        # Get tables
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()
        table_names = [t[0] for t in tables]

        results = [f"✅ {db_name}: {size_mb:.1f} MB | {len(tables)} tables"]

        # Special handling for ticks DB
        degraded = False
        if "ticks" in db_name:
            # Check ticks_m1_template table
            if "ticks_m1_template" in table_names:
                count = conn.execute("SELECT COUNT(*) FROM ticks_m1_template").fetchone()[0]
                last_row = conn.execute("SELECT MAX(tick_time_ms) as max_time FROM ticks_m1_template").fetchone()
                if last_row and last_row[0]:
                    last_ts = int(last_row[0]) / 1000.0
                    last_dt = datetime.fromtimestamp(last_ts, tz=timezone.utc).strftime("%H:%M:%S UTC")
                    lag_min = (time.time() - last_ts) / 60
                    if lag_min < 10:
                        status = "🟢"
                    elif lag_min < 60:
                        status = "🟡"
                        degraded = True
                    else:
                        status = "🔴"
                        degraded = True
                    results.append(f"    {status} ticks_m1_template: {count} ticks | last: {last_dt} (lag: {lag_min:.0f} min)")
                else:
                    results.append(f"    ⚪ ticks_m1_template: {count} ticks | no data")
                    degraded = True
            else:
                results.append(f"    ❌ ticks_m1_template: TABLE NOT FOUND")
                conn.close()
                return False, "\n".join(results)
        else:
            # Check each timeframe table for forming/closed DBs
            for tf in TIMEFRAMES:
                table = f"{db_name.split('.')[0].replace('v10_', '')}_{tf.lower()}"
                if table not in table_names:
                    results.append(f"    ❌ {tf}: table not found")
                    conn.close()
                    return False, "\n".join(results)
                try:
                    count = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE symbol=?", (SYMBOL,)).fetchone()[0]
                    last_row = conn.execute(
                        f"SELECT MAX(bar_time) as max_time FROM {table} WHERE symbol=?", (SYMBOL,)
                    ).fetchone()
                    if last_row and last_row[0]:
                        last_ts = int(last_row[0])
                        last_dt = datetime.fromtimestamp(last_ts, tz=timezone.utc).strftime("%H:%M:%S UTC")
                        lag_min = (time.time() - last_ts) / 60
                        green_limit, red_limit = FRESHNESS_LIMITS_MIN[tf]
                        if lag_min < green_limit:
                            status = "🟢"
                        elif lag_min < red_limit:
                            status = "🟡"
                            degraded = True
                        else:
                            status = "🔴"
                            degraded = True
                        results.append(f"    {status} {tf}: {count} bars | last: {last_dt} (lag: {lag_min:.0f} min)")
                    else:
                        results.append(f"    ⚪ {tf}: {count} bars | no data")
                        degraded = True
                except sqlite3.OperationalError:
                    results.append(f"    ⚪ {tf}: table not found")
                    conn.close()
                    return False, "\n".join(results)

        conn.close()
        if degraded:
            return False, "\n".join(results)
        return True, "\n".join(results)

    except Exception as e:
        return False, f"❌ {db_name}: ERROR - {e}"


def check_ea_files() -> tuple[bool, str]:
    """Check EA source and compiled files exist."""
    results = []

    if os.path.exists(EA_SOURCE):
        size = os.path.getsize(EA_SOURCE)
        results.append(f"✅ V10_EA.mq4: FOUND ({size:,} bytes)")
    else:
        results.append(f"❌ V10_EA.mq4: NOT FOUND at {EA_SOURCE}")

    if os.path.exists(EA_COMPILED):
        size = os.path.getsize(EA_COMPILED)
        results.append(f"✅ V10_EA.ex4: COMPILED ({size:,} bytes)")
    else:
        results.append(f"❌ V10_EA.ex4: NOT FOUND at {EA_COMPILED}")

    return all("✅" in r for r in results), "\n".join(results)


def check_bridge_stats() -> str:
    """Try to get bridge stats from log or process."""
    # This is a placeholder - bridge stats are in its log output
    return "ℹ️  Bridge stats: check bridge terminal output (STATS line every 60s)"


def main():
    import argparse
    parser = argparse.ArgumentParser(description="PowerFlow V10 Health Check")
    parser.add_argument("--require-live", action="store_true",
                       help="Require live ZeroMQ messages (fail if silent)")
    args = parser.parse_args()

    print("\n" + "=" * 70)
    print("  PowerFlow V10 — HEALTH CHECK")
    print(f"  {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}")
    print("=" * 70)

    all_ok = True

    # 1. Bridge TCP Port
    print("\n🔌 CONNECTIVITY")
    ok, msg = check_port(BRIDGE_HOST, BRIDGE_PORT, "Bridge TCP")
    bridge_ok = ok
    print(msg)
    all_ok &= ok

    # 2. ZeroMQ
    ok, msg = check_zmq(require_live=args.require_live)
    print(msg)
    all_ok &= ok

    # 3. Databases
    print("\n💾 DATABASES")
    db_ok = True
    for db_path, db_name in [
        (DB_FORMING, "v10_forming.db (hot)"),
        (DB_CLOSED, "v10_closed.db (cold)"),
        (DB_TICKS, "v10_ticks_m1.db (scalping)"),
    ]:
        ok, msg = check_db(db_path, db_name)
        print(msg)
        all_ok &= ok
        db_ok &= ok
    if bridge_ok and not db_ok:
        print("❌ Décalage disque/processus : bridge actif, données SQLite absentes ou périmées")

    # 4. EA Files
    print("\n📄 EA FILES")
    ok, msg = check_ea_files()
    print(msg)
    all_ok &= ok

    # 5. Bridge Stats Info
    print("\n📊 BRIDGE STATS")
    print(check_bridge_stats())

    # Summary
    print("\n" + "=" * 70)
    if all_ok:
        print("  ✅ ALL CHECKS PASSED — V10 READY FOR DEPLOYMENT")
    else:
        print("  ❌ SOME CHECKS FAILED — REVIEW ABOVE")
    print("=" * 70 + "\n")

    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
