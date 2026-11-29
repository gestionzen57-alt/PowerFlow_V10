"""Isolated pre-opening audit. Never imports an execution module or starts Cortex.

Run with -B. Source is a dedicated checkout; production DBs are schema-only,
opened mode=ro/query_only. All writable paths are beneath --out.
"""
import argparse
import asyncio
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone

os.environ['V9_EXECUTION_ENABLED'] = '0'
sys.dont_write_bytecode = True
for name in ('MetaTrader5', 'ib_insync', 'ibapi'):
    sys.modules[name] = None

def utc():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')

def log(label, value):
    print(f'[{utc()}] {label}: {value}', flush=True)

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

def sql(db, statement):
    log('SQL DB', db)
    log('SQL', statement)
    with contextlib.closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as conn:
        conn.execute('PRAGMA query_only=ON')
        cursor = conn.execute(statement)
        log('COLUMNS', json.dumps([col[0] for col in cursor.description]))
        rows = cursor.fetchall()
        log('ROWS', json.dumps(rows, ensure_ascii=False))
        return rows

def schema_copy(prod, target):
    with contextlib.closing(sqlite3.connect(prod.as_uri() + '?mode=ro', uri=True)) as source:
        source.execute('PRAGMA query_only=ON')
        rows = source.execute("SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 ELSE 2 END,name").fetchall()
    ddl = '\n'.join(row[2] + ';' for row in rows)
    target.with_suffix('.schema.sql').write_text(ddl, encoding='utf-8')
    with contextlib.closing(sqlite3.connect(target)) as dest:
        dest.executescript(ddl)
    log('SCHEMA_ONLY_COPY', json.dumps({'source_uri': prod.as_uri() + '?mode=ro', 'target': str(target), 'objects': len(rows)}))

