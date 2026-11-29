#!/usr/bin/env python3
"""
Tests for V10 CPU/IO optimizations (Bridge v1.1 + Cortex Live).
Verifies:
- BridgeConfig defaults: disk_queue_enabled=False, queue_flush_interval_ms=1000
- V10BridgeV11 with disk_queue_enabled=False creates no .mpk files
- DBManager.commit() skips SQLite when _dirty=False, commits after writes
- Cortex Live recv_multipart no longer uses zmq.NOBLOCK
"""

import asyncio
import json
import tempfile
import shutil
import time
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
import sqlite3


class CountingConnection:
    def __init__(self, connection):
        self.connection = connection
        self.commits = 0

    def commit(self):
        self.commits += 1
        self.connection.commit()

    def __getattr__(self, name):
        return getattr(self.connection, name)


def count_commits(db):
    connections = [CountingConnection(conn) for conn in
                   (db.conn_forming, db.conn_closed, db.conn_ticks)]
    db.conn_forming, db.conn_closed, db.conn_ticks = connections
    return connections


class TestBridgeConfigDefaults:
    """Test BridgeConfig default values for CPU/IO optimization."""

    def test_disk_queue_enabled_defaults_false(self):
        from core.v10.v10_bridge_v11 import BridgeConfig
        config = BridgeConfig()
        assert config.disk_queue_enabled is False, "disk_queue_enabled should default to False"

    def test_queue_flush_interval_ms_defaults_1000(self):
        from core.v10.v10_bridge_v11 import BridgeConfig
        config = BridgeConfig()
        assert config.queue_flush_interval_ms == 1000, "queue_flush_interval_ms should default to 1000"


class TestV10BridgeV11DiskQueueDisabled:
    """Test that V10BridgeV11 with disk_queue_enabled=False creates no .mpk files."""

    def test_no_mpk_files_created_when_disk_queue_disabled(self):
        from core.v10.v10_bridge_v11 import BridgeConfig, V10BridgeV11
        
        tmpdir = tempfile.mkdtemp()
        try:
            queue_dir = Path(tmpdir) / "bridge_queue"
            
            config = BridgeConfig()
            config.disk_queue_enabled = False
            config.queue_dir = str(queue_dir)
            config.db_forming_path = str(Path(tmpdir) / "forming.db")
            config.db_closed_path = str(Path(tmpdir) / "closed.db")
            config.db_ticks_path = str(Path(tmpdir) / "ticks.db")
            
            TestDBManagerDirtyFlag()._create_test_dbs(tmpdir, config)
            
            bridge = V10BridgeV11(config)
            
            # Verify queue is None when disabled
            assert bridge.queue is None, "queue should be None when disk_queue_enabled=False"
            
            bar_time = int(time.time())
            message = {
                "symbol": "GBPUSD", "timeframe": "M1", "bar_time": bar_time,
                "bar_close_time": bar_time + 60, "bar_time_broker": bar_time,
                "server_time": bar_time, "capture_time": bar_time * 1000,
                "shift": 0, "is_closed_bar": False, "mode": "forming",
                "open": 1.3, "high": 1.31, "low": 1.29, "close": 1.305,
                "tick_volume": 100, "spread_points": 10,
                **{f"force_{ccy}": 50.0 for ccy in
                   ("usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd")},
            }
            asyncio.run(bridge._process_message(json.dumps(message).encode(), "test-ea"))
            assert bridge.stats["forming_written"] == 1
            
            # Check no .mpk files were created
            mpk_files = list(queue_dir.glob("*.mpk")) if queue_dir.exists() else []
            assert len(mpk_files) == 0, f"No .mpk files should be created, found: {mpk_files}"
        finally:
            # Clean up DB connections first
            if 'bridge' in locals() and bridge.db:
                bridge.db.close()
            shutil.rmtree(tmpdir, ignore_errors=True)


