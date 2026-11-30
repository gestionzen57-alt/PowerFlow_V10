#!/usr/bin/env python3
"""
Tests for V10 Bridge v1.1 Pre-Opening Patch
Verifies: OHLC/spread/volume != 0, duplicate handling, tick_velocity mode, ZMQ payload
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import pytest

# Add core/v10 to path
sys.path.insert(0, str(Path(__file__).parent.parent / "core" / "v10"))
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from v10_bridge_v11 import (
    BridgeConfig, V10BridgeV11, DBManager, EAMessageParser,
    FATMAN_VERSION, CURRENCIES
)
from v10_fatman_v21 import Bar, CurrencyForce, ForcesSnapshot, FatmanFactoryV21 as FatmanFactory
from v10_init_dbs import create_forming_db, create_closed_db, create_ticks_db


@pytest.fixture(autouse=True)
def protect_production_databases(monkeypatch, tmp_path):
    """Fail any test that tries to open a SQLite database in production data/."""
    production_data = (Path(__file__).resolve().parents[1] / "data").resolve()
    original_connect = sqlite3.connect

    def guarded_connect(database, *args, **kwargs):
        if isinstance(database, (str, Path)) and database != ":memory:":
            path = Path(database).resolve()
            if path == production_data or production_data in path.parents:
                raise AssertionError(f"Test attempted production SQLite access: {path}")
        return original_connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", guarded_connect)


@pytest.fixture
def temp_db_dir(tmp_path):
    """Keep all test databases under pytest's isolated temp directory."""
    return tmp_path


@pytest.fixture
def bridge_config(temp_db_dir):
    """Create bridge config with temporary databases."""
    return BridgeConfig(
        db_forming_path=str(temp_db_dir / "v10_forming.db"),
        db_closed_path=str(temp_db_dir / "v10_closed.db"),
        db_ticks_path=str(temp_db_dir / "v10_ticks_m1.db"),
        queue_dir=str(temp_db_dir / "bridge_queue"),
        shm_enabled=False,
        config_watch_enabled=False,
        otel_enabled=False,
    )


@pytest.fixture
def db_manager(bridge_config):
    """Create DBManager and initialize tables."""
    # Initialize databases using the correct function names
    create_forming_db(bridge_config.db_forming_path)
    create_closed_db(bridge_config.db_closed_path)
    create_ticks_db(bridge_config.db_ticks_path)
    
    db = DBManager(bridge_config)
    yield db
    db.close()


@pytest.fixture
def fatman_factory():
    """Create Fatman factory."""
    return FatmanFactory(None)


def make_test_msg(tf: str, is_forming: bool = True, mode: str = "forming", 
                  bar_time: int = None, bar_close_time: int = None,
                  extra: dict = None) -> dict:
    """Create a test EA message."""
    if bar_time is None:
        bar_time = int(time.time())
    if bar_close_time is None:
        bar_close_time = bar_time + 60
    
    msg = {
        "symbol": "GBPUSD",
        "timeframe": tf.upper(),
        "bar_time": bar_time,
        "bar_close_time": bar_close_time,
        "server_time": int(time.time()),
        "capture_time": int(time.time() * 1000),
        "shift": 0 if is_forming else 1,
        "is_closed_bar": not is_forming,
        "mode": mode,
        "force_usd": 55.0, "force_eur": 45.0, "force_gbp": 60.0,
        "force_jpy": 40.0, "force_cad": 50.0, "force_chf": 48.0,
        "force_aud": 52.0, "force_nzd": 47.0,
        "open": 1.30000, "high": 1.30100, "low": 1.29950, "close": 1.30050,
        "tick_volume": 100, "spread_points": 15,
        "bar_time_broker": bar_time, "broker_tz": "UTC+3", "dst_active": True,
    }
    if extra:
        msg.update(extra)
    return msg


class TestBridgePreopening:
    """Test V10 Bridge v1.1 pre-opening modifications."""

    def test_ohlc_spread_volume_not_zero_in_db(self, db_manager, fatman_factory):
        """Test (a) OHLC/spread/volume != 0 in database."""
        tf = "m1"
        bar_time = int(time.time())
        
        msg = make_test_msg(tf, is_forming=True)
        bar = EAMessageParser.to_bar(msg)
        sdi_forces = EAMessageParser.to_sdi_forces(msg)
        
        engine = fatman_factory.get(tf)
        snapshot = engine.process_sdi_forces(bar, sdi_forces)
        
        # Write forming bar
        db_manager.write_forming(tf, snapshot, bar, "GBPUSD")
        db_manager.commit()
        
        # Verify in database
        conn = sqlite3.connect(db_manager.config.db_forming_path)
        cursor = conn.execute(
            "SELECT open, high, low, close, tick_volume, spread_points FROM forming_m1 WHERE symbol=?", 
            ("GBPUSD",)
        )
        row = cursor.fetchone()
        conn.close()
        
        assert row is not None, "No row inserted"
        open_, high, low, close, tick_vol, spread = row
        
        assert open_ == 1.30000, f"open={open_} != 1.30000"
        assert high == 1.30100, f"high={high} != 1.30100"
        assert low == 1.29950, f"low={low} != 1.29950"
        assert close == 1.30050, f"close={close} != 1.30050"
        assert tick_vol == 100, f"tick_volume={tick_vol} != 100"
        assert spread == 15, f"spread_points={spread} != 15"
        assert open_ != 0.0 and high != 0.0 and low != 0.0 and close != 0.0
        assert tick_vol != 0 and spread != 0

    def test_zero_error_on_duplicate_closed_m1(self, db_manager, fatman_factory):
        """Test (b) 0 error on duplicate closed_m1 (ON CONFLICT DO NOTHING)."""
        tf = "m1"
        bar_time = int(time.time())
        
        msg = make_test_msg(tf, is_forming=False)
        bar = EAMessageParser.to_bar(msg)
        sdi_forces = EAMessageParser.to_sdi_forces(msg)
        
        engine = fatman_factory.get(tf)
        snapshot = engine.process_sdi_forces(bar, sdi_forces)
        
        # Write closed bar first time
        db_manager.write_closed(tf, snapshot, bar, "GBPUSD")
        db_manager.commit()
        
        # Write closed bar second time (duplicate) - should not raise
        db_manager.write_closed(tf, snapshot, bar, "GBPUSD")
        db_manager.commit()
        
        # Verify only one row exists
        conn = sqlite3.connect(db_manager.config.db_closed_path)
        cursor = conn.execute("SELECT COUNT(*) FROM closed_m1 WHERE symbol=?", ("GBPUSD",))
        count = cursor.fetchone()[0]
        conn.close()
        
        assert count == 1, f"Expected 1 row, got {count}"

    def test_tick_velocity_mode_two_ticks_same_minute(self, bridge_config, fatman_factory):
        """Test (c) 2 ticks mode='tick_velocity' in same minute produce 2 distinct rows with bid/ask/mid > 0."""
        # Initialize databases
        from v10_init_dbs import create_forming_db, create_closed_db, create_ticks_db
        create_forming_db(bridge_config.db_forming_path)
        create_closed_db(bridge_config.db_closed_path)
        create_ticks_db(bridge_config.db_ticks_path)
        
        # Create bridge with valid config
        bridge = V10BridgeV11(bridge_config)
        
        tf = "m1"
        bar_time = int(time.time())
        
        # First tick
        msg1 = make_test_msg(tf, is_forming=True, mode="tick_velocity", 
                            extra={"bid": 1.30000, "ask": 1.30015, "mid": 1.300075,
                                   "vitesse_tick_gbp": 1.5, "vitesse_tick_usd": -0.8,
                                   "nb_ticks_fenetre": 10})
        bar = EAMessageParser.to_bar(msg1)
        sdi_forces = EAMessageParser.to_sdi_forces(msg1)
        
        engine = fatman_factory.get(tf)
        snapshot = engine.process_sdi_forces(bar, sdi_forces)
        
        tick_data1 = bridge._build_tick_data(msg1, bar, sdi_forces, snapshot)
        bridge.db.write_tick(tick_data1)
        bridge.db.commit()
        
        # Small delay to ensure different tick_time_ms
        time.sleep(0.001)
        
        # Second tick in same minute
        msg2 = make_test_msg(tf, is_forming=True, mode="tick_velocity",
                            extra={"bid": 1.30010, "ask": 1.30025, "mid": 1.300175,
                                   "vitesse_tick_gbp": 1.8, "vitesse_tick_usd": -1.0,
                                   "nb_ticks_fenetre": 12})
        bar2 = EAMessageParser.to_bar(msg2)
        sdi_forces2 = EAMessageParser.to_sdi_forces(msg2)
        snapshot2 = engine.process_sdi_forces(bar2, sdi_forces2)
        
        tick_data2 = bridge._build_tick_data(msg2, bar2, sdi_forces2, snapshot2)
        bridge.db.write_tick(tick_data2)
        bridge.db.commit()
        
        # Verify two distinct rows
        conn = sqlite3.connect(bridge_config.db_ticks_path)
        cursor = conn.execute(
            "SELECT tick_time_ms, bid, ask, mid, nb_ticks_window FROM ticks_m1_template ORDER BY tick_time_ms"
        )
        rows = cursor.fetchall()
        conn.close()
        
        assert len(rows) == 2, f"Expected 2 rows, got {len(rows)}"
        
        # Verify bid/ask/mid > 0 for both
        for i, row in enumerate(rows):
            tick_ms, bid, ask, mid, nb_ticks = row
            assert bid > 0, f"Tick {i}: bid={bid} not > 0"
            assert ask > 0, f"Tick {i}: ask={ask} not > 0"
            assert mid > 0, f"Tick {i}: mid={mid} not > 0"
            assert tick_ms > 0, f"Tick {i}: tick_time_ms={tick_ms} not > 0"
        
        # Verify they have different timestamps (monotonic)
        assert rows[1][0] > rows[0][0], "Second tick should have later timestamp"
        
        bridge.stop()

    def test_zmq_payload_is_valid_json_dict_with_forces_close_regime(self, bridge_config, fatman_factory):
        """Test (d) ZMQ payload is valid JSON dict containing forces, close, regime."""
        # Initialize databases
        from v10_init_dbs import create_forming_db, create_closed_db, create_ticks_db
        create_forming_db(bridge_config.db_forming_path)
        create_closed_db(bridge_config.db_closed_path)
        create_ticks_db(bridge_config.db_ticks_path)
        
        tf = "m15"
        bar_time = int(time.time())
        
        msg = make_test_msg(tf, is_forming=False)
        bar = EAMessageParser.to_bar(msg)
        sdi_forces = EAMessageParser.to_sdi_forces(msg)
        
        engine = fatman_factory.get(tf)
        snapshot = engine.process_sdi_forces(bar, sdi_forces)
        
        # Create bridge instance to access _snapshot_to_dict
        bridge = V10BridgeV11(bridge_config)
        
        # Build payload as done in _process_message
        ref_force = next(iter(snapshot.forces.values())) if snapshot.forces else None
        payload = bridge._snapshot_to_dict(snapshot)
        payload.update({
            "symbol": "GBPUSD",
            "timeframe": tf,
            "open": bar.open,
            "high": bar.high,
            "low": bar.low,
            "close": bar.close,
            "spread_points": bar.spread_points,
            "tick_volume": bar.tick_volume,
            "regime": ref_force.regime if ref_force else "UNKNOWN",
            "regime_prob": ref_force.regime_prob if ref_force else 0.25,
        })
        
        # Verify it's JSON serializable
        json_str = json.dumps(payload)
        parsed = json.loads(json_str)
        
        assert isinstance(parsed, dict), "Payload must be a dict"
        assert "forces" in parsed, "Payload must contain 'forces'"
        assert "close" in parsed, "Payload must contain 'close'"  # from bar.close via update
        assert "regime" in parsed, "Payload must contain 'regime'"
        assert "regime_prob" in parsed, "Payload must contain 'regime_prob'"
        
        # Verify forces structure
        assert isinstance(parsed["forces"], dict), "forces must be dict"
        for ccy in CURRENCIES:
            assert ccy in parsed["forces"], f"Missing force for {ccy}"
            force = parsed["forces"][ccy]
            assert "value" in force
            assert "velocity" in force
            assert "regime" in force
            assert "regime_prob" in force
        
        bridge.stop()

    def test_is_forming_supports_bool_int_str(self):
        """Test EAMessageParser.is_forming supports bool, int (0/1), str ('true'/'false')."""
        # bool
        assert EAMessageParser.is_forming({"is_closed_bar": False, "shift": 0}) == True
        assert EAMessageParser.is_forming({"is_closed_bar": True, "shift": 1}) == False
        
        # int
        assert EAMessageParser.is_forming({"is_closed_bar": 0, "shift": 0}) == True
        assert EAMessageParser.is_forming({"is_closed_bar": 1, "shift": 1}) == False
        
        # str
        assert EAMessageParser.is_forming({"is_closed_bar": "false", "shift": 0}) == True
        assert EAMessageParser.is_forming({"is_closed_bar": "true", "shift": 1}) == False
        assert EAMessageParser.is_forming({"is_closed_bar": "FALSE", "shift": 0}) == True
        assert EAMessageParser.is_forming({"is_closed_bar": "TRUE", "shift": 1}) == False

    def test_tick_time_ms_monotonic(self, fatman_factory, bridge_config):
        """Test _build_tick_data uses monotonic tick_time_ms."""
        # Create minimal DBManager for the bridge
        create_forming_db(bridge_config.db_forming_path)
        create_closed_db(bridge_config.db_closed_path)
        create_ticks_db(bridge_config.db_ticks_path)
        bridge = V10BridgeV11(bridge_config)
        
        msg = make_test_msg("m1", is_forming=True, mode="tick_velocity",
                           extra={"bid": 1.30000, "ask": 1.30015, "mid": 1.300075})
        bar = EAMessageParser.to_bar(msg)
        sdi_forces = EAMessageParser.to_sdi_forces(msg)
        snapshot = fatman_factory.get("m1").process_sdi_forces(bar, sdi_forces)
        
        tick1 = bridge._build_tick_data(msg, bar, sdi_forces, snapshot)
        time.sleep(0.001)
        tick2 = bridge._build_tick_data(msg, bar, sdi_forces, snapshot)
        
        assert tick2["tick_time_ms"] > tick1["tick_time_ms"], "tick_time_ms should be monotonic"
        
        bridge.stop()


