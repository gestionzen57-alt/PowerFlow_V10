#!/usr/bin/env python3
"""
v10_bridge_v11.py — V10 Capture Bridge v1.1 "Zero-Latency Backbone"
Plein Potentiel: MessagePack, Shared Memory Ring Buffer, Hot Reload, OpenTelemetry
Architecture: GBPUSD unique, 8 TFs, 1 port (31685), ZeroMQ PUB, 3 DBs
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import signal
import sqlite3
import sys
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import Thread
from typing import Dict, List, Optional, Any, Callable

import zmq
import zmq.asyncio

# MessagePack for 50% size reduction, 3x parse speed
try:
    import msgpack
    MSGPACK_AVAILABLE = True
except ImportError:
    MSGPACK_AVAILABLE = False
    msgpack = None

# OpenTelemetry for observability
try:
    from opentelemetry import metrics
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.exporter.prometheus import PrometheusMetricReader
    OTEL_AVAILABLE = True
except ImportError:
    OTEL_AVAILABLE = False

# Imports locaux
sys.path.insert(0, str(Path(__file__).parent))
from v10_fatman_v21 import (
    FATMAN_VERSION, FATMAN_PARAMS, CURRENCIES,
    Bar, CurrencyForce, ForcesSnapshot,
    FatmanFactoryV21 as FatmanFactory, GAP_TYPES, REGIMES,
)

# ──────────────────────────────────────────────────────────────────────────────
# CONFIGURATION v1.1
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class BridgeConfig:
    # Réseau
    tcp_host: str = "127.0.0.1"
    tcp_port: int = 31685
    zmq_pub_port: int = 5555

    # DBs
    db_forming_path: str = "data/v10_forming.db"
    db_closed_path: str = "data/v10_closed.db"
    db_ticks_path: str = "data/v10_ticks_m1.db"

    # Queue disque (persistance)
    queue_dir: str = "data/bridge_queue"
    queue_max_size_mb: int = 100
    queue_flush_interval_ms: int = 1000
    disk_queue_enabled: bool = False

    # Fatman
    fatman_version: str = FATMAN_VERSION
    fatman_params: dict = None
    gap_model_path: Optional[str] = None

    # Performance
    max_concurrent_eas: int = 8
    batch_write_size: int = 50
    stats_interval_sec: int = 60

    # v1.1: Shared memory ring buffer
    shm_enabled: bool = False
    shm_size_mb: int = 64
    shm_name: str = "v10_bridge_shm"

    # v1.1: Hot reload
    config_watch_enabled: bool = True
    config_file: str = "config/v10_bridge.json"

    # v1.1: MessagePack (EA sends JSON by default)
    use_msgpack: bool = False

    # v1.1: Observability
    otel_enabled: bool = True
    prometheus_port: int = 9090

    def __post_init__(self):
        if self.fatman_params is None:
            self.fatman_params = FATMAN_PARAMS.copy()


# ──────────────────────────────────────────────────────────────────────────────
# SHARED MEMORY RING BUFFER (mmap for Bridge ↔ Cortex)
# ──────────────────────────────────────────────────────────────────────────────

class SharedMemoryRingBuffer:
    """Lock-free ring buffer via mmap for ultra-low latency inter-process communication."""

    def __init__(self, name: str, size_mb: int = 64):
        self.name = name
        self.size_bytes = size_mb * 1024 * 1024
        self._buffer = None
        self._view = None
        self._head = 0
        self._tail = 0
        self._init_shm()

    def _init_shm(self):
        """Initialize shared memory (Windows: CreateFileMapping, Linux: shm_open)."""
        if sys.platform == "win32":
            import mmap
            # Create or open named file mapping
            self._map = mmap.mmap(-1, self.size_bytes, tagname=self.name)
            self._buffer = self._map
        else:
            import mmap
            import os
            shm_path = f"/dev/shm/{self.name}"
            fd = os.open(shm_path, os.O_CREAT | os.O_RDWR, 0o666)
            os.ftruncate(fd, self.size_bytes)
            self._buffer = mmap.mmap(fd, self.size_bytes)
            os.close(fd)

        self._view = memoryview(self._buffer)
        # Header: head (8) + tail (8) + wrap_count (8)
        self._header_size = 24

    def write(self, data: bytes) -> bool:
        """Write data to ring buffer (non-blocking, drops if full)."""
        data_len = len(data)
        if data_len > self.size_bytes - self._header_size - 4:
            return False  # Message too large

        available = self._available_space()
        if data_len + 4 > available:
            return False  # Buffer full

        # Write length prefix (4 bytes)
        pos = (self._head + self._header_size) % (self.size_bytes - self._header_size)
        end_pos = pos + 4 + data_len

        if end_pos <= self.size_bytes - self._header_size:
            # Contiguous write
            self._view[pos:pos+4] = data_len.to_bytes(4, 'little')
            self._view[pos+4:pos+4+data_len] = data
        else:
            # Wrapped write
            first_part = self.size_bytes - self._header_size - pos
            self._view[pos:pos+4] = data_len.to_bytes(4, 'little')
            self._view[pos+4:] = data[:first_part]
            self._view[self._header_size:self._header_size + (data_len - first_part)] = data[first_part:]

        self._head = (self._head + 4 + data_len) % (self.size_bytes - self._header_size)
        self._update_header()
        return True

    def read(self) -> Optional[bytes]:
        """Read next message from ring buffer (non-blocking)."""
        if self._head == self._tail:
            return None  # Empty

        pos = (self._tail + self._header_size) % (self.size_bytes - self._header_size)

        # Read length
        if pos + 4 <= self.size_bytes - self._header_size:
            data_len = int.from_bytes(self._view[pos:pos+4], 'little')
        else:
            # Wrapped length
            part1 = self._view[pos:]
            part2 = self._view[self._header_size:self._header_size + (4 - len(part1))]
            data_len = int.from_bytes(part1 + part2, 'little')

        # Check if full message available
        if self._available_data() < data_len:
            return None  # Partial message

        # Read message
        msg_start = (pos + 4) % (self.size_bytes - self._header_size)
        msg_end = msg_start + data_len

        if msg_end <= self.size_bytes - self._header_size:
            data = bytes(self._view[msg_start:msg_end])
        else:
            first_part = self.size_bytes - self._header_size - msg_start
            data = bytes(self._view[msg_start:]) + bytes(self._view[self._header_size:self._header_size + (data_len - first_part)])

        self._tail = (self._tail + 4 + data_len) % (self.size_bytes - self._header_size)
        self._update_header()
        return data

    def _available_space(self) -> int:
        if self._head >= self._tail:
            return self.size_bytes - self._header_size - (self._head - self._tail)
        else:
            return self._tail - self._head

    def _available_data(self) -> int:
        if self._head >= self._tail:
            return self._head - self._tail
        else:
            return self.size_bytes - self._header_size - (self._tail - self._head)

    def _update_header(self):
        """Update head/tail in header."""
        self._view[0:8] = self._head.to_bytes(8, 'little')
        self._view[8:16] = self._tail.to_bytes(8, 'little')

    def close(self):
        if self._buffer:
            self._buffer.close()
            self._buffer = None


# ──────────────────────────────────────────────────────────────────────────────
# HOT RELOAD CONFIG WATCHER
# ──────────────────────────────────────────────────────────────────────────────

class ConfigWatcher:
    """File watcher for hot config reload (SIGHUP / file modification)."""

    def __init__(self, config_file: str, callback: Callable[[dict], None]):
        self.config_file = Path(config_file)
        self.callback = callback
        self.last_mtime = 0
        self.running = False
        self._task: Optional[asyncio.Task] = None

    async def start(self):
        self.running = True
        self._task = asyncio.create_task(self._watch_loop())

    async def stop(self):
        self.running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _watch_loop(self):
        while self.running:
            try:
                if self.config_file.exists():
                    mtime = self.config_file.stat().st_mtime
                    if mtime != self.last_mtime:
                        self.last_mtime = mtime
                        await self._reload_config()
                await asyncio.sleep(1)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logging.error(f"Config watcher error: {e}")
                await asyncio.sleep(5)

    async def _reload_config(self):
        try:
            with open(self.config_file, 'r') as f:
                new_config = json.load(f)
            logging.info(f"Hot reload config from {self.config_file}")
            self.callback(new_config)
        except Exception as e:
            logging.error(f"Config reload failed: {e}")


# ──────────────────────────────────────────────────────────────────────────────
# OPENTELEMETRY METRICS
# ──────────────────────────────────────────────────────────────────────────────

class BridgeMetrics:
    """OpenTelemetry metrics for Bridge observability."""

    def __init__(self, enabled: bool = True, prometheus_port: int = 9090):
        self.enabled = enabled and OTEL_AVAILABLE
        if not self.enabled:
            return

        # Setup Prometheus exporter
        reader = PrometheusMetricReader()
        provider = MeterProvider(metric_readers=[reader])
        metrics.set_meter_provider(provider)

        self.meter = metrics.get_meter("v10_bridge")

        # Counters
        self.messages_received = self.meter.create_counter(
            "bridge_messages_received_total",
            description="Total messages received from EAs"
        )
        self.messages_published = self.meter.create_counter(
            "bridge_messages_published_total",
            description="Total messages published to ZeroMQ"
        )
        self.db_writes = self.meter.create_counter(
            "bridge_db_writes_total",
            description="Total database writes"
        )
        self.errors = self.meter.create_counter(
            "bridge_errors_total",
            description="Total errors"
        )

        # Histograms
        self.latency = self.meter.create_histogram(
            "bridge_processing_latency_ms",
            description="Message processing latency in milliseconds"
        )
        self.queue_size = self.meter.create_up_down_counter(
            "bridge_queue_pending",
            description="Pending messages in disk queue"
        )

        # Start Prometheus HTTP server
        from prometheus_client import start_http_server
        start_http_server(prometheus_port)
        logging.info(f"Prometheus metrics on port {prometheus_port}")

    def record_message_received(self, tf: str):
        if self.enabled:
            self.messages_received.add(1, {"timeframe": tf})

    def record_message_published(self, topic: str):
        if self.enabled:
            self.messages_published.add(1, {"topic": topic})

    def record_db_write(self, db: str, count: int):
        if self.enabled:
            self.db_writes.add(count, {"database": db})

    def record_error(self, error_type: str):
        if self.enabled:
            self.errors.add(1, {"error_type": error_type})

    def record_latency(self, ms: float):
        if self.enabled:
            self.latency.record(ms)

    def set_queue_size(self, size: int):
        if self.enabled:
            # UpDownCounter needs delta, so we track absolute
            pass  # Simplified for now


# ──────────────────────────────────────────────────────────────────────────────
# DISK QUEUE (Persistant, crash-surviving)
# ──────────────────────────────────────────────────────────────────────────────

class DiskQueue:
    """Queue persistante sur disque (MessagePack) pour survivre aux crashes."""

    def __init__(self, queue_dir: str, max_size_mb: int = 100):
        self.queue_dir = Path(queue_dir)
        self.queue_dir.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_size_mb * 1024 * 1024
        self.current_file: Optional[Path] = None
        self.current_size = 0
        self._rotate()

    def _rotate(self):
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        self.current_file = self.queue_dir / f"queue_{ts}.mpk"
        self.current_size = 0
        # Nettoyer vieux fichiers (> 24h)
        for f in self.queue_dir.glob("queue_*.mpk"):
            try:
                mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc)
                if (datetime.now(timezone.utc) - mtime).total_seconds() > 86400:
                    f.unlink()
            except:
                pass

    def push(self, item: dict) -> bool:
        if not MSGPACK_AVAILABLE:
            return False
        data = msgpack.packb(item, use_bin_type=True)
        data_len = len(data)

        if self.current_size + data_len + 4 > self.max_bytes:
            self._rotate()

        try:
            with open(self.current_file, "ab") as f:
                f.write(data_len.to_bytes(4, 'little'))
                f.write(data)
            self.current_size += data_len + 4
            return True
        except Exception as e:
            logging.error(f"DiskQueue push failed: {e}")
            return False

    def pop_batch(self, max_items: int = 100) -> List[dict]:
        items = []
        files = sorted(self.queue_dir.glob("queue_*.mpk"))

        for f in files:
            if len(items) >= max_items:
                break

            try:
                with open(f, "rb") as fh:
                    while len(items) < max_items:
                        len_bytes = fh.read(4)
                        if not len_bytes or len(len_bytes) < 4:
                            break
                        data_len = int.from_bytes(len_bytes, 'little')
                        data = fh.read(data_len)
                        if len(data) < data_len:
                            break
                        items.append(msgpack.unpackb(data, raw=False))
            except Exception as e:
                logging.error(f"DiskQueue pop failed for {f}: {e}")

            # Remove file if fully consumed (simplified)
            try:
                f.unlink()
            except:
                pass

        return items

    def pending_count(self) -> int:
        count = 0
        for f in self.queue_dir.glob("queue_*.mpk"):
            try:
                with open(f, "rb") as fh:
                    while True:
                        len_bytes = fh.read(4)
                        if not len_bytes or len(len_bytes) < 4:
                            break
                        data_len = int.from_bytes(len_bytes, 'little')
                        fh.seek(data_len, 1)
                        count += 1
            except:
                pass
        return count


# ──────────────────────────────────────────────────────────────────────────────
# DB MANAGER (WAL, atomic writes)
# ──────────────────────────────────────────────────────────────────────────────

class DBManager:
    """Gestion unifiée des 3 DBs avec connexions persistantes."""

    def __init__(self, config: BridgeConfig):
        self.config = config
        self.conn_forming: Optional[sqlite3.Connection] = None
        self.conn_closed: Optional[sqlite3.Connection] = None
        self.conn_ticks: Optional[sqlite3.Connection] = None
        self._dirty: bool = False
        self._init_connections()

    def _init_connections(self):
        for path, name in [
            (self.config.db_forming_path, "forming"),
            (self.config.db_closed_path, "closed"),
            (self.config.db_ticks_path, "ticks"),
        ]:
            conn = sqlite3.connect(path, check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("PRAGMA mmap_size=268435456;")  # 256 MB mmap
            if name == "forming":
                self.conn_forming = conn
            elif name == "closed":
                self.conn_closed = conn
            else:
                self.conn_ticks = conn

    def write_forming(self, tf: str, snapshot: ForcesSnapshot, bar: Bar, symbol: str = "GBPUSD"):
        table = f"forming_{tf}"
        forces = snapshot.forces
        ref_force = next(iter(forces.values())) if forces else None

        bar_close_time = bar.bar_close_time if bar.bar_close_time else snapshot.bar_time + self._get_tf_seconds(tf)

        vals = {
            "symbol": symbol,
            "bar_time": snapshot.bar_time,
            "bar_close_time": bar_close_time,
            "bar_time_broker": bar.bar_time_broker,
            "broker_tz": bar.broker_tz,
            "dst_active": 1 if bar.dst_active else 0,
            "is_forming": 1,
            "open": bar.open,
            "high": bar.high,
            "low": bar.low,
            "close": bar.close,
            "tick_volume": bar.tick_volume,
            "spread_points": bar.spread_points,
        }

        force_values = []
        for ccy in CURRENCIES:
            f = forces.get(ccy)
            val = f.value if f else 50.0
            vals[f"f_{ccy}"] = val
            force_values.append(val)

        # Calculate fatman_gap and fatman_sigma from 8 force values
        if len(force_values) >= 8:
            fatman_gap = max(force_values) - min(force_values)
            import statistics
            fatman_sigma = statistics.pstdev(force_values)
        else:
            fatman_gap = 0.0
            fatman_sigma = 0.0

        if ref_force:
            vals.update({
                "fatman_gap": fatman_gap,
                "fatman_sigma": fatman_sigma,
                "fatman_regime": ref_force.regime,
                "context_score": ref_force.context_score,
                "signal_id": ref_force.signal_id,
                "signal_conf": ref_force.signal_conf,
                "warmup_ok": 1 if ref_force.warmup_ok else 0,
                "warmup_pct": ref_force.warmup_pct,
                "gap_flag": 1 if ref_force.gap_flag else 0,
                "gap_type": ref_force.gap_type,
                "event_tag": ref_force.event_tag,
                "fatman_version": ref_force.fatman_version,
                "fatman_params": ref_force.fatman_params,
                "capture_latency_ms": snapshot.capture_latency_ms,
                "source_hash": "",
            })

        cols = ", ".join(vals.keys())
        placeholders = ", ".join(["?"] * len(vals))
        updates = ", ".join([f"{k}=excluded.{k}" for k in vals.keys() if k not in ("symbol", "bar_time")])

        sql = f"INSERT INTO {table} ({cols}) VALUES ({placeholders}) ON CONFLICT(symbol, bar_time) DO UPDATE SET {updates}"
        self.conn_forming.execute(sql, list(vals.values()))
        self._dirty = True
    
    def _get_tf_seconds(self, tf: str) -> int:
        tf_map = {"m1": 60, "m5": 300, "m15": 900, "m30": 1800, "h1": 3600, "h4": 14400, "d1": 86400, "w1": 604800}
        return tf_map.get(tf, 900)

    def write_closed(self, tf: str, snapshot: ForcesSnapshot, bar: Bar, symbol: str = "GBPUSD"):
        table = f"closed_{tf}"
        forces = snapshot.forces
        ref_force = next(iter(forces.values())) if forces else None

        bar_close_time = bar.bar_close_time if bar.bar_close_time else snapshot.bar_time + self._get_tf_seconds(tf)

        vals = {
            "symbol": symbol,
            "bar_time": snapshot.bar_time,
            "bar_close_time": bar_close_time,
            "bar_time_broker": bar.bar_time_broker,
            "broker_tz": bar.broker_tz,
            "dst_active": 1 if bar.dst_active else 0,
            "is_forming": 0,
            "open": bar.open,
            "high": bar.high,
            "low": bar.low,
            "close": bar.close,
            "tick_volume": bar.tick_volume,
            "spread_points": bar.spread_points,
        }

        force_values = []
        for ccy in CURRENCIES:
            f = forces.get(ccy)
            val = f.value if f else 50.0
            vals[f"f_{ccy}"] = val
            force_values.append(val)

        # Calculate fatman_gap and fatman_sigma from 8 force values
        if len(force_values) >= 8:
            fatman_gap = max(force_values) - min(force_values)
            import statistics
            fatman_sigma = statistics.pstdev(force_values)
        else:
            fatman_gap = 0.0
            fatman_sigma = 0.0

        if ref_force:
            vals.update({
                "fatman_gap": fatman_gap,
                "fatman_sigma": fatman_sigma,
                "fatman_regime": ref_force.regime,
                "context_score": ref_force.context_score,
                "signal_id": ref_force.signal_id,
                "signal_conf": ref_force.signal_conf,
                "warmup_ok": 1 if ref_force.warmup_ok else 0,
                "warmup_pct": ref_force.warmup_pct,
                "gap_flag": 1 if ref_force.gap_flag else 0,
                "gap_type": ref_force.gap_type,
                "event_tag": ref_force.event_tag,
                "fatman_version": ref_force.fatman_version,
                "fatman_params": ref_force.fatman_params,
                "capture_latency_ms": snapshot.capture_latency_ms,
                "source_hash": "",
            })

        cols = ", ".join(vals.keys())
        placeholders = ", ".join(["?"] * len(vals))
        sql = f"INSERT INTO {table} ({cols}) VALUES ({placeholders}) ON CONFLICT(symbol, bar_time) DO NOTHING"
        self.conn_closed.execute(sql, list(vals.values()))
        self._dirty = True

    def write_tick(self, tick_data: dict):
        table = "ticks_m1_template"
        forces_cols = [f"f_{ccy}" for ccy in CURRENCIES]
        vel_cols = [f"v_{ccy}" for ccy in CURRENCIES]
        cols = [
            "tick_time_ms", "bid", "ask", "mid", "spread_points",
            *forces_cols, *vel_cols,
            "nb_ticks_window", "fatman_version"
        ]
        vals = [tick_data.get(c, 0.0) for c in cols]
        placeholders = ", ".join(["?"] * len(cols))
        # Use INSERT OR REPLACE to handle concurrent EAs sending same timestamp
        sql = f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({placeholders})"
        self.conn_ticks.execute(sql, vals)
        self._dirty = True

    def commit(self, force: bool = False):
        if not self._dirty and not force:
            return
        for conn in [self.conn_forming, self.conn_closed, self.conn_ticks]:
            if conn:
                conn.commit()
        self._dirty = False

    def close(self):
        for conn in [self.conn_forming, self.conn_closed, self.conn_ticks]:
            if conn:
                conn.close()


# ──────────────────────────────────────────────────────────────────────────────
# EA MESSAGE PARSER
# ──────────────────────────────────────────────────────────────────────────────

class EAMessageParser:
    """Parse les messages JSON/MessagePack des EAs MT4 (format SDI)."""

    @staticmethod
    def parse(raw_data: bytes, use_msgpack: bool = False) -> Optional[dict]:
        try:
            if use_msgpack and MSGPACK_AVAILABLE:
                msg = msgpack.unpackb(raw_data, raw=False)
            else:
                msg = json.loads(raw_data.decode("utf-8"))

            required = ["symbol", "timeframe", "bar_time", "bar_close_time",
                       "server_time", "capture_time", "shift", "is_closed_bar",
                       "force_usd", "force_eur", "force_gbp", "force_jpy",
                       "force_cad", "force_chf", "force_aud", "force_nzd"]

            for field in required:
                if field not in msg:
                    return None

            return msg
        except Exception:
            return None

    @staticmethod
    def to_bar(msg: dict) -> Bar:
        return Bar(
            bar_time=msg["bar_time"],
            bar_close_time=msg["bar_close_time"],
            bar_time_broker=msg.get("bar_time_broker", msg["bar_time"]),
            open=msg.get("open", 0.0),
            high=msg.get("high", 0.0),
            low=msg.get("low", 0.0),
            close=msg.get("close", 0.0),
            tick_volume=msg.get("tick_volume", 0),
            spread_points=msg.get("spread_points", 0),
            broker_tz=msg.get("broker_tz", "UTC+3"),
            dst_active=msg.get("dst_active", True),
        )

    @staticmethod
    def to_sdi_forces(msg: dict) -> Dict[str, float]:
        return {
            "usd": msg["force_usd"],
            "eur": msg["force_eur"],
            "gbp": msg["force_gbp"],
            "jpy": msg["force_jpy"],
            "cad": msg["force_cad"],
            "chf": msg["force_chf"],
            "aud": msg["force_aud"],
            "nzd": msg["force_nzd"],
        }

    @staticmethod
    def is_forming(msg: dict) -> bool:
        is_closed = msg.get("is_closed_bar", False)
        if isinstance(is_closed, bool):
            return not is_closed or msg.get("shift", 1) == 0
        if isinstance(is_closed, int):
            return is_closed == 0 or msg.get("shift", 1) == 0
        if isinstance(is_closed, str):
            return is_closed.lower() == "false" or msg.get("shift", 1) == 0
        return False

    @staticmethod
    def get_timeframe(msg: dict) -> str:
        tf = msg.get("timeframe", "").lower()
        tf_map = {
            "m1": "m1", "m5": "m5", "m15": "m15", "m30": "m30",
            "h1": "h1", "h4": "h4", "d1": "d1", "w1": "w1",
        }
        return tf_map.get(tf, "m15")


# ──────────────────────────────────────────────────────────────────────────────
# BRIDGE PRINCIPAL v1.1
# ──────────────────────────────────────────────────────────────────────────────

# ──────────────────────────────────────────────────────────────────────────────
# BOUNDED LRU CACHE FOR EA TRACKING
# ──────────────────────────────────────────────────────────────────────────────

class BoundedLRUCache:
    """LRU cache with fixed maxlen - auto-evicts oldest entries."""

    def __init__(self, maxlen: int = 1000):
        self.maxlen = maxlen
        self._cache: OrderedDict[str, float] = OrderedDict()

    def __setitem__(self, key: str, value: float):
        if key in self._cache:
            self._cache.move_to_end(key)
        self._cache[key] = value
        if len(self._cache) > self.maxlen:
            self._cache.popitem(last=False)

    def __getitem__(self, key: str) -> float:
        value = self._cache[key]
        self._cache.move_to_end(key)
        return value

    def __contains__(self, key: str) -> bool:
        return key in self._cache

    def get(self, key: str, default=None) -> float:
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        return default

    def __len__(self) -> int:
        return len(self._cache)

    def keys(self):
        return self._cache.keys()

    def items(self):
        return self._cache.items()

    def clear(self):
        self._cache.clear()

# Module logger
logger = logging.getLogger("v10_bridge_v11")

class V10BridgeV11:
    """Bridge principal V10 v1.1 - Zero-Latency Backbone."""

    def __init__(self, config: BridgeConfig):
        self.config = config
        self.running = False

        self.db = DBManager(config)
        self.parser = EAMessageParser()
        self.fatman_factory = FatmanFactory(config.gap_model_path)
        if config.disk_queue_enabled:
            self.queue = DiskQueue(config.queue_dir, config.queue_max_size_mb)
        else:
            self.queue = None

        # ZeroMQ
        self.zmq_ctx = zmq.asyncio.Context()
        self.zmq_pub: Optional[zmq.asyncio.Socket] = None

        # Shared Memory Ring Buffer
        self.shm: Optional[SharedMemoryRingBuffer] = None
        if config.shm_enabled:
            try:
                self.shm = SharedMemoryRingBuffer(config.shm_name, config.shm_size_mb)
                logger.info(f"Shared memory ring buffer initialized: {config.shm_name} ({config.shm_size_mb}MB)")
            except Exception as e:
                logger.warning(f"Shared memory init failed: {e}")

        # Config Watcher
        self.config_watcher: Optional[ConfigWatcher] = None
        if config.config_watch_enabled:
            self.config_watcher = ConfigWatcher(config.config_file, self._on_config_reload)

        # Metrics
        self.metrics = BridgeMetrics(config.otel_enabled, config.prometheus_port)

        # Stats
        self.stats = {
            "messages_received": 0,
            "forming_written": 0,
            "closed_written": 0,
            "ticks_written": 0,
            "queue_pending": 0,
            "errors": 0,
            "start_time": time.time(),
            "last_ea_seen": BoundedLRUCache(maxlen=1000),
        }
        # Rate-limiting for EA connection logs (avoid spam when EA reconnects rapidly)
        self._ea_connect_log = BoundedLRUCache(maxlen=100)
        self._ea_disconnect_log = BoundedLRUCache(maxlen=100)
        self._last_tick_ms: int = 0
        self.pending_writes = []
        self.last_flush = time.time()
        self.last_stats = time.time()

    def _on_config_reload(self, new_config: dict):
        """Hot reload callback."""
        logger.info("Applying hot-reloaded config...")
        # Update config fields
        for key, value in new_config.items():
            if hasattr(self.config, key):
                setattr(self.config, key, value)
                logger.info(f"  {key} = {value}")

    async def start(self):
        self.running = True

        # ZeroMQ PUB
        self.zmq_pub = self.zmq_ctx.socket(zmq.PUB)
        self.zmq_pub.bind(f"tcp://*:{self.config.zmq_pub_port}")
        logger.info(f"ZeroMQ PUB bound on port {self.config.zmq_pub_port}")

        # Config watcher
        if self.config_watcher:
            await self.config_watcher.start()

        # TCP Server
        server = await asyncio.start_server(
            self._handle_ea_connection,
            self.config.tcp_host,
            self.config.tcp_port,
            limit=65536,
        )

        logger.info(f"V10 Bridge v1.1 listening on {self.config.tcp_host}:{self.config.tcp_port}")
        logger.info(f"Fatman: {self.config.fatman_version} | 8 TFs x 8 currencies")
        logger.info(f"Features: MessagePack={self.config.use_msgpack and MSGPACK_AVAILABLE}, "
                     f"SHM={self.config.shm_enabled}, OTEL={self.config.otel_enabled and OTEL_AVAILABLE}")

        # Background tasks
        asyncio.create_task(self._flush_loop())
        asyncio.create_task(self._stats_loop())
        if self.queue is not None:
            asyncio.create_task(self._queue_drain_loop())

        async with server:
            await server.serve_forever()

    async def _handle_ea_connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        peername = writer.get_extra_info("peername")
        ea_ip = peername[0]
        ea_port = peername[1]
        ea_id = f"{ea_ip}:{ea_port}"
        
        # Rate-limited connection logging by IP (max 1 per 30s per IP)
        # since EA reconnects with different ephemeral ports
        now = time.time()
        last_log = self._ea_connect_log.get(ea_ip, 0)
        if now - last_log > 30:
            logger.info(f"EA connected: {ea_id}")
            self._ea_connect_log[ea_ip] = now
        else:
            logger.debug(f"EA connected: {ea_id}")

        self.stats["last_ea_seen"][ea_id] = time.time()

        try:
            # Read all data until EOF with timeout, handling partial reads
            buffer = bytearray()
            while True:
                try:
                    # Read with 2s timeout to detect stalled connections
                    data = await asyncio.wait_for(reader.read(65536), timeout=2.0)
                except asyncio.TimeoutError:
                    # No data for 2s — assume EOF or stalled, break to process buffer
                    break
                
                if not data:
                    # EOF reached
                    break
                    
                buffer.extend(data)
                
                # If buffer gets too large, something is wrong - break to avoid memory issues
                if len(buffer) > 1048576:  # 1 MB limit
                    logger.warning(f"EA {ea_id}: buffer exceeded 1MB, processing available data")
                    break
            
            if not buffer:
                return

            # The EA closes after sending. Release the TCP socket before Fatman,
            # SQLite or ZMQ work can delay this handler after the peer's FIN.
            await self._close_ea_writer(writer)
            
            # Process complete buffer
            if self.config.use_msgpack and MSGPACK_AVAILABLE:
                # Length-prefixed MessagePack messages (could be multiple)
                pos = 0
                while pos + 4 <= len(buffer):
                    data_len = int.from_bytes(buffer[pos:pos+4], 'little')
                    if pos + 4 + data_len > len(buffer):
                        break  # Incomplete message
                    msg_data = buffer[pos+4:pos+4+data_len]
                    pos += 4 + data_len
                    
                    start_time = time.perf_counter()
                    await self._process_message(msg_data, ea_id)
                    latency_ms = (time.perf_counter() - start_time) * 1000
                    self.stats["messages_received"] += 1
                    if self.metrics.enabled:
                        self.metrics.record_latency(latency_ms)
            else:
                # Raw JSON — EA sends one JSON and closes
                start_time = time.perf_counter()
                await self._process_message(bytes(buffer), ea_id)
                latency_ms = (time.perf_counter() - start_time) * 1000
                self.stats["messages_received"] += 1
                self.stats["last_ea_seen"][ea_id] = time.time()
                if self.metrics.enabled:
                    self.metrics.record_latency(latency_ms)

        except asyncio.CancelledError:
            pass
        except asyncio.IncompleteReadError:
            pass
        except ConnectionResetError:
            pass  # Client disconnected abruptly
        except Exception as e:
            logger.error(f"EA {ea_id} error: {e}")
            self.stats["errors"] += 1
            if self.metrics.enabled:
                self.metrics.record_error(type(e).__name__)
        finally:
            await self._close_ea_writer(writer)
            
            # Rate-limited disconnection logging by IP (max 1 per 30s per IP)
            now = time.time()
            last_log = self._ea_disconnect_log.get(ea_ip, 0)
            if now - last_log > 30:
                logger.info(f"EA disconnected: {ea_id}")
                self._ea_disconnect_log[ea_ip] = now
            else:
                logger.debug(f"EA disconnected: {ea_id}")

    @staticmethod
    async def _close_ea_writer(writer: asyncio.StreamWriter):
        if not writer.is_closing():
            writer.close()
        try:
            await asyncio.wait_for(writer.wait_closed(), timeout=0.5)
        except asyncio.CancelledError:
            writer.transport.abort()
            raise
        except (asyncio.TimeoutError, ConnectionError, OSError):
            # Proactor transports can leave wait_closed pending after peer FIN.
            writer.transport.abort()

    async def _process_message(self, raw_data: bytes, ea_id: str):
        start_time = time.perf_counter()

        msg = self.parser.parse(raw_data, self.config.use_msgpack)
        if not msg:
            self.stats["errors"] += 1
            if self.metrics.enabled:
                self.metrics.record_error("parse_failed")
            return

        tf = self.parser.get_timeframe(msg)
        is_forming = self.parser.is_forming(msg)
        bar = self.parser.to_bar(msg)
        sdi_forces = self.parser.to_sdi_forces(msg)

        fatman_engine = self.fatman_factory.get(tf)
        snapshot = fatman_engine.process_sdi_forces(bar, sdi_forces)
        snapshot.capture_latency_ms = int((time.perf_counter() - start_time) * 1000)

        # Get mode from message
        mode = msg.get("mode", "forming" if is_forming else "closed")
        symbol = msg.get("symbol", "GBPUSD")

        # Build stats key: symbol:tf:mode
        stats_key = f"{symbol}:{tf}:{mode}"
        self.stats["last_ea_seen"][stats_key] = time.time()

        # Build JSON-serializable payload for ZMQ
        ref_force = next(iter(snapshot.forces.values())) if snapshot.forces else None
        payload = self._snapshot_to_dict(snapshot)
        payload.update({
            "symbol": symbol,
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

        if mode == "tick_velocity":
            # Only write tick, don't overwrite forming_m1
            tick_data = self._build_tick_data(msg, bar, sdi_forces, snapshot)
            self.db.write_tick(tick_data)
            self.stats["ticks_written"] += 1
            await self._zmq_publish("ticks.m1", tick_data)
            if self.metrics.enabled:
                self.metrics.record_message_published("ticks.m1")
        elif is_forming:
            self.db.write_forming(tf, snapshot, bar, symbol)
            self.stats["forming_written"] += 1
            await self._zmq_publish(f"forming.{tf}", payload)
            if self.metrics.enabled:
                self.metrics.record_message_published(f"forming.{tf}")
        else:
            self.db.write_closed(tf, snapshot, bar, symbol)
            self.stats["closed_written"] += 1
            await self._zmq_publish(f"closed.{tf}", payload)
            if self.metrics.enabled:
                self.metrics.record_message_published(f"closed.{tf}")

        queue_item = {
            "tf": tf,
            "is_forming": is_forming,
            "mode": mode,
            "symbol": symbol,
            "snapshot": payload,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if self.queue is not None:
            self.queue.push(queue_item)

        # Write to Shared Memory Ring Buffer
        if self.shm:
            try:
                if MSGPACK_AVAILABLE:
                    shm_data = msgpack.packb(queue_item, use_bin_type=True)
                else:
                    shm_data = json.dumps(queue_item, separators=(",", ":")).encode()
                self.shm.write(shm_data)
            except Exception as e:
                logging.warning(f"SHM write failed: {e}")

    def _build_tick_data(self, msg: dict, bar: Bar, sdi_forces: Dict, snapshot: ForcesSnapshot) -> dict:
        forces = snapshot.forces

        # Use monotonic tick timestamp to avoid collisions within same second
        now_ms = int(time.time() * 1000)
        tick_ms = max(now_ms, self._last_tick_ms + 1)
        self._last_tick_ms = tick_ms

        bid = float(msg.get("bid", bar.close))
        ask = float(msg.get("ask", bar.close))
        mid = float(msg.get("mid", (bid + ask) / 2.0 if bid and ask else bar.close))
        nb_ticks_window = int(msg.get("nb_ticks_fenetre", 0))

        return {
            "tick_time_ms": tick_ms,
            "bid": bid,
            "ask": ask,
            "mid": mid,
            "spread_points": bar.spread_points,
            **{f"f_{ccy}": forces.get(ccy, CurrencyForce(currency=ccy, value=50, velocity=0, raw_force=0,
                ema_fast=0, ema_slow=0, atr=0, warmup_ok=False, warmup_pct=0)).value for ccy in CURRENCIES},
            **{f"v_{ccy}": float(msg.get(f"vitesse_tick_{ccy}",
                forces.get(ccy, CurrencyForce(currency=ccy, value=50, velocity=0, raw_force=0,
                    ema_fast=0, ema_slow=0, atr=0, warmup_ok=False, warmup_pct=0)).velocity)) for ccy in CURRENCIES},
            "nb_ticks_window": nb_ticks_window,
            "fatman_version": FATMAN_VERSION,
        }

    def _snapshot_to_dict(self, snapshot: ForcesSnapshot) -> dict:
        return {
            "bar_time": snapshot.bar_time,
            "bar_time_utc": snapshot.bar_time_utc,
            "fatman_version": snapshot.fatman_version,
            "capture_latency_ms": snapshot.capture_latency_ms,
            "forces": {
                ccy: {
                    "value": f.value,
                    "velocity": f.velocity,
                    "raw_force": f.raw_force,
                    "ema_fast": f.ema_fast,
                    "ema_slow": f.ema_slow,
                    "atr": f.atr,
                    "warmup_ok": f.warmup_ok,
                    "warmup_pct": f.warmup_pct,
                    "gap_flag": f.gap_flag,
                    "gap_type": f.gap_type,
                    "event_tag": f.event_tag,
                    "regime": f.regime,
                    "regime_prob": getattr(f, 'regime_prob', 0.25),
                    "context_score": f.context_score,
                    "signal_id": f.signal_id,
                    "signal_conf": f.signal_conf,
                    "kalman_level": getattr(f, 'kalman_level', 0.0),
                    "kalman_gain": getattr(f, 'kalman_gain', 0.0),
                    "hp_trend": getattr(f, 'hp_trend', 0.0),
                    "cycle": getattr(f, 'cycle', 0.0),
                    "noise": getattr(f, 'noise', 0.0),
                    "force_q10": getattr(f, 'force_q10', None),
                    "force_q90": getattr(f, 'force_q90', None),
                    "pelt_break_age": getattr(f, 'pelt_break_age', None),
                    "git_sha": getattr(f, 'git_sha', ''),
                    "param_hash": getattr(f, 'param_hash', ''),
                    "data_fingerprint": getattr(f, 'data_fingerprint', ''),
                }
                for ccy, f in snapshot.forces.items()
            },
        }

    async def _zmq_publish(self, topic: str, data: Any):
        if self.zmq_pub:
            try:
                if self.config.use_msgpack and MSGPACK_AVAILABLE:
                    msg = msgpack.packb(data, default=str, use_bin_type=True)
                else:
                    msg = json.dumps(data, default=str, separators=(",", ":")).encode("utf-8")
                await self.zmq_pub.send_multipart([
                    topic.encode("utf-8"),
                    msg,
                ], flags=zmq.NOBLOCK)
            except zmq.Again:
                pass
            except Exception as e:
                logging.error(f"ZMQ publish error: {e}")

    async def _flush_loop(self):
        while self.running:
            await asyncio.sleep(self.config.queue_flush_interval_ms / 1000)
            try:
                self.db.commit()
            except Exception as e:
                logging.error(f"DB commit error: {e}")

    async def _stats_loop(self):
        while self.running:
            await asyncio.sleep(self.config.stats_interval_sec)
            self._log_stats()

    async def _queue_drain_loop(self):
        if self.queue is None:
            return
        while self.running:
            await asyncio.sleep(5)
            if self.queue.pending_count() > 0:
                batch = self.queue.pop_batch(100)
                for item in batch:
                    pass  # Already persisted, just drain

    def _log_stats(self):
        uptime = time.time() - self.stats["start_time"]
        self.stats["queue_pending"] = self.queue.pending_count() if self.queue else 0

        if self.metrics.enabled:
            self.metrics.set_queue_size(self.stats["queue_pending"])

        logger.info(
            f"STATS | Up: {uptime:.0f}s | Msgs: {self.stats['messages_received']} "
            f"| Forming: {self.stats['forming_written']} | Closed: {self.stats['closed_written']} "
            f"| Ticks: {self.stats['ticks_written']} | Queue: {self.stats['queue_pending']} "
            f"| Errors: {self.stats['errors']} | EAs: {len(self.stats['last_ea_seen'])}"
        )

    def stop(self):
        self.running = False
        self.db.commit(force=True)
        self.db.close()
        if self.zmq_pub:
            self.zmq_pub.close()
        self.zmq_ctx.term()
        if self.shm:
            self.shm.close()
        if self.config_watcher:
            asyncio.create_task(self.config_watcher.stop())
        logger.info("Bridge v1.1 stopped")


# ──────────────────────────────────────────────────────────────────────────────
# ENTRY POINT
# ──────────────────────────────────────────────────────────────────────────────

def setup_logging():
    # Root logger at INFO, but suppress noisy connection logs
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    
    # Reduce verbosity for specific loggers
    logging.getLogger("asyncio").setLevel(logging.WARNING)
    logging.getLogger("zmq").setLevel(logging.WARNING)
    
    # Connection logs at DEBUG to avoid spam (rate-limited in handler anyway)
    bridge_logger = logging.getLogger("v10_bridge_v11")
    bridge_logger.setLevel(logging.INFO)


async def main():
    setup_logging()

    config = BridgeConfig()

    for path in [config.db_forming_path, config.db_closed_path, config.db_ticks_path]:
        if not Path(path).exists():
            logger.error(f"DB not found: {path} — run v10_init_dbs.py first")
            return 1

    bridge = V10BridgeV11(config)

    # Windows-compatible signal handling
    if sys.platform != "win32":
        try:
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, bridge.stop)
        except (NotImplementedError, RuntimeError):
            pass

    try:
        await bridge.start()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        logger.error(f"Bridge fatal error: {e}")
        return 1

    return 0


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    exit(exit_code)