class TestDBManagerDirtyFlag:
    """Test DBManager._dirty flag and commit behavior."""

    def _create_test_dbs(self, tmpdir: str, config: 'BridgeConfig'):
        """Create minimal test DBs with proper schema (matching v10_init_dbs.py)."""
        currencies = ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]
        forces_cols = ", ".join([f"f_{c} REAL" for c in currencies])
        
        common_cols = f"""
            symbol TEXT NOT NULL DEFAULT 'GBPUSD',
            bar_time INTEGER NOT NULL,
            bar_close_time INTEGER NOT NULL,
            bar_time_utc INTEGER,
            bar_time_broker INTEGER NOT NULL,
            broker_tz TEXT DEFAULT 'UTC+3',
            dst_active BOOLEAN DEFAULT 1,
            is_forming BOOLEAN NOT NULL DEFAULT 0,
            open REAL, high REAL, low REAL, close REAL,
            tick_volume INTEGER, spread_points INTEGER,
            {forces_cols},
            fatman_gap REAL,
            fatman_sigma REAL,
            fatman_regime TEXT,
            context_score REAL,
            signal_id INTEGER DEFAULT 0,
            signal_conf REAL,
            warmup_ok BOOLEAN DEFAULT 0,
            warmup_pct REAL DEFAULT 0.0,
            gap_flag BOOLEAN DEFAULT 0,
            gap_type TEXT,
            event_tag TEXT,
            fatman_version TEXT DEFAULT 'v2.0.0',
            fatman_params TEXT,
            capture_latency_ms INTEGER,
            source_hash TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            PRIMARY KEY (symbol, bar_time)
        """
        
        for db_path in [config.db_forming_path, config.db_closed_path, config.db_ticks_path]:
            conn = sqlite3.connect(db_path)
            # forming tables
            for tf in ["m1", "m5", "m15", "m30", "h1", "h4", "d1", "w1"]:
                conn.execute(f"""
                    CREATE TABLE IF NOT EXISTS forming_{tf} (
                        {common_cols}
                    ) WITHOUT ROWID
                """)
                conn.execute(f"""
                    CREATE TABLE IF NOT EXISTS closed_{tf} (
                        {common_cols}
                    ) WITHOUT ROWID
                """)
            # ticks table
            tick_cols = """
                tick_time_ms INTEGER PRIMARY KEY,
                bid REAL, ask REAL, mid REAL, spread_points REAL,
                f_usd REAL, f_eur REAL, f_gbp REAL, f_jpy REAL,
                f_cad REAL, f_chf REAL, f_aud REAL, f_nzd REAL,
                v_usd REAL, v_eur REAL, v_gbp REAL, v_jpy REAL,
                v_cad REAL, v_chf REAL, v_aud REAL, v_nzd REAL,
                nb_ticks_window INTEGER, fatman_version TEXT
            """
            conn.execute(f"CREATE TABLE IF NOT EXISTS ticks_m1_template ({tick_cols})")
            conn.close()

    def test_commit_skipped_when_not_dirty(self):
        from core.v10.v10_bridge_v11 import BridgeConfig, DBManager
        
        tmpdir = tempfile.mkdtemp()
        try:
            config = BridgeConfig()
            config.db_forming_path = str(Path(tmpdir) / "forming.db")
            config.db_closed_path = str(Path(tmpdir) / "closed.db")
            config.db_ticks_path = str(Path(tmpdir) / "ticks.db")
            
            self._create_test_dbs(tmpdir, config)
            
            db = DBManager(config)
            connections = count_commits(db)
            
            # Initially not dirty
            assert db._dirty is False, "_dirty should be False initially"
            
            # Commit without dirty flag should do nothing (no exception)
            db.commit()
            assert [conn.commits for conn in connections] == [0, 0, 0]
            
            # Still not dirty
            assert db._dirty is False
            db.commit(force=True)
            assert [conn.commits for conn in connections] == [1, 1, 1]
        finally:
            if 'db' in locals():
                db.close()
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_commit_after_write_forming_sets_dirty(self):
        from core.v10.v10_bridge_v11 import BridgeConfig, DBManager
        from core.v10.v10_fatman_v21 import Bar, ForcesSnapshot, CurrencyForce, CURRENCIES
        
        tmpdir = tempfile.mkdtemp()
        try:
            config = BridgeConfig()
            config.db_forming_path = str(Path(tmpdir) / "forming.db")
            config.db_closed_path = str(Path(tmpdir) / "closed.db")
            config.db_ticks_path = str(Path(tmpdir) / "ticks.db")
            
            self._create_test_dbs(tmpdir, config)
            
            db = DBManager(config)
            connections = count_commits(db)
            
            # Create minimal snapshot and bar
            forces = {ccy: CurrencyForce(ccy, 50.0, 0, 0, 0, 0, 0, False, 0) for ccy in CURRENCIES}
            snapshot = ForcesSnapshot(
                bar_time=1234567890,
                bar_time_utc=1234567890,
                forces=forces,
                fatman_version="test",
                capture_latency_ms=1
            )
            bar = Bar(
                bar_time=1234567890,
                bar_close_time=1234567950,
                bar_time_broker=1234567890,
                open=1.3, high=1.31, low=1.29, close=1.305,
                tick_volume=100, spread_points=10,
                broker_tz="UTC+3", dst_active=True
            )
            
            # Write forming - should set _dirty = True
            db.write_forming("m1", snapshot, bar)
            assert db._dirty is True, "_dirty should be True after write_forming"
            
            # Commit should succeed and clear dirty
            db.commit()
            assert db._dirty is False, "_dirty should be False after commit"
            assert [conn.commits for conn in connections] == [1, 1, 1]
        finally:
            if 'db' in locals():
                db.close()
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_commit_after_write_closed_sets_dirty(self):
        from core.v10.v10_bridge_v11 import BridgeConfig, DBManager
        from core.v10.v10_fatman_v21 import Bar, ForcesSnapshot, CurrencyForce, CURRENCIES
        
        tmpdir = tempfile.mkdtemp()
        try:
            config = BridgeConfig()
            config.db_forming_path = str(Path(tmpdir) / "forming.db")
            config.db_closed_path = str(Path(tmpdir) / "closed.db")
            config.db_ticks_path = str(Path(tmpdir) / "ticks.db")
            
            self._create_test_dbs(tmpdir, config)
            
            db = DBManager(config)
            connections = count_commits(db)
            
            forces = {ccy: CurrencyForce(ccy, 50.0, 0, 0, 0, 0, 0, False, 0) for ccy in CURRENCIES}
            snapshot = ForcesSnapshot(
                bar_time=1234567890,
                bar_time_utc=1234567890,
                forces=forces,
                fatman_version="test",
                capture_latency_ms=1
            )
            bar = Bar(
                bar_time=1234567890,
                bar_close_time=1234567950,
                bar_time_broker=1234567890,
                open=1.3, high=1.31, low=1.29, close=1.305,
                tick_volume=100, spread_points=10,
                broker_tz="UTC+3", dst_active=True
            )
            
            db.write_closed("m1", snapshot, bar)
            assert db._dirty is True, "_dirty should be True after write_closed"
            
            db.commit()
            assert db._dirty is False
            assert [conn.commits for conn in connections] == [1, 1, 1]
        finally:
            if 'db' in locals():
                db.close()
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_commit_after_write_tick_sets_dirty(self):
        from core.v10.v10_bridge_v11 import BridgeConfig, DBManager
        
        tmpdir = tempfile.mkdtemp()
        try:
            config = BridgeConfig()
            config.db_forming_path = str(Path(tmpdir) / "forming.db")
            config.db_closed_path = str(Path(tmpdir) / "closed.db")
            config.db_ticks_path = str(Path(tmpdir) / "ticks.db")
            
            self._create_test_dbs(tmpdir, config)
            
            db = DBManager(config)
            connections = count_commits(db)
            
            tick_data = {
                "tick_time_ms": 1234567890000, "bid": 1.3, "ask": 1.3001, "mid": 1.30005,
                "spread_points": 10,
                "f_usd": 50, "f_eur": 50, "f_gbp": 50, "f_jpy": 50,
                "f_cad": 50, "f_chf": 50, "f_aud": 50, "f_nzd": 50,
                "v_usd": 0, "v_eur": 0, "v_gbp": 0, "v_jpy": 0,
                "v_cad": 0, "v_chf": 0, "v_aud": 0, "v_nzd": 0,
                "nb_ticks_window": 0, "fatman_version": "test"
            }
            db.write_tick(tick_data)
            assert db._dirty is True, "_dirty should be True after write_tick"
            
            db.commit()
            assert db._dirty is False
            assert [conn.commits for conn in connections] == [1, 1, 1]
        finally:
            if 'db' in locals():
                db.close()
            shutil.rmtree(tmpdir, ignore_errors=True)


class TestCortexLiveNoNoblock:
    """Test that Cortex Live no longer uses zmq.NOBLOCK."""

    def test_recv_multipart_no_noblock_in_source(self):
        """Verify by source inspection that recv_multipart is called without NOBLOCK."""
        cortex_file = Path(__file__).parent.parent / "core" / "v10" / "v10_cortex_live.py"
        source = cortex_file.read_text(encoding="utf-8")
        
        # Should NOT contain recv_multipart with NOBLOCK flag
        assert "recv_multipart(flags=zmq.NOBLOCK)" not in source, \
            "Found recv_multipart with zmq.NOBLOCK - should be removed"
        
        # Should contain plain recv_multipart() call (relying on RCVTIMEO=1000)
        assert "await self.zmq_sub.recv_multipart()" in source, \
            "Expected plain recv_multipart() call"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