async def bridge_probe(bridge_module, health, root, out):
    data = out / 'data'
    data.mkdir()
    paths = {key: data / name for key, name in [('forming', 'v10_forming.db'), ('closed', 'v10_closed.db'), ('ticks', 'v10_ticks_m1.db')]}
    for key, target in paths.items():
        schema_copy(root / 'data' / target.name, target)
    sql(paths['ticks'], "SELECT sql FROM sqlite_master WHERE name='ticks_m1_template'")
    cfg = bridge_module.BridgeConfig(
        tcp_host='127.0.0.1', tcp_port=0, zmq_pub_port=0,
        db_forming_path=str(paths['forming']), db_closed_path=str(paths['closed']),
        db_ticks_path=str(paths['ticks']), queue_dir=str(out / 'queue'),
        shm_enabled=False, otel_enabled=False, config_watch_enabled=False, use_msgpack=False,
    )
    bridge = bridge_module.V10BridgeV11(cfg)
    # Use real handlers/flush/publication, with OS-assigned loopback ports.
    bridge.zmq_pub = bridge.zmq_ctx.socket(bridge_module.zmq.PUB)
    pub_port = bridge.zmq_pub.bind_to_random_port('tcp://127.0.0.1')
    sub = bridge.zmq_ctx.socket(bridge_module.zmq.SUB)
    sub.setsockopt(bridge_module.zmq.SUBSCRIBE, b'')
    sub.connect(f'tcp://127.0.0.1:{pub_port}')
    server = await asyncio.start_server(bridge._handle_ea_connection, '127.0.0.1', 0)
    tcp_port = server.sockets[0].getsockname()[1]
    bridge.running = True
    flush = asyncio.create_task(bridge._flush_loop())
    log('ISOLATION', json.dumps({'tcp': tcp_port, 'zmq': pub_port, 'config': vars(cfg), 'execution_enabled': os.environ['V9_EXECUTION_ENABLED'], 'broker_modules_blocked': ['MetaTrader5', 'ib_insync', 'ibapi']}, default=str))
    await asyncio.sleep(0.3)
    minute = int(datetime.now(timezone.utc).timestamp()) // 60 * 60
    base = dict(symbol='GBPUSD', timeframe='M1', bar_time=minute, bar_close_time=minute + 60,
                server_time=minute + 5, capture_time=minute + 5, shift=0, is_closed_bar=False,
                open=1.25, high=1.251, low=1.249, close=1.2501, bid=1.25, ask=1.2501,
                mid=1.25005, spread_points=10, tick_volume=1,
                **{f'force_{ccy}': 40.0 + i for i, ccy in enumerate(bridge_module.CURRENCIES)})
    messages = [
        ('closed', dict(base, snapshot_id='audit-closed', bar_time=minute - 60, bar_close_time=minute, shift=1, is_closed_bar=True)),
        ('forming', dict(base, snapshot_id='audit-forming')),
        ('tick1', dict(base, snapshot_id='audit-tick1', mode='tick_velocity', server_time=minute + 10, capture_time=minute + 10, spread_points=11, force_gbp=61.0, nb_ticks_fenetre=1)),
        ('tick2', dict(base, snapshot_id='audit-tick2', mode='tick_velocity', server_time=minute + 20, capture_time=minute + 20, spread_points=22, force_gbp=72.0, nb_ticks_fenetre=2)),
    ]
    (out / 'input.json').write_text(json.dumps(messages, indent=2), encoding='utf-8')
    tick_counts = []
    topics = []
    try:
        for label, message in messages:
            log('SEND ' + label, json.dumps(message, sort_keys=True))
            reader, writer = await asyncio.open_connection('127.0.0.1', tcp_port)
            writer.write(json.dumps(message).encode())
            await writer.drain()
            writer.write_eof()
            await asyncio.wait_for(reader.read(), timeout=5)
            writer.close()
            await writer.wait_closed()
            for _ in range(1 if label == 'closed' else 2):
                topic, payload = await asyncio.wait_for(sub.recv_multipart(), timeout=5)
                topics.append(topic.decode())
                log('ZMQ topic', topic.decode())
                log('ZMQ payload', payload.decode())
            await asyncio.sleep(0.15)  # actual flush loop commits to SQLite
            rows = sql(paths['ticks'], 'SELECT tick_time_ms,spread_points,f_gbp FROM ticks_m1_template ORDER BY tick_time_ms')
            tick_counts.append(len(rows))
        closed = sql(paths['closed'], "SELECT symbol,bar_time,bar_close_time,is_forming,close,f_gbp FROM closed_m1 WHERE symbol='GBPUSD'")
        forming = sql(paths['forming'], "SELECT symbol,bar_time,bar_close_time,is_forming,close,f_gbp FROM forming_m1 WHERE symbol='GBPUSD'")
        final = sql(paths['ticks'], 'SELECT COUNT(*) AS row_count,COUNT(DISTINCT tick_time_ms) AS distinct_keys,MIN(spread_points),MAX(spread_points) FROM ticks_m1_template')
        log('STATS', json.dumps(bridge.stats, sort_keys=True))
        assert len(closed) == len(forming) == 1
        assert topics == ['closed.m1','forming.m1','ticks.m1','forming.m1','ticks.m1','forming.m1','ticks.m1']
        assert tick_counts == [0,1,1,1], tick_counts
        assert final == [(1,1,22,22)], final
        assert bridge.stats['errors'] == 0
        log('REPRODUCTION ticks', 'CONFIRMED: forming also creates a tick; tick1 replaces forming, tick2 replaces tick1; 3 publications/3 write counters but 1 persisted row.')
        # Empty real PUB: no messages sent during check; no mocks in check_zmq.
        idle_ctx = bridge_module.zmq.Context()
        idle = idle_ctx.socket(bridge_module.zmq.PUB)
        idle_port = idle.bind_to_random_port('tcp://127.0.0.1')
        health.ZMQ_PORT = idle_port
        before = time.perf_counter()
        result = await asyncio.to_thread(health.check_zmq)
        log('HEALTH idle PUB result', repr(result))
        log('HEALTH idle PUB elapsed_ms', round((time.perf_counter()-before)*1000,3))
        assert result[0] is True and 'No messages yet' in result[1]
        idle.close(linger=0)
        idle_ctx.term()
        # Reserve an OS port without listen: connection cannot succeed.
        with socket.socket() as reserved:
            reserved.bind(('127.0.0.1', 0))
            health.ZMQ_PORT = reserved.getsockname()[1]
            log('HEALTH endpoint', f'127.0.0.1:{health.ZMQ_PORT}, reserved TCP port, NOT listening, no ZMQ publisher')
            before = time.perf_counter()
            result = await asyncio.to_thread(health.check_zmq)
            log('HEALTH absent PUB result', repr(result))
            log('HEALTH absent PUB elapsed_ms', round((time.perf_counter()-before)*1000,3))
            assert result[0] is True
            # Run full original main, pointing every resource to test copy.
            health.BRIDGE_PORT = tcp_port
            health.DB_FORMING, health.DB_CLOSED, health.DB_TICKS = (str(paths[key]) for key in ('forming','closed','ticks'))
            health.EA_SOURCE = str(Path(bridge_module.__file__).parents[2] / 'ea/V10_EA.mq4')
            health.EA_COMPILED = str(Path(bridge_module.__file__).parents[2] / 'ea/V10_EA.ex4')
            log('HEALTH main BEGIN', 'all original checks, isolated paths/ports; ZeroMQ publisher absent')
            exit_code = await asyncio.to_thread(health.main)
            log('HEALTH main RETURN_CODE', exit_code)
            assert exit_code == 0
        return dict(tick_counts=tick_counts, final_tick_sql=final, topics=topics, bridge_errors=bridge.stats['errors'], health_false_positive=True, health_main_return_code=exit_code)
    finally:
        server.close()
        await server.wait_closed()
        bridge.running = False
        flush.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await flush
        sub.close(linger=0)
        bridge.stop()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.source, args.root, args.out = (p.resolve() for p in (args.source,args.root,args.out))
    args.out.mkdir(parents=True, exist_ok=False)
    os.chdir(args.out)
    log('START', {'python':sys.version, 'source':str(args.source), 'cwd':str(Path.cwd())})
    head = subprocess.check_output(['git','-C',str(args.root),'rev-parse','HEAD'], text=True).strip()
    source_head = subprocess.check_output(['git','-C',str(args.source),'rev-parse','HEAD'], text=True).strip()
    log('GIT_SOURCE_HEAD', source_head)
    hashes = {'head_commit':head, 'head_text_sha256':hashlib.sha256(head.encode('ascii')).hexdigest(), 'head_text_convention':'ASCII commit identifier, no CR/LF'}
    for rel in ('ea/V10_EA.ex4','core/v10/v10_bridge_v11.py'):
        original = (args.root / rel).read_bytes()
        copied = (args.source / rel).read_bytes()
        assert copied.replace(b'\r\n', b'\n') == original.replace(b'\r\n', b'\n'), rel
        hashes[rel] = hashlib.sha256(original).hexdigest()
        log('CHECKOUT_BYTES ' + rel, json.dumps({'root_sha256':hashlib.sha256(original).hexdigest(), 'worktree_sha256':hashlib.sha256(copied).hexdigest(), 'identical_bytes':copied==original, 'equal_after_EOL_normalization':True}))
    log('HASHES', json.dumps(hashes, sort_keys=True))
    (args.out / 'hashes.json').write_text(json.dumps(hashes,indent=2),encoding='utf-8')
    code = args.out / 'code'
    for rel in ('core/v10/v10_bridge_v11.py','core/v10/v10_fatman_v21.py','scripts/v10_health_check.py','ea/V10_EA.mq4','ea/V10_EA.ex4'):
        target = code / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        original = args.root / rel
        assert original.read_bytes().replace(b'\r\n', b'\n') == (args.source / rel).read_bytes().replace(b'\r\n', b'\n'), rel
        shutil.copyfile(original, target)
        log('BYTE_EXACT_TEST_COPY ' + rel, hashlib.sha256(target.read_bytes()).hexdigest())
    bridge = load('audit_bridge_v11', code / 'core/v10/v10_bridge_v11.py')
    health = load('audit_health', code / 'scripts/v10_health_check.py')
    summary = asyncio.run(bridge_probe(bridge,health,args.root,args.out))
    log('ASSERTIONS', 'PASS: expected baseline defects reproduced; this is NOT corrected-code acceptance')
    summary.update(utc=utc(), hashes=hashes)
    (args.out / 'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    log('END', 'no broker execution module loaded; no Cortex started; production DB connections schema-only mode=ro')

if __name__ == '__main__':
    main()