class TestBridgeConfigDefaults:
    """Test BridgeConfig defaults."""

    def test_shm_enabled_default_false(self):
        """Test shm_enabled defaults to False."""
        config = BridgeConfig()
        assert config.shm_enabled == False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

def test_process_routes_ticks_and_publishes_objects(bridge_config, monkeypatch):
    from unittest.mock import AsyncMock
    create_forming_db(bridge_config.db_forming_path)
    create_closed_db(bridge_config.db_closed_path)
    create_ticks_db(bridge_config.db_ticks_path)
    bridge = V10BridgeV11(bridge_config)
    published = AsyncMock()
    monkeypatch.setattr(bridge, "_zmq_publish", published)
    async def run():
        for mode, forming in [("forming", True), ("closed", False),
                              ("closed", False), ("tick_velocity", True),
                              ("tick_velocity", True)]:
            msg = make_test_msg("m1", forming, mode, bar_time=1800000000)
            await bridge._process_message(json.dumps(msg).encode(), "test")
    try:
        asyncio.run(run())
        bridge.db.commit()
        for conn, table, expected in [(bridge.db.conn_forming, "forming_m1", 1),
                                      (bridge.db.conn_closed, "closed_m1", 1),
                                      (bridge.db.conn_ticks, "ticks_m1_template", 2)]:
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == expected
        for call in published.await_args_list:
            topic, payload = call.args
            assert isinstance(json.loads(json.dumps(payload)), dict)
            if topic != "ticks.m1":
                assert payload["close"] == 1.30050
                assert payload["timeframe"] == "m1"
    finally:
        bridge.stop()


def test_cortex_observe_only_preserves_tf_identity():
    from collections import defaultdict, deque
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    import importlib.util
    spec = importlib.util.spec_from_file_location("preopening_cortex", Path(__file__).parents[1] / "core/v10/v10_cortex_live.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    CortexLive, CortexConfig = module.CortexLive, module.CortexConfig
    assert CortexConfig().observe_only is True
    cortex = CortexLive.__new__(CortexLive)
    cortex.config = SimpleNamespace(observe_only=True)
    cortex.latest_forces_by_tf = defaultdict(dict)
    cortex.latest_regime_by_tf = {}
    cortex.latest_regime_prob_by_tf = {}
    cortex.force_history_by_tf = defaultdict(lambda: defaultdict(lambda: deque(maxlen=100)))
    cortex._make_decision = AsyncMock()
    async def run():
        for tf, value, regime in [("h1", 80, "TREND"), ("m1", 20, "RANGE")]:
            payload = {"forces": {"gbp": {"value": value}}, "regime": regime,
                       "regime_prob": 0.9, "bar_time": 1800000000, "close": 1.3}
            await cortex._process_message(f"closed.{tf}", json.dumps(payload).encode())
    asyncio.run(run())
    assert cortex.latest_forces_by_tf["h1"]["gbp"].value == 80
    assert cortex.latest_forces_by_tf["m1"]["gbp"].value == 20
    assert list(cortex.force_history_by_tf["h1"]["gbp"]) == [80]
    assert cortex.latest_regime_by_tf == {"h1": "TREND", "m1": "RANGE"}
    cortex._make_decision.assert_not_awaited()
    # Direct entry points must also respect observe_only.
    asyncio.run(CortexLive._make_decision(cortex, "h1", 1800000000))
    CortexLive._execute_paper_trade(cortex, "test", "GBPUSD", "h1", "BUY",
                                   0.01, 20, 40, 1800000000, 0.9, {})


class TestBridgeSocketCleanup:
    """Test TCP socket cleanup to eliminate CLOSE_WAIT accumulation."""

    @pytest.mark.asyncio
    async def test_50_rapid_connections_no_leak(self, bridge_config):
        """Open and close 50 rapid TCP connections, verify all processed and no leaks."""
        from v10_init_dbs import create_forming_db, create_closed_db, create_ticks_db
        create_forming_db(bridge_config.db_forming_path)
        create_closed_db(bridge_config.db_closed_path)
        create_ticks_db(bridge_config.db_ticks_path)
        
        # Use separate ports for test to avoid conflicts
        test_tcp_port = 31686
        test_zmq_port = 5556
        bridge_config.tcp_port = test_tcp_port
        bridge_config.zmq_pub_port = test_zmq_port
        
        bridge = V10BridgeV11(bridge_config)
        
        # Start bridge server in background
        server_task = asyncio.create_task(bridge.start())
        
        # Give server time to start
        await asyncio.sleep(0.5)
        
        try:
            received_count = 0
            
            # Send 50 rapid connections
            for i in range(50):
                reader, writer = await asyncio.open_connection(
                    bridge_config.tcp_host, bridge_config.tcp_port
                )
                
                msg = make_test_msg("m1", is_forming=True, bar_time=1800000000 + i)
                writer.write(json.dumps(msg).encode())
                await writer.drain()
                
                # Close connection immediately (simulates EA behavior)
                writer.close()
                await writer.wait_closed()
                
                # Small delay to allow processing
                await asyncio.sleep(0.01)
            
            # Give time for all messages to be processed
            await asyncio.sleep(1.0)
            
            # Verify all messages were received
            assert bridge.stats["messages_received"] == 50, \
                f"Expected 50 messages, got {bridge.stats['messages_received']}"
            
            # Verify DB writes
            bridge.db.commit()
            
            conn_forming = sqlite3.connect(bridge_config.db_forming_path)
            count = conn_forming.execute("SELECT COUNT(*) FROM forming_m1 WHERE symbol=?", ("GBPUSD",)).fetchone()[0]
            conn_forming.close()
            
            assert count == 50, f"Expected 50 DB rows, got {count}"
            
            # Verify no pending asyncio tasks related to client handlers
            # (tasks should be cleaned up after each connection)
            all_tasks = [t for t in asyncio.all_tasks() if not t.done()]
            # Only the server_task should remain
            client_tasks = [t for t in all_tasks if "handle_ea" in str(t) or "_handle_ea" in str(t)]
            assert len(client_tasks) == 0, f"Leaked client handler tasks: {len(client_tasks)}"
            
        finally:
            bridge.stop()
            server_task.cancel()
            try:
                await server_task
            except asyncio.CancelledError:
                pass


class TestBridgeMemoryBounds:
    """Test memory bounds for internal structures."""

    @pytest.mark.asyncio
    async def test_200_messages_no_subprocess_no_leak(self, bridge_config, monkeypatch):
        """Simulate 200 messages/connections, verify bounded structures and no subprocess calls."""
        from v10_init_dbs import create_forming_db, create_closed_db, create_ticks_db
        create_forming_db(bridge_config.db_forming_path)
        create_closed_db(bridge_config.db_closed_path)
        create_ticks_db(bridge_config.db_ticks_path)

        # Use separate ports for test
        test_tcp_port = 31687
        test_zmq_port = 5557
        bridge_config.tcp_port = test_tcp_port
        bridge_config.zmq_pub_port = test_zmq_port

        bridge = V10BridgeV11(bridge_config)

        # Start bridge server in background
        server_task = asyncio.create_task(bridge.start())
        await asyncio.sleep(0.5)

        try:
            import v10_fatman_v21
            original_popen = v10_fatman_v21.subprocess.Popen
            original_run = v10_fatman_v21.subprocess.run
            original_check_output = v10_fatman_v21.subprocess.check_output
            subprocess_called = []

            def track_popen(*args, **kwargs):
                subprocess_called.append(("Popen", args, kwargs))
                return original_popen(*args, **kwargs)

            def track_run(*args, **kwargs):
                subprocess_called.append(("run", args, kwargs))
                return original_run(*args, **kwargs)

            def track_check_output(*args, **kwargs):
                subprocess_called.append(("check_output", args, kwargs))
                return original_check_output(*args, **kwargs)

            monkeypatch.setattr(v10_fatman_v21.subprocess, "Popen", track_popen)
            monkeypatch.setattr(v10_fatman_v21.subprocess, "run", track_run)
            monkeypatch.setattr(v10_fatman_v21.subprocess, "check_output", track_check_output)

            # Send 200 rapid connections
            for i in range(200):
                reader, writer = await asyncio.open_connection(
                    bridge_config.tcp_host, bridge_config.tcp_port
                )

                msg = make_test_msg("m1", is_forming=True, bar_time=1800000000 + i)
                writer.write(json.dumps(msg).encode())
                await writer.drain()

                writer.close()
                await writer.wait_closed()

                await asyncio.sleep(0.001)  # Very small delay

            # Give time for all messages to be processed
            await asyncio.sleep(2.0)

            # Verify all messages were received
            assert bridge.stats["messages_received"] == 200, \
                f"Expected 200 messages, got {bridge.stats['messages_received']}"

            # Verify DB writes
            bridge.db.commit()

            conn_forming = sqlite3.connect(bridge_config.db_forming_path)
            count = conn_forming.execute("SELECT COUNT(*) FROM forming_m1 WHERE symbol=?", ("GBPUSD",)).fetchone()[0]
            conn_forming.close()

            assert count == 200, f"Expected 200 DB rows, got {count}"

            # Verify bounded structures
            assert len(bridge.stats["last_ea_seen"]) <= 1000, \
                f"last_ea_seen grew beyond maxlen: {len(bridge.stats['last_ea_seen'])}"
            assert len(bridge._ea_connect_log) <= 100, \
                f"_ea_connect_log grew beyond maxlen: {len(bridge._ea_connect_log)}"
            assert len(bridge._ea_disconnect_log) <= 100, \
                f"_ea_disconnect_log grew beyond maxlen: {len(bridge._ea_disconnect_log)}"

            # Verify NO subprocess calls during message processing
            assert len(subprocess_called) == 0, \
                f"subprocess called during message processing: {subprocess_called}"

            # Verify no leaked client handler tasks
            all_tasks = [t for t in asyncio.all_tasks() if not t.done()]
            client_tasks = [t for t in all_tasks if "handle_ea" in str(t) or "_handle_ea" in str(t)]
            assert len(client_tasks) == 0, f"Leaked client handler tasks: {len(client_tasks)}"

        finally:
            bridge.stop()
            server_task.cancel()
            try:
                await server_task
            except asyncio.CancelledError:
                pass
