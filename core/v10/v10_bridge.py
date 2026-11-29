#!/usr/bin/env python3
"""
v10_bridge.py — V10 Capture Bridge
Architecture : GBPUSD unique, 8 TFs, 1 port (31685), ZeroMQ PUB, 3 DBs
- Asyncio TCP server pour 8 EAs simultanés
- Queue disque persistante (survie crash/restart)
- Fatman Engine v2.0.0 intégré (warmup, gaps, versionning)
- Écriture atomique : forming / closed / ticks_m1
- ZeroMQ PUB pour Cortex Live (push stream < 1ms)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sqlite3
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any

import zmq
import zmq.asyncio

# Imports locaux
import sys
sys.path.insert(0, str(Path(__file__).parent))
from v10_fatman_realtime import (
    FATMAN_VERSION, FATMAN_PARAMS, CURRENCIES,
    Bar, CurrencyForce, ForcesSnapshot,
    FatmanFactoryRT as FatmanFactory, GAP_TYPES, REGIMES,
)

# ──────────────────────────────────────────────────────────────────────────────
# CONFIGURATION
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
    queue_flush_interval_ms: int = 100
    
    # Fatman
    fatman_version: str = FATMAN_VERSION
    fatman_params: dict = None
    
    # Performance
    max_concurrent_eas: int = 10
    batch_write_size: int = 50
    stats_interval_sec: int = 30
    
    def __post_init__(self):
        if self.fatman_params is None:
            self.fatman_params = FATMAN_PARAMS.copy()


# ──────────────────────────────────────────────────────────────────────────────
# QUEUE DISQUE PERSISTANTE (survie crash)
# ──────────────────────────────────────────────────────────────────────────────

class DiskQueue:
    """Queue persistante sur disque (JSONL) pour survivre aux crashes."""
    
    def __init__(self, queue_dir: str, max_size_mb: int = 100):
        self.queue_dir = Path(queue_dir)
        self.queue_dir.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_size_mb * 1024 * 1024
        self.current_file: Optional[Path] = None
        self.current_size = 0
        self._rotate()
    
    def _rotate(self):
        """Nouveau fichier de queue."""
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        self.current_file = self.queue_dir / f"queue_{ts}.jsonl"
        self.current_size = 0
        # Nettoyer vieux fichiers (> 24h)
        for f in self.queue_dir.glob("queue_*.jsonl"):
            try:
                mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc)
                if (datetime.now(timezone.utc) - mtime).total_seconds() > 86400:
                    f.unlink()
            except:
                pass
    
    def push(self, item: dict) -> bool:
        """Ajoute un item à la queue."""
        line = json.dumps(item, separators=(",", ":")) + "\n"
        line_bytes = line.encode("utf-8")
        
        if self.current_size + len(line_bytes) > self.max_bytes:
            self._rotate()
        
        try:
            with open(self.current_file, "ab") as f:
                f.write(line_bytes)
            self.current_size += len(line_bytes)
            return True
        except Exception as e:
            logging.error(f"DiskQueue push failed: {e}")
            return False
    
    def pop_batch(self, max_items: int = 100) -> List[dict]:
        """Récupère et supprime un batch d'items (FIFO)."""
        items = []
        files = sorted(self.queue_dir.glob("queue_*.jsonl"))
        
        for f in files:
            if len(items) >= max_items:
                break
            
            remaining_lines = []
            try:
                with open(f, "r") as fh:
                    for line in fh:
                        if len(items) < max_items:
                            items.append(json.loads(line.strip()))
                        else:
                            remaining_lines.append(line)
                
                # Réécrire le fichier avec les lignes restantes
                if remaining_lines:
                    with open(f, "w") as fh:
                        fh.writelines(remaining_lines)
                else:
                    f.unlink()
                    
            except Exception as e:
                logging.error(f"DiskQueue pop failed for {f}: {e}")
        
        return items
    
    def pending_count(self) -> int:
        """Compte approximatif des items en attente."""
        count = 0
        for f in self.queue_dir.glob("queue_*.jsonl"):
            try:
                with open(f, "r") as fh:
                    count += sum(1 for _ in fh)
            except:
                pass
        return count


# ──────────────────────────────────────────────────────────────────────────────
# GESTIONNAIRE DB (écritures atomiques)
# ──────────────────────────────────────────────────────────────────────────────

class DBManager:
    """Gestion unifiée des 3 DBs avec connexions persistantes."""
    
    def __init__(self, config: BridgeConfig):
        self.config = config
        self.conn_forming: Optional[sqlite3.Connection] = None
        self.conn_closed: Optional[sqlite3.Connection] = None
        self.conn_ticks: Optional[sqlite3.Connection] = None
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
            if name == "forming":
                self.conn_forming = conn
            elif name == "closed":
                self.conn_closed = conn
            else:
                self.conn_ticks = conn
    
    def write_forming(self, tf: str, snapshot: ForcesSnapshot):
        """Écriture forming (INSERT OR REPLACE sur PK)."""
        table = f"forming_{tf}"
        forces = snapshot.forces
        
        # Préparer les valeurs
        vals = {
            "symbol": "GBPUSD",
            "bar_time": snapshot.bar_time,
            "bar_time_utc": snapshot.bar_time_utc,
            "bar_time_broker": snapshot.bar_time,
            "broker_tz": "UTC+3",
            "dst_active": 1,
            "is_forming": 1,
            "open": 0.0, "high": 0.0, "low": 0.0, "close": 0.0,
            "tick_volume": 0, "spread_points": 0,
        }
        
        for ccy in CURRENCIES:
            f = forces.get(ccy)
            vals[f"f_{ccy}"] = f.value if f else 50.0
        
        ref_force = next(iter(forces.values())) if forces else None
        if ref_force:
            vals.update({
                "fatman_gap": ref_force.raw_force,
                "fatman_sigma": 0.0,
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
        
        sql = f"""
        INSERT INTO {table} ({cols}) VALUES ({placeholders})
        ON CONFLICT(symbol, bar_time) DO UPDATE SET {updates}
        """
        
        self.conn_forming.execute(sql, list(vals.values()))
    
    def write_closed(self, tf: str, snapshot: ForcesSnapshot):
        """Écriture closed (INSERT seulement, barres fermées)."""
        table = f"closed_{tf}"
        forces = snapshot.forces
        
        vals = {
            "symbol": "GBPUSD",
            "bar_time": snapshot.bar_time,
            "bar_time_utc": snapshot.bar_time_utc,
            "bar_time_broker": snapshot.bar_time,
            "broker_tz": "UTC+3",
            "dst_active": 1,
            "is_forming": 0,
            "open": 0.0, "high": 0.0, "low": 0.0, "close": 0.0,
            "tick_volume": 0, "spread_points": 0,
        }
        
        for ccy in CURRENCIES:
            f = forces.get(ccy)
            vals[f"f_{ccy}"] = f.value if f else 50.0
        
        ref_force = next(iter(forces.values())) if forces else None
        if ref_force:
            vals.update({
                "fatman_gap": ref_force.raw_force,
                "fatman_sigma": 0.0,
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
        
        sql = f"INSERT INTO {table} ({cols}) VALUES ({placeholders})"
        self.conn_closed.execute(sql, list(vals.values()))
    
    def write_tick(self, tick_data: dict):
        """Écriture tick M1."""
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
        
        sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})"
        self.conn_ticks.execute(sql, vals)
    
    def commit(self):
        for conn in [self.conn_forming, self.conn_closed, self.conn_ticks]:
            if conn:
                conn.commit()
    
    def close(self):
        for conn in [self.conn_forming, self.conn_closed, self.conn_ticks]:
            if conn:
                conn.close()


# ──────────────────────────────────────────────────────────────────────────────
# PARSER MESSAGE EA (format JSON SDI)
# ──────────────────────────────────────────────────────────────────────────────

class EAMessageParser:
    """Parse les messages JSON des EAs MT4 (format SDI)."""
    
    @staticmethod
    def parse(raw_json: str) -> Optional[dict]:
        try:
            msg = json.loads(raw_json)
            
            required = ["symbol", "timeframe", "bar_time", "bar_close_time", 
                       "server_time", "capture_time", "shift", "is_closed_bar",
                       "force_usd", "force_eur", "force_gbp", "force_jpy",
                       "force_cad", "force_chf", "force_aud", "force_nzd"]
            
            for field in required:
                if field not in msg:
                    return None
            
            return msg
        except json.JSONDecodeError:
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
        return msg.get("is_closed_bar", "false").lower() == "false" or msg.get("shift", 1) == 0
    
    @staticmethod
    def get_timeframe(msg: dict) -> str:
        tf = msg.get("timeframe", "").lower()
        tf_map = {
            "m1": "m1", "m5": "m5", "m15": "m15", "m30": "m30",
            "h1": "h1", "h4": "h4", "d1": "d1", "w1": "w1",
        }
        return tf_map.get(tf, "m15")


# ──────────────────────────────────────────────────────────────────────────────
# BRIDGE PRINCIPAL
# ──────────────────────────────────────────────────────────────────────────────

class V10Bridge:
    """Bridge principal V10 - Capture, Fatman, DBs, ZeroMQ."""
    
    def __init__(self, config: BridgeConfig):
        self.config = config
        self.running = False
        
        self.db = DBManager(config)
        self.parser = EAMessageParser()
        self.fatman_factory = FatmanFactory()
        self.queue = DiskQueue(config.queue_dir, config.queue_max_size_mb)
        
        self.zmq_ctx = zmq.asyncio.Context()
        self.zmq_pub: Optional[zmq.asyncio.Socket] = None
        
        self.stats = {
            "messages_received": 0,
            "forming_written": 0,
            "closed_written": 0,
            "ticks_written": 0,
            "queue_pending": 0,
            "errors": 0,
            "start_time": time.time(),
            "last_ea_seen": {},
        }
        
        self.pending_writes = []
        self.last_flush = time.time()
        self.last_stats = time.time()
    
    async def start(self):
        self.running = True
        
        self.zmq_pub = self.zmq_ctx.socket(zmq.PUB)
        self.zmq_pub.bind(f"tcp://*:{self.config.zmq_pub_port}")
        logging.info(f"ZeroMQ PUB bound on port {self.config.zmq_pub_port}")
        
        server = await asyncio.start_server(
            self._handle_ea_connection,
            self.config.tcp_host,
            self.config.tcp_port,
            limit=65536,
        )
        
        logging.info(f"V10 Bridge listening on {self.config.tcp_host}:{self.config.tcp_port}")
        logging.info(f"Fatman: {self.config.fatman_version} | 8 TFs x 8 currencies")
        
        asyncio.create_task(self._flush_loop())
        asyncio.create_task(self._stats_loop())
        asyncio.create_task(self._queue_drain_loop())
        
        async with server:
            await server.serve_forever()
    
    async def _handle_ea_connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        peername = writer.get_extra_info("peername")
        ea_id = f"{peername[0]}:{peername[1]}"
        logging.info(f"EA connected: {ea_id}")
        
        self.stats["last_ea_seen"][ea_id] = time.time()
        
        buffer = bytearray()
        
        try:
            while self.running:
                line = await reader.readline()
                if not line:
                    break
                
                buffer.extend(line)
                
                while b"\n" in buffer:
                    line_end = buffer.index(b"\n")
                    json_line = buffer[:line_end].decode("utf-8").strip()
                    buffer = buffer[line_end + 1:]
                    
                    if json_line:
                        await self._process_message(json_line, ea_id)
                        self.stats["messages_received"] += 1
                        self.stats["last_ea_seen"][ea_id] = time.time()
        
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logging.error(f"EA {ea_id} error: {e}")
            self.stats["errors"] += 1
        finally:
            writer.close()
            await writer.wait_closed()
            logging.info(f"EA disconnected: {ea_id}")
    
    async def _process_message(self, json_line: str, ea_id: str):
        start_time = time.perf_counter()
        
        msg = self.parser.parse(json_line)
        if not msg:
            self.stats["errors"] += 1
            return
        
        tf = self.parser.get_timeframe(msg)
        is_forming = self.parser.is_forming(msg)
        bar = self.parser.to_bar(msg)
        sdi_forces = self.parser.to_sdi_forces(msg)
        
        fatman_engine = self.fatman_factory.get(tf)
        snapshot = fatman_engine.process_sdi_forces(bar, sdi_forces)
        snapshot.capture_latency_ms = int((time.perf_counter() - start_time) * 1000)
        
        if is_forming:
            self.db.write_forming(tf, snapshot)
            self.stats["forming_written"] += 1
            await self._zmq_publish(f"forming.{tf}", snapshot)
        else:
            self.db.write_closed(tf, snapshot)
            self.stats["closed_written"] += 1
            await self._zmq_publish(f"closed.{tf}", snapshot)
        
        if tf == "m1" and is_forming:
            tick_data = self._build_tick_data(bar, sdi_forces, snapshot)
            self.db.write_tick(tick_data)
            self.stats["ticks_written"] += 1
            await self._zmq_publish("ticks.m1", tick_data)
        
        self.queue.push({
            "tf": tf,
            "is_forming": is_forming,
            "snapshot": self._snapshot_to_dict(snapshot),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
    
    def _build_tick_data(self, bar: Bar, sdi_forces: Dict, snapshot: ForcesSnapshot) -> dict:
        forces = snapshot.forces
        return {
            "tick_time_ms": bar.bar_time * 1000,
            "bid": 0.0, "ask": 0.0, "mid": 0.0,
            "spread_points": bar.spread_points,
            **{f"f_{ccy}": forces.get(ccy, CurrencyForce(currency=ccy, value=50, velocity=0, raw_force=0, 
                ema_fast=0, ema_slow=0, atr=0, warmup_ok=False, warmup_pct=0)).value for ccy in CURRENCIES},
            **{f"v_{ccy}": forces.get(ccy, CurrencyForce(currency=ccy, value=50, velocity=0, raw_force=0,
                ema_fast=0, ema_slow=0, atr=0, warmup_ok=False, warmup_pct=0)).velocity for ccy in CURRENCIES},
            "nb_ticks_window": 0,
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
                    "context_score": f.context_score,
                    "signal_id": f.signal_id,
                    "signal_conf": f.signal_conf,
                }
                for ccy, f in snapshot.forces.items()
            },
        }
    
    async def _zmq_publish(self, topic: str, data: Any):
        if self.zmq_pub:
            try:
                msg = json.dumps(data, default=str, separators=(",", ":"))
                await self.zmq_pub.send_multipart([
                    topic.encode("utf-8"),
                    msg.encode("utf-8"),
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
        while self.running:
            await asyncio.sleep(5)
            if self.queue.pending_count() > 0:
                batch = self.queue.pop_batch(100)
                for item in batch:
                    pass
    
    def _log_stats(self):
        uptime = time.time() - self.stats["start_time"]
        self.stats["queue_pending"] = self.queue.pending_count()
        
        logging.info(
            f"STATS | Up: {uptime:.0f}s | Msgs: {self.stats['messages_received']} "
            f"| Forming: {self.stats['forming_written']} | Closed: {self.stats['closed_written']} "
            f"| Ticks: {self.stats['ticks_written']} | Queue: {self.stats['queue_pending']} "
            f"| Errors: {self.stats['errors']} | EAs: {len(self.stats['last_ea_seen'])}"
        )
    
    def stop(self):
        self.running = False
        self.db.commit()
        self.db.close()
        if self.zmq_pub:
            self.zmq_pub.close()
        self.zmq_ctx.term()
        logging.info("Bridge stopped")


# ──────────────────────────────────────────────────────────────────────────────
# ENTRY POINT
# ──────────────────────────────────────────────────────────────────────────────

def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%H:%M:%S",
    )


async def main():
    setup_logging()
    
    config = BridgeConfig()
    
    for path in [config.db_forming_path, config.db_closed_path, config.db_ticks_path]:
        if not Path(path).exists():
            logging.error(f"DB not found: {path} — run v10_init_dbs.py first")
            return 1
    
    bridge = V10Bridge(config)
    
    # Windows-compatible signal handling
    import sys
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
        logging.error(f"Bridge fatal error: {e}")
        return 1
    
    return 0


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    exit(exit_code)