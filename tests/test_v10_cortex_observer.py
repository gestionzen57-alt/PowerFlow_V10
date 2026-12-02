#!/usr/bin/env python3
"""
test_v10_cortex_observer.py — Isolated unit tests for Cortex Observer (Zone 1, Vase 4)
Obligations:
- tmp_path databases, 0 network, 0 real DB, 0 real ZMQ
- Test observe_only isolation (0 paper/strategy/embedding/order)
- Test (symbol, tf) cloistering (TF IDENTITY)
- Test 3 context detections + macro_tag
- Memory endurance test (5000 bars: deques bounded + JSONL rotation)
"""

from __future__ import annotations

import json
import logging
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import quantiles

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.v10.v10_cortex_observer import (
    CortexObserver,
    ObserverConfig,
    MacroTagCache,
    RotatingJsonlWriter,
    ObserverContext,
)


# ──────────────────────────────────────────────────────────────────────────────
# FIXTURES
# ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def isolate_cortex_env(tmp_path, monkeypatch):
    import core.v10.v10_cortex_observer as observer_module
    # Historical simulations use fixed dates extending beyond the wall clock.
    monkeypatch.setattr(observer_module, "_utc_now", lambda: 2_000_000_000)
    monkeypatch.setenv("V10_NEWS_LEDGER_PATH", str(tmp_path / "none"))
    monkeypatch.setenv("V10_CORTEX_OUTPUT_DIR", str(tmp_path / "observer"))
    monkeypatch.setenv("V10_CORTEX_BOOTSTRAP_DB", str(tmp_path / "closed.db"))
    monkeypatch.setenv("V10_CORTEX_HEARTBEAT_SEC", "300")
    monkeypatch.setenv("V10_CORTEX_OBSERVE_ONLY", "1")


@pytest.fixture
def tmp_observer_dir(tmp_path):
    """Temporary directory for observer output."""
    return tmp_path / "cortex_observer"


@pytest.fixture
def tmp_news_ledger(tmp_path):
    """Temporary news ledger file."""
    ledger = tmp_path / "v10_news_ledger.json"
    # Create sample ledger with Tier-1, WMR_FIX, ROLLOVER
    data = [
        {
            "event_utc": "2026-12-01T12:30:00Z",
            "currency": "USD",
            "title": "NFP",
            "impact": "High",
            "actual": "200K",
            "forecast": "180K",
            "previous": "150K",
            "source": "faireconomy",
        },
        {
            "event_utc": "2026-12-01T15:45:00Z",
            "currency": "USD",
            "title": "WMR_FIX",
            "impact": "High",
            "actual": "",
            "forecast": "",
            "previous": "",
            "source": "fixed_window",
            "window_end_utc": "2026-12-01T16:05:00Z",
        },
        {
            "event_utc": "2026-12-01T21:00:00Z",
            "currency": "USD",
            "title": "ROLLOVER",
            "impact": "High",
            "actual": "",
            "forecast": "",
            "previous": "",
            "source": "fixed_window",
            "window_end_utc": "2026-12-01T23:00:00Z",
        },
    ]
    ledger.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return ledger


@pytest.fixture
def config(tmp_observer_dir, tmp_news_ledger):
    """Observer config with temp paths."""
    return ObserverConfig(
        output_dir=str(tmp_observer_dir),
        news_ledger_path=str(tmp_news_ledger),
        history_maxlen=200,
        symbols=["GBPUSD", "EURUSD"],
        jsonl_max_size_mb=1,  # Small for testing rotation
        jsonl_daily_rotation=False,  # Disable daily for test control
        log_level="DEBUG",
        observe_only=True,
    )


@pytest.fixture
def observer(config):
    """Create observer instance."""
    obs = CortexObserver(config)
    yield obs
    obs.stop()


def test_future_close_rejected_without_blocking_next_bar(observer, monkeypatch):
    import core.v10.v10_cortex_observer as observer_module
    now = 1_800_000_000
    monkeypatch.setattr(observer_module, "_utc_now", lambda: now)
    forces = {currency: {"value": 50} for currency in observer_module.CURRENCIES}
    assert observer.process_closed_bar("GBPUSD", "m1", now + 121, 1.3, forces) is None
    assert ("GBPUSD", "m1") not in observer.last_bar_time
    observer.process_closed_bar("GBPUSD", "m1", now, 1.3, forces)
    assert observer.last_bar_time[("GBPUSD", "m1")] == now


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: MACRO TAG CACHE
# ──────────────────────────────────────────────────────────────────────────────

def test_macro_cache_loads_ledger(tmp_news_ledger):
    """MacroTagCache loads ledger and returns tags."""
    cache = MacroTagCache(str(tmp_news_ledger), window_min=15)

    # Tier-1 event at 12:30 UTC
    bar_time = int(datetime(2026, 12, 1, 12, 30, tzinfo=timezone.utc).timestamp())
    tag = cache.get_macro_tag(bar_time)
    assert tag == "TIER1"

    # WMR_FIX window 15:45-16:05
    bar_time = int(datetime(2026, 12, 1, 15, 50, tzinfo=timezone.utc).timestamp())
    tag = cache.get_macro_tag(bar_time)
    assert tag == "WMR_FIX"

    # ROLLOVER window 21:00-23:00
    bar_time = int(datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc).timestamp())
    tag = cache.get_macro_tag(bar_time)
    assert tag == "ROLLOVER"

    # Outside windows
    bar_time = int(datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc).timestamp())
    tag = cache.get_macro_tag(bar_time)
    assert tag is None


def test_macro_cache_tolerates_missing_file(tmp_path):
    """MacroTagCache handles missing file gracefully."""
    missing = tmp_path / "missing.json"
    cache = MacroTagCache(str(missing))
    assert cache.get_macro_tag(1796119200) is None
    assert cache.reload_errors == 1


def test_macro_cache_tolerates_corrupt_json(tmp_path):
    """MacroTagCache handles corrupt JSON gracefully."""
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not valid json}", encoding="utf-8")
    cache = MacroTagCache(str(corrupt))
    assert cache.get_macro_tag(1796119200) is None
    assert cache.reload_errors == 1


def test_macro_cache_reloads_on_mtime_change(tmp_news_ledger, monkeypatch):
    import os
    import core.v10.v10_cortex_observer as module
    now = [100.0]
    monkeypatch.setattr(module.time, 'monotonic', lambda: now[0])
    """MacroTagCache reloads when file mtime changes."""
    cache = MacroTagCache(str(tmp_news_ledger), window_min=15)

    # Initial load
    bar_time = int(datetime(2026, 12, 1, 12, 30, tzinfo=timezone.utc).timestamp())
    assert cache.get_macro_tag(bar_time) == "TIER1"

    # Modify file
    previous = tmp_news_ledger.stat()
    data = [{"event_utc": "2026-12-01T13:30:00Z", "currency": "USD", "title": "CPI", "impact": "High", "source": "faireconomy"}]
    tmp_news_ledger.write_text(json.dumps(data), encoding="utf-8")

    os.utime(tmp_news_ledger, ns=(previous.st_atime_ns, previous.st_mtime_ns + 2_000_000_000))
    assert cache.get_macro_tag(bar_time) == "TIER1"  # poll interval still open
    now[0] += 5
    assert cache.get_macro_tag(bar_time) is None
    assert cache.get_macro_tag(bar_time + 3600) == "TIER1"


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: ROTATING JSONL WRITER
# ──────────────────────────────────────────────────────────────────────────────

def test_jsonl_writer_creates_file(tmp_observer_dir):
    """RotatingJsonlWriter creates and writes to file."""
    writer = RotatingJsonlWriter(str(tmp_observer_dir), max_size_mb=10, daily_rotation=False)
    writer.write('{"test": 1}')
    writer.write('{"test": 2}')

    files = list(tmp_observer_dir.glob("*.jsonl"))
    assert len(files) == 1
    writer.close()
    content = files[0].read_text(encoding="utf-8").strip().split("\n")
    assert len(content) == 2
    assert json.loads(content[0])["test"] == 1
    assert json.loads(content[1])["test"] == 2


def test_jsonl_writer_rotates_on_size(tmp_observer_dir):
    """RotatingJsonlWriter rotates when size exceeded."""
    writer = RotatingJsonlWriter(str(tmp_observer_dir), max_size_mb=0.001, daily_rotation=False)  # ~1KB

    # Write enough to trigger rotation
    for i in range(200):
        writer.write(json.dumps({"idx": i, "data": "x" * 50}))
    writer.close()

    files = list(tmp_observer_dir.glob("*.jsonl"))
    assert len(files) >= 2  # At least one rotation


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: OBSERVER ISOLATION (observe_only=True)
# ──────────────────────────────────────────────────────────────────────────────

def test_observe_only_no_heavy_init(observer):
    """Observer initializes without paper/strategy/embedding deps."""
    # Observer has no strategies, no paper ledger, no embeddings
    assert not hasattr(observer, "strategies")
    assert not hasattr(observer, "paper_ledger")
    assert not hasattr(observer, "bayesian")
    assert not hasattr(observer, "sizer")
    assert not hasattr(observer, "cot_logger")
    assert observer.config.observe_only is True


def test_observer_no_decision_engine(observer):
    """Observer has no decision-making capability."""
    # No _make_decision, no _execute_paper_trade, no risk_shield
    assert not hasattr(observer, "_make_decision")
    assert not hasattr(observer, "_execute_paper_trade")
    assert not hasattr(observer, "risk_shield")


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: TF IDENTITY CLOISTERING
# ──────────────────────────────────────────────────────────────────────────────

def test_tf_identity_isolation(observer):
    """Each (symbol, tf) has isolated history deques."""
    symbol = "GBPUSD"
    bar_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    # Feed M15 bar
    forces_m15 = {c: {"value": 50.0 + i} for i, c in enumerate(observer.CURRENCIES)}
    ctx1 = observer.process_closed_bar(symbol, "m15", bar_time, 1.2500, forces_m15, 100, "v2.1.0")

    # Feed H1 bar (different TF)
    forces_h1 = {c: {"value": 60.0 + i} for i, c in enumerate(observer.CURRENCIES)}
    ctx2 = observer.process_closed_bar(symbol, "h1", bar_time + 3600, 1.2510, forces_h1, 200, "v2.1.0")

    # Histories must be separate
    m15_gbp = list(observer.force_history[symbol]["m15"]["gbp"])
    h1_gbp = list(observer.force_history[symbol]["h1"]["gbp"])

    assert len(m15_gbp) == 1
    assert len(h1_gbp) == 1
    assert m15_gbp[0] == 52.0  # gbp is index 2
    assert h1_gbp[0] == 62.0


def test_symbol_isolation(observer):
    """Different symbols have isolated histories."""
    bar_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    forces = {c: {"value": 50.0 + i} for i, c in enumerate(observer.CURRENCIES)}

    observer.process_closed_bar("GBPUSD", "m15", bar_time, 1.2500, forces, 100)
    observer.process_closed_bar("EURUSD", "m15", bar_time, 1.1000, forces, 100)

    gbpusd_hist = list(observer.force_history["GBPUSD"]["m15"]["gbp"])
    eurusd_hist = list(observer.force_history["EURUSD"]["m15"]["eur"])

    assert len(gbpusd_hist) == 1
    assert len(eurusd_hist) == 1


def test_history_bounded_deque(observer):
    """History deques respect maxlen (bounded memory)."""
    symbol = "GBPUSD"
    tf = "m15"
    base_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    # Feed more bars than maxlen (200) with varying values per currency
    for i in range(250):
        forces = {c: {"value": 50.0 + idx + (i % 10)} for idx, c in enumerate(observer.CURRENCIES)}
        observer.process_closed_bar(symbol, tf, base_time + i * 900, 1.2500 + i * 0.0001, forces, 100)

    gbp_hist = list(observer.force_history[symbol][tf]["gbp"])
    assert len(gbp_hist) == observer.config.history_maxlen  # 200
    # gbp is index 2 in CURRENCIES, so value = 50 + 2 + (i % 10) = 52 + (i % 10)
    # Last i = 249, 249 % 10 = 9, so value = 52 + 9 = 61
    assert gbp_hist[-1] == 61.0


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: CONTEXT DETECTION
# ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def ready_direct_samples(monkeypatch):
    # The numerical tests supply synthetic, already warmed indicator samples.
    process = CortexObserver.process_closed_bar

    def process_ready(self, *args, **kwargs):
        kwargs.setdefault("warmup_ok", 1)
        return process(self, *args, **kwargs)

    monkeypatch.setattr(CortexObserver, "process_closed_bar", process_ready)


def create_forces(base: float = 50.0, spread: float = 10.0) -> dict[str, dict[str, float]]:
    """Create forces dict with controllable spread."""
    # Spread currencies around base
    offsets = [-3, -2, -1, 0, 1, 2, 3, 4]  # 8 currencies
    currencies = ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]
    return {c: {"value": base + o * spread / 4, "warmup_ok": True} for c, o in zip(currencies, offsets)}


def test_dynamic_extreme_detection(observer):
    """Detects GBP/USD at P10/P90 extremes."""
    symbol = "GBPUSD"
    tf = "m15"
    base_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    # Feed 20 bars with GBP around 50, USD around 50
    for i in range(20):
        forces = create_forces(base=50.0 + i % 3, spread=10.0)
        observer.process_closed_bar(symbol, tf, base_time + i * 900, 1.2500, forces, 100)

    # Now push GBP to extreme low (P10)
    forces_extreme = create_forces(base=50.0, spread=10.0)
    forces_extreme["gbp"]["value"] = 25.0  # Well below P10 (~35)
    forces_extreme["usd"]["value"] = 75.0  # Well above P90 (~65)

    ctx = observer.process_closed_bar(symbol, tf, base_time + 20 * 900, 1.2400, forces_extreme, 100)

    assert ctx is not None
    assert ctx.dynamic_extreme is not None
    extremes = ctx.dynamic_extreme["extremes"]
    assert any(e["currency"] == "GBP" and e["type"] == "P10_LOW" for e in extremes)
    assert any(e["currency"] == "USD" and e["type"] == "P90_HIGH" for e in extremes)
    assert observer.stats["dynamic_extreme_count"] == 1


def test_domino_oceanic_detection(observer):
    """Detects AUD/NZD compressed vs GBP/USD neutral + CAD/JPY diverging."""
    symbol = "GBPUSD"
    tf = "m15"  # In domino_oceanic_tfs
    base_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    # Feed 15 bars with GBP/USD in middle, AUD/NZD varied, CAD/JPY varied
    for i in range(15):
        forces = {
            "usd": {"value": 50 + (i % 5) - 2},  # 48-52
            "eur": {"value": 50 + (i % 5) - 2},
            "gbp": {"value": 50 + (i % 5) - 2},  # 48-52 (neutral)
            "jpy": {"value": 30 + (i % 10)},      # 30-39
            "cad": {"value": 70 + (i % 10)},      # 70-79
            "chf": {"value": 50},
            "aud": {"value": 40 + (i % 20)},      # 40-59
            "nzd": {"value": 40 + (i % 20)},      # 40-59
        }
        observer.process_closed_bar(symbol, tf, base_time + i * 900, 1.2500, forces, 100)

    # Create domino: AUD/NZD both very high (>80%), GBP/USD neutral (~50%), CAD high/JPY low
    forces_domino = {
        "usd": {"value": 50}, "eur": {"value": 50}, "gbp": {"value": 50},
        "jpy": {"value": 30}, "cad": {"value": 80}, "chf": {"value": 50},
        "aud": {"value": 95}, "nzd": {"value": 90},  # Both very high
    }
    ctx = observer.process_closed_bar(symbol, tf, base_time + 15 * 900, 1.2500, forces_domino, 100)

    assert ctx is not None
    assert ctx.domino_oceanic is not None
    assert ctx.domino_oceanic["type"] == "domino_oceanic"
    assert ctx.domino_oceanic["aud_nzd_rank_avg"] > 0.8
    assert 0.3 < ctx.domino_oceanic["gbp_usd_rank_avg"] < 0.7
    assert ctx.domino_oceanic["cad_jpy_rank_diff"] > 0.4


def test_domino_oceanic_skips_wrong_tf(observer):
    """Domino oceanic only triggers on configured TFs."""
    symbol = "GBPUSD"
    tf = "m1"  # NOT in domino_oceanic_tfs
    base_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    for i in range(15):
        forces = create_forces(base=50.0, spread=15.0)
        observer.process_closed_bar(symbol, tf, base_time + i * 60, 1.2500, forces, 100)

    forces_domino = {
        "usd": {"value": 50}, "eur": {"value": 50}, "gbp": {"value": 50},
        "jpy": {"value": 30}, "cad": {"value": 80}, "chf": {"value": 50},
        "aud": {"value": 90}, "nzd": {"value": 85},
    }
    ctx = observer.process_closed_bar(symbol, tf, base_time + 15 * 60, 1.2500, forces_domino, 100)

    # Should not detect domino on M1
    assert ctx is None or ctx.domino_oceanic is None


def test_basket_node_detection(observer):
    """Detects basket compression (< 4pts spread)."""
    symbol = "GBPUSD"
    tf = "m15"
    base_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    # Feed 10 bars first
    for i in range(10):
        forces = create_forces(base=50.0, spread=10.0)
        observer.process_closed_bar(symbol, tf, base_time + i * 900, 1.2500, forces, 100)

    # Now compress all 8 currencies within 3.5 pts
    forces_compressed = {c: {"value": 50.0 + (i % 4) * 0.8} for i, c in enumerate(observer.CURRENCIES)}
    ctx = observer.process_closed_bar(symbol, tf, base_time + 10 * 900, 1.2500, forces_compressed, 100)

    assert ctx is not None
    assert ctx.basket_node is not None
    assert ctx.basket_node["type"] == "basket_node"
    assert ctx.basket_node["spread_pts"] < 4.0
    assert ctx.basket_node["count"] == 8


def test_basket_node_not_triggered_when_spread_wide(observer):
    """Basket node not triggered when spread >= threshold."""
    symbol = "GBPUSD"
    tf = "m15"
    base_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    for i in range(10):
        forces = create_forces(base=50.0, spread=10.0)
        observer.process_closed_bar(symbol, tf, base_time + i * 900, 1.2500, forces, 100)

    # Wide spread (10 pts)
    forces_wide = create_forces(base=50.0, spread=15.0)
    ctx = observer.process_closed_bar(symbol, tf, base_time + 10 * 900, 1.2500, forces_wide, 100)

    assert ctx is None or ctx.basket_node is None


def test_macro_tag_join(observer, tmp_news_ledger):
    """Macro tag attached to context from news ledger."""
    symbol = "GBPUSD"
    tf = "m15"
    # NFP at 12:30 UTC
    bar_time = int(datetime(2026, 12, 1, 12, 30, tzinfo=timezone.utc).timestamp())

    # Feed enough bars for dynamic_extreme
    for i in range(20):
        forces = create_forces(base=50.0, spread=10.0)
        observer.process_closed_bar(symbol, tf, bar_time - 20*900 + i*900, 1.2500, forces, 100)

    # Extreme at NFP time
    forces_extreme = create_forces(base=50.0, spread=10.0)
    forces_extreme["gbp"]["value"] = 25.0
    forces_extreme["usd"]["value"] = 75.0

    ctx = observer.process_closed_bar(symbol, tf, bar_time, 1.2400, forces_extreme, 100)

    assert ctx is not None
    assert ctx.macro_tag == "TIER1"
    # macro_tag_hits increments per logged context (may match multiple events in window)
    assert observer.stats["macro_tag_hits"] >= 1


def test_wmr_fix_macro_tag(observer, tmp_news_ledger):
    """WMR_FIX macro tag at 15:45-16:05 UTC."""
    symbol = "GBPUSD"
    tf = "m15"
    bar_time = int(datetime(2026, 12, 1, 15, 50, tzinfo=timezone.utc).timestamp())

    for i in range(20):
        forces = create_forces(base=50.0, spread=10.0)
        observer.process_closed_bar(symbol, tf, bar_time - 20*900 + i*900, 1.2500, forces, 100)

    forces_extreme = create_forces(base=50.0, spread=10.0)
    forces_extreme["gbp"]["value"] = 25.0

    ctx = observer.process_closed_bar(symbol, tf, bar_time, 1.2400, forces_extreme, 100)

    assert ctx is not None
    assert ctx.macro_tag == "WMR_FIX"


def test_rollover_macro_tag(observer, tmp_news_ledger):
    """ROLLOVER macro tag at 21:00-23:00 UTC."""
    symbol = "GBPUSD"
    tf = "m15"
    bar_time = int(datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc).timestamp())

    for i in range(20):
        forces = create_forces(base=50.0, spread=10.0)
        observer.process_closed_bar(symbol, tf, bar_time - 20*900 + i*900, 1.2500, forces, 100)

    forces_extreme = create_forces(base=50.0, spread=10.0)
    forces_extreme["gbp"]["value"] = 25.0

    ctx = observer.process_closed_bar(symbol, tf, bar_time, 1.2400, forces_extreme, 100)

    assert ctx is not None
    assert ctx.macro_tag == "ROLLOVER"


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: CORE METRICS (G_U, E_G, SUM8)
# ──────────────────────────────────────────────────────────────────────────────

def test_core_metrics_computed(observer):
    """G_U, E_G, SUM8 computed correctly."""
    symbol = "GBPUSD"
    tf = "m15"
    bar_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    forces = {
        "usd": {"value": 40}, "eur": {"value": 60}, "gbp": {"value": 70},
        "jpy": {"value": 50}, "cad": {"value": 55}, "chf": {"value": 45},
        "aud": {"value": 65}, "nzd": {"value": 35},
    }
    ctx = observer.process_closed_bar(symbol, tf, bar_time, 1.2500, forces, 100)

    assert ctx is None
    for i in range(1, 21):
        warmup = create_forces(base=50 + i % 3)
        observer.process_closed_bar(symbol, tf, bar_time + i * 900, 1.25, warmup)
    ctx = observer.process_closed_bar(symbol, tf, bar_time + 21 * 900, 1.25, forces)
    assert ctx.g_u == 30.0
    assert ctx.e_g == -10.0
    assert ctx.sum8 == 420.0


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: MEMORY ENDURANCE (5000 bars)
# ──────────────────────────────────────────────────────────────────────────────

def test_memory_endurance_5000_bars(observer, tmp_observer_dir):
    """5000 bars: deques bounded + JSONL rotation verified."""
    symbol = "GBPUSD"
    tf = "m15"
    base_time = int(datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc).timestamp())

    observer.writer.max_size = 10000
    # Inject 5000 bars
    for i in range(5000):
        forces = create_forces(base=50.0, spread=8.0)
        # Every 100 bars, create a context to trigger JSONL write
        if i % 100 == 0 and i > 20:
            forces["gbp"]["value"] = 20.0  # Trigger dynamic_extreme
            forces["usd"]["value"] = 80.0

        observer.process_closed_bar(
            symbol, tf, base_time + i * 900, 1.2500 + (i % 100) * 0.0001, forces, 100
        )

    # Verify deques bounded
    gbp_hist = list(observer.force_history[symbol][tf]["gbp"])
    assert len(gbp_hist) == observer.config.history_maxlen  # 200

    # Verify JSONL files created with rotation (size-based)
    files = list(tmp_observer_dir.glob("*.jsonl"))
    assert len(files) >= 2

    # Total lines across all files should match contexts logged
    total_lines = sum(len(f.read_text(encoding="utf-8").strip().split("\n")) for f in files)
    assert total_lines == observer.stats["contexts_logged"]
    assert observer.stats["contexts_logged"] > 0

    # Verify no memory leak: stats show bounded history
    stats = observer.get_stats()
    for sym_tfs in stats["history_sizes"].values():
        for tf_data in sym_tfs.values():
            for ccy_len in tf_data.values():
                assert ccy_len <= observer.config.history_maxlen
    assert 49 <= observer.stats["contexts_logged"] <= 105


def test_jsonl_rotation_multiple_files(tmp_observer_dir, tmp_news_ledger):
    """JSONL rotates creating multiple files under size pressure."""
    config = ObserverConfig(
        output_dir=str(tmp_observer_dir),
        news_ledger_path=str(tmp_news_ledger),
        history_maxlen=200,
        jsonl_max_size_mb=0.001,  # ~1KB forces frequent rotation
        jsonl_daily_rotation=False,
        observe_only=True,
    )
    obs = CortexObserver(config)

    symbol = "GBPUSD"
    tf = "m15"
    base_time = int(datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc).timestamp())

    # Generate many contexts to force rotation
    for i in range(1000):
        forces = {c: {"value": 50.0} for c in obs.CURRENCIES}
        obs.process_closed_bar(symbol, tf, base_time + i * 900, 1.2500, forces, 100)

    obs.stop()

    files = list(tmp_observer_dir.glob("*.jsonl"))
    assert len(files) >= 3  # Multiple rotations


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: PROCESS MESSAGE INTEGRATION
# ──────────────────────────────────────────────────────────────────────────────

def test_process_message_closed_bar(observer):
    """process_message handles closed.* topics correctly."""
    symbol = "GBPUSD"
    tf = "m15"
    bar_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    # Build history from deduplicated closed bars
    for i in range(20):
        data = {
            "symbol": symbol,
            "forces": create_forces(50.0 + i % 3, 10.0),
            "bar_time": bar_time + i * 900,
            "close": 1.2500,
            "tick_volume": 100,
            "fatman_version": "v2.1.0",
        }
        observer.process_message(f"closed.{tf}", data)

    # Now closed bar with extreme
    data = {
        "symbol": symbol,
        "forces": create_forces(50.0, 10.0),
        "bar_time": bar_time + 20 * 900,
        "close": 1.2400,
        "tick_volume": 100,
        "fatman_version": "v2.1.0",
    }
    data["forces"]["gbp"]["value"] = 25.0
    data["forces"]["usd"]["value"] = 75.0

    ctx = observer.process_message(f"closed.{tf}", data)

    assert ctx is not None
    assert ctx.dynamic_extreme is not None
    assert observer.stats["messages_received"] == observer.stats["closed_bars_received"] == 21


def test_process_message_ignores_forming(observer):
    """process_message does not log contexts on forming bars."""
    symbol = "GBPUSD"
    tf = "m15"
    bar_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    data = {
        "symbol": symbol,
        "forces": create_forces(50.0, 10.0),
        "bar_time": bar_time,
        "close": 1.2500,
        "tick_volume": 100,
    }
    data["forces"]["gbp"]["value"] = 25.0  # Extreme

    ctx = observer.process_message(f"forming.{tf}", data)

    # Forming must not allocate any history or dedup state.
    assert ctx is None
    assert not observer.force_history
    assert not observer.last_bar_time


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: STATS
# ──────────────────────────────────────────────────────────────────────────────

def test_stats_reporting(observer):
    """get_stats returns comprehensive stats."""
    symbol = "GBPUSD"
    tf = "m15"
    bar_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    # Build history from closed bars with no strict percentile extremes
    for i in range(20):
        forces = create_forces(50.0 + i % 3, 10.0)
        data = {
            "symbol": symbol,
            "forces": forces,
            "bar_time": bar_time + i * 900,
            "close": 1.2500,
            "tick_volume": 100,
            "fatman_version": "v2.1.0",
        }
        observer.process_message(f"closed.{tf}", data)

    # Now one closed bar with extreme
    forces = create_forces(50.0, 10.0)
    forces["gbp"]["value"] = 25.0
    data = {
        "symbol": symbol,
        "forces": forces,
        "bar_time": bar_time + 20 * 900,
        "close": 1.2500,
        "tick_volume": 100,
        "fatman_version": "v2.1.0",
    }
    observer.process_message(f"closed.{tf}", data)

    stats = observer.get_stats()

    assert "closed_bars_received" in stats
    assert "contexts_logged" in stats
    assert "dynamic_extreme_count" in stats
    assert "domino_oceanic_count" in stats
    assert "basket_node_count" in stats
    assert "macro_tag_hits" in stats
    assert "uptime_sec" in stats
    assert "history_sizes" in stats
    assert stats["closed_bars_received"] == 21  # 20 warmup closed + 1 extreme closed
    assert stats["dynamic_extreme_count"] == 1
    assert stats["history_sizes"][symbol][tf]["gbp"] <= observer.config.history_maxlen


# ──────────────────────────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────────────────────────

# ──────────────────────────────────────────────────────────────────────────────
# TESTS: ACQUIS #1 - SIMPLEX / ILR GEOMETRY
# ──────────────────────────────────────────────────────────────────────────────

def test_ilr_balances_math_accuracy(observer):
    """Test ILR balances mathematical accuracy with known values."""
    from core.v10.v10_cortex_observer import compute_ilr_balances

    # Balanced forces (all equal) -> all balances should be 0
    forces = {c: 50.0 for c in observer.CURRENCIES}
    ilr = compute_ilr_balances(forces)
    assert ilr["usd_vs_g7"] == pytest.approx(0.0, abs=1e-4)
    assert ilr["carry_vs_funding"] == pytest.approx(0.0, abs=1e-4)
    assert ilr["gbp_vs_eur"] == pytest.approx(0.0, abs=1e-4)

    # USD strong (100), others weak (40) -> usd_vs_g7 positive
    forces = {c: 40.0 for c in observer.CURRENCIES}
    forces["usd"] = 100.0
    ilr = compute_ilr_balances(forces)
    assert ilr["usd_vs_g7"] > 0
    assert ilr["gbp_vs_eur"] == pytest.approx(0.0, abs=1e-4)

    # GBP > EUR -> gbp_vs_eur positive
    forces = {c: 50.0 for c in observer.CURRENCIES}
    forces["gbp"] = 60.0
    forces["eur"] = 40.0
    ilr = compute_ilr_balances(forces)
    assert ilr["gbp_vs_eur"] > 0

    # Carry (AUD,NZD,CAD) > Funding (JPY,CHF) -> carry_vs_funding positive
    forces = {c: 50.0 for c in observer.CURRENCIES}
    forces["aud"] = forces["nzd"] = forces["cad"] = 60.0
    forces["jpy"] = forces["chf"] = 40.0
    ilr = compute_ilr_balances(forces)
    assert ilr["carry_vs_funding"] > 0


def test_ilr_eps_protection_zero_forces(observer):
    """Test ILR eps=1.0 protects against log(0) when force=0."""
    from core.v10.v10_cortex_observer import compute_ilr_balances

    forces = {c: 10.0 for c in observer.CURRENCIES}
    forces["usd"] = 0.0  # Should not crash
    ilr = compute_ilr_balances(forces, eps=1.0)
    assert all(math.isfinite(v) for v in ilr.values())

    forces["gbp"] = 0.0
    forces["eur"] = 0.0
    ilr = compute_ilr_balances(forces, eps=1.0)
    assert all(math.isfinite(v) for v in ilr.values())


def test_basket_dispersion_usd_shock_detection(observer):
    """Test pure USD shock (+2.8σ) detected via low ex-USD dispersion vs high all dispersion."""
    from core.v10.v10_cortex_observer import compute_basket_dispersion

    # Normal market: all currencies spread around 50
    forces_normal = {c: 50.0 + (i % 5) * 2.0 for i, c in enumerate(observer.CURRENCIES)}
    disp_all = compute_basket_dispersion(forces_normal, exclude_usd=False)
    disp_ex = compute_basket_dispersion(forces_normal, exclude_usd=True)
    assert disp_all == pytest.approx(disp_ex, rel=0.2)  # Similar dispersion

    # USD shock: USD at 100, others at 50 (compressed)
    forces_shock = {c: 50.0 for c in observer.CURRENCIES}
    forces_shock["usd"] = 100.0
    disp_all_shock = compute_basket_dispersion(forces_shock, exclude_usd=False)
    disp_ex_shock = compute_basket_dispersion(forces_shock, exclude_usd=True)
    # ex-USD dispersion should be near 0 (all at 50), all dispersion high
    assert disp_ex_shock < 1.0  # Very compressed
    assert disp_all_shock > 15.0  # High due to USD outlier


def test_basket_node_ex_usd_count(observer):
    """Test basket_node_ex_usd counts non-USD currencies in < 4pts cluster."""
    from core.v10.v10_cortex_observer import count_basket_node_ex_usd

    # All non-USD at 50, USD at 100 -> all 7 non-USD in cluster
    forces = {c: 50.0 for c in observer.CURRENCIES}
    forces["usd"] = 100.0
    count = count_basket_node_ex_usd(forces, threshold=4.0)
    assert count == 7

    # Non-USD spread out -> few in cluster
    forces = {c: 50.0 for c in observer.CURRENCIES}
    forces["eur"] = 60.0
    forces["gbp"] = 40.0
    count = count_basket_node_ex_usd(forces, threshold=4.0)
    assert count <= 5  # Only those near median


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: ACQUIS #2 - HOURLY UTC DESEASONALIZED QUANTILES
# ──────────────────────────────────────────────────────────────────────────────

def test_hourly_utc_quantiles_distinct_thresholds(observer):
    base = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())
    for day in range(5):
        for hour, center in ((4, 45), (14, 55)):
            for quarter in range(4):
                forces = create_forces()
                forces["gbp"]["value"] = center + quarter - 1
                forces["usd"]["value"] = 100 - center + quarter - 1
                observer.process_closed_bar("GBPUSD", "m15", base + day * 86400 + hour * 3600 + quarter * 900, 1.25, forces)

    for hour, center in ((4, 45), (14, 55)):
        forces = create_forces()
        forces["gbp"]["value"] = 35
        forces["usd"]["value"] = 100 - center
        ctx = observer.process_closed_bar("GBPUSD", "m15", base + 5 * 86400 + hour * 3600, 1.25, forces)
        assert ctx.quantile_mode == "hourly_utc"
        assert ctx.hour_utc == ctx.market_hour_slot == hour
        assert ctx.dynamic_extreme["bars_used"] == 20
        assert ctx.dynamic_extreme["extremes"] == [
            {"currency": "GBP", "type": "P10_LOW", "value": 35, "threshold": center - 1}
        ]


def test_global_fallback_before_min_hourly_samples(observer):
    """Test global_fallback used when hourly bucket has < min_hourly_samples."""
    symbol = "GBPUSD"
    tf = "m15"

    # Feed only 10 bars at 04h (less than min_hourly_samples=15)
    base_time = int(datetime(2026, 12, 1, 4, 0, tzinfo=timezone.utc).timestamp())
    for i in range(10):
        forces = create_forces(base=50.0, spread=10.0)
        forces["gbp"]["value"] = 45.0
        observer.process_closed_bar(symbol, tf, base_time + i * 60, 1.2500, forces, 100)

    # But feed 20 bars globally at other hours (hour 10)
    base_time_other = int(datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc).timestamp())
    for i in range(20):
        forces = create_forces(base=50.0, spread=10.0)
        observer.process_closed_bar(symbol, tf, base_time_other + i * 60, 1.2500, forces, 100)

    # Now extreme at 04h NEXT DAY should use global_fallback (time must be > last bar)
    # Last bar was at ~10:20, so use next day 04:00
    base_time_next_day = int(datetime(2026, 12, 2, 4, 0, tzinfo=timezone.utc).timestamp())
    forces_extreme = create_forces(base=50.0, spread=10.0)
    forces_extreme["gbp"]["value"] = 25.0
    forces_extreme["usd"]["value"] = 55.0
    ctx = observer.process_closed_bar(symbol, tf, base_time_next_day + 10 * 60, 1.2400, forces_extreme, 100)

    assert ctx is not None
    assert ctx.dynamic_extreme is not None
    assert ctx.quantile_mode == "global_fallback"
    assert ctx.hour_utc == 4


def test_insufficient_data_no_dynamic_extreme(observer):
    """Test 'insufficient' mode when neither hourly nor global have enough data."""
    symbol = "GBPUSD"
    tf = "m15"
    base_time = int(datetime(2026, 12, 1, 4, 0, tzinfo=timezone.utc).timestamp())

    # Only 10 bars total (less than min_bars=15)
    for i in range(10):
        forces = create_forces(base=50.0, spread=10.0)
        observer.process_closed_bar(symbol, tf, base_time + i * 900, 1.2500, forces, 100)

    # Extreme should not trigger
    forces_extreme = create_forces(base=50.0, spread=10.0)
    forces_extreme["gbp"]["value"] = 25.0
    ctx = observer.process_closed_bar(symbol, tf, base_time + 10 * 900, 1.2400, forces_extreme, 100)

    assert ctx is None or ctx.dynamic_extreme is None


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: ACQUIS #3 - EWMA QUANTILES + VELOCITY (GHOST EFFECT + TAIL PEGGING)
# ──────────────────────────────────────────────────────────────────────────────

def test_ewma_quantile_suppresses_ghost_effect(observer):
    """Test EWMA quantile doesn't have Ghost Effect (sudden jump when old bar exits)."""
    from core.v10.v10_cortex_observer import ewma_quantile

    # Test 1: Regime shift - recent values should dominate
    values = [50.0] * 50 + [60.0] * 50  # 100 values, recent 50 at 60
    p90_ewma = ewma_quantile(values, 0.9, decay=0.94)
    assert math.isfinite(p90_ewma)
    assert 50.0 < p90_ewma <= 60.0  # Should lean toward recent regime

    # Test 2: Old outlier suppressed - 15% spikes at beginning (oldest)
    # With 100 values, 15 at 80 and 85 at 50 -> numpy 90th percentile = 80
    values_with_old_spikes = [80.0] * 15 + [50.0] * 85
    p90_ewma_old = ewma_quantile(values_with_old_spikes, 0.9, decay=0.94)
    p90_unweighted = quantiles(values_with_old_spikes, n=10, method="inclusive")[-1]
    # EWMA weight of first 15 = sum(0.94^(99-i)) for i=0..14 ≈ very small
    # numpy 90th percentile = 80 (since 15% > 10%)
    # So EWMA should be closer to 50 than numpy
    assert p90_ewma_old < p90_unweighted  # EWMA suppresses Ghost Effect
    assert math.isfinite(p90_ewma_old)

    # Test 3: Recent outlier should be reflected (not suppressed)
    # 15% spikes at the END (recent)
    values_with_recent_spikes = [50.0] * 85 + [80.0] * 15
    p90_ewma_recent = ewma_quantile(values_with_recent_spikes, 0.9, decay=0.94)
    # Recent spikes have high weights, so EWMA should be near 80
    assert p90_ewma_recent > 70.0  # EWMA captures recent extreme


def test_velocity_delta_calculation(observer):
    base = 1800000000
    forces = create_forces()
    observer.process_closed_bar("GBPUSD", "m15", base, 1.25, forces)
    forces["gbp"]["value"] += 5
    forces["usd"]["value"] -= 5
    assert observer.process_closed_bar("GBPUSD", "m15", base + 900, 1.25, forces) is None
    history = observer.velocity_history["GBPUSD"]["m15"]
    assert {c: list(values) for c, values in history.items()} == {"gbp": [5], "usd": [-5], "gu": [10]}

    forces["gbp"]["value"] += 20
    observer.process_closed_bar("GBPUSD", "m15", base + 2700, 1.25, forces)
    assert list(history["gbp"]) == [5]
    forces["gbp"]["value"] += 1
    observer.process_closed_bar("GBPUSD", "m15", base + 3600, 1.25, forces)
    assert list(history["gbp"]) == [5, 1]


def test_velocity_extreme_ewma_classification(observer):
    """Test velocity extreme classification using EWMA quantiles."""
    symbol = "GBPUSD"
    tf = "m15"
    base_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    # Feed 20 bars with small velocity changes (GBP ~50, small deltas)
    for i in range(20):
        forces = {c: {"value": 50.0 + (i % 3) - 1} for c in observer.CURRENCIES}
        forces["gbp"]["value"] = 50.0 + (i % 3) - 1
        forces["usd"]["value"] = 50.0 - (i % 3) + 1
        observer.process_closed_bar(symbol, tf, base_time + i * 900, 1.2500, forces, 100)

    # Now large velocity spike
    forces_spike = {c: {"value": 50.0} for c in observer.CURRENCIES}
    forces_spike["gbp"]["value"] = 70.0  # delta = +20 from last ~50
    forces_spike["usd"]["value"] = 30.0  # delta = -20 from last ~50
    ctx = observer.process_closed_bar(symbol, tf, base_time + 20 * 900, 1.2500, forces_spike, 100)

    assert ctx is not None
    assert ctx.velocity_extreme is not None
    assert ctx.velocity_extreme == {"delta_gbp": "high", "delta_usd": "low", "delta_gu": "high"}


def test_tail_persistence_increments_and_resets(observer):
    base = 1800000000
    forces = create_forces()
    for i in range(20):
        forces["gbp"]["value"] = 49 + i % 3
        forces["usd"]["value"] = 50
        observer.process_closed_bar("GBPUSD", "m15", base + i * 900, 1.25, forces)

    for i, (value, count, signed) in enumerate(((70, 1, 1), (80, 2, 2), (25, 1, -1), (50, 0, 0)), 20):
        forces["gbp"]["value"] = value
        ctx = observer.process_closed_bar("GBPUSD", "m15", base + i * 900, 1.25, forces)
        if ctx is not None:
            assert ctx.level_tail_persistence == {"gbp": count, "usd": 0}
        assert observer.tail_persistence["GBPUSD"]["m15"] == {"gbp": signed, "usd": 0}


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: ACQUIS #4 - FORMING BAR NON-REGRESSION
# ──────────────────────────────────────────────────────────────────────────────

def test_forming_bar_never_affects_hourly_buckets(observer):
    """Test forming bars never pollute hourly buckets, EWMA, velocity, or ILR."""
    symbol = "GBPUSD"
    tf = "m15"
    base_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    # Send forming bar with extreme values
    data = {
        "symbol": symbol,
        "forces": {c: {"value": 100.0} for c in observer.CURRENCIES},
        "bar_time": base_time,
        "close": 1.3000,
        "tick_volume": 100,
    }

    # Process as forming
    ctx = observer.process_message(f"forming.{tf}", data)
    assert ctx is None

    # Verify no history created
    assert symbol not in observer.force_history
    assert not observer.hourly_buckets
    assert not observer.velocity_history
    assert not observer.tail_persistence
    assert not observer.last_forces


def test_forming_bar_never_affects_closed_bar_history(observer):
    """Test forming bar doesn't affect subsequent closed bar detection."""
    symbol = "GBPUSD"
    tf = "m15"
    base_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    # First send forming with extreme values
    forming_data = {
        "symbol": symbol,
        "forces": {c: {"value": 100.0} for c in observer.CURRENCIES},
        "bar_time": base_time,
        "close": 1.3000,
        "tick_volume": 100,
    }
    observer.process_message(f"forming.{tf}", forming_data)

    # Then send normal closed bars (20 for quantiles)
    for i in range(20):
        closed_data = {
            "symbol": symbol,
            "forces": create_forces(base=50.0 + i % 3, spread=10.0),
            "bar_time": base_time + i * 900,
            "close": 1.2500,
            "tick_volume": 100,
        }
        observer.process_message(f"closed.{tf}", closed_data)

    # Now extreme closed bar
    extreme_data = {
        "symbol": symbol,
        "forces": create_forces(base=50.0, spread=10.0),
        "bar_time": base_time + 20 * 900,
        "close": 1.2400,
        "tick_volume": 100,
    }
    extreme_data["forces"]["gbp"]["value"] = 25.0
    extreme_data["forces"]["usd"]["value"] = 75.0
    ctx = observer.process_message(f"closed.{tf}", extreme_data)

    # Should detect extreme correctly (not polluted by forming)
    assert ctx is not None
    assert ctx.dynamic_extreme is not None
    extremes = ctx.dynamic_extreme["extremes"]
    assert any(e["currency"] == "GBP" and e["type"] == "P10_LOW" for e in extremes)
    assert any(e["currency"] == "USD" and e["type"] == "P90_HIGH" for e in extremes)


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: ACQUIS #5 - EPPS BOUNDARY (M1/M5 FILTERED)
# ──────────────────────────────────────────────────────────────────────────────

def test_epps_filtered_m1_m5_no_multi_currency(observer):
    for tf, spacing in (("m1", 60), ("m5", 300)):
        base = 1800000000
        forces = create_forces()
        for i in range(20):
            forces["gbp"]["value"] = 49 + i % 3
            assert observer.process_closed_bar("GBPUSD", tf, base + i * spacing, 1.25, forces) is None
        forces["gbp"]["value"] = 70
        ctx = observer.process_closed_bar("GBPUSD", tf, base + 20 * spacing, 1.25, forces)
        assert ctx.epps_filtered
        assert ctx.domino_oceanic is ctx.basket_node is None
        assert ctx.basket_dispersion_all is ctx.basket_dispersion_ex_usd is ctx.basket_node_ex_usd is None
        assert ctx.ilr_balances is ctx.e_g is ctx.sum8 is None
        assert ctx.g_u == 27.5
        assert ctx.velocity_extreme["delta_gbp"] == "high"
        assert ctx.level_tail_persistence["gbp"] == 1
        assert set(observer.force_history["GBPUSD"][tf]) == {"gbp", "usd"}


def test_epps_not_filtered_m15_h1_multi_currency_active(observer):
    """Test M15/H1 calculate multi-currency metrics normally."""
    symbol = "GBPUSD"
    for tf in ["m15", "h1"]:
        base_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

        # Feed 20 bars for quantiles + 2 for velocity
        for i in range(22):
            forces = create_forces(base=50.0, spread=10.0)
            if i >= 20:
                forces["gbp"]["value"] = 25.0  # Trigger extreme
                forces["usd"]["value"] = 75.0
            ctx = observer.process_closed_bar(symbol, tf, base_time + i * (900 if tf == "m15" else 3600), 1.2500, forces, 100)

        assert ctx is not None
        assert ctx.epps_filtered is False
        assert ctx.basket_dispersion_all is not None
        assert ctx.basket_dispersion_ex_usd is not None
        assert ctx.basket_node_ex_usd is not None
        assert ctx.ilr_balances is not None
        assert "usd_vs_g7" in ctx.ilr_balances
        assert "carry_vs_funding" in ctx.ilr_balances
        assert "gbp_vs_eur" in ctx.ilr_balances


# ──────────────────────────────────────────────────────────────────────────────
# TESTS: MEMORY ENDURANCE
# ──────────────────────────────────────────────────────────────────────────────

def test_memory_endurance_5000_bars_multi_tf(observer, tmp_path):
    """5000 bars multi-hour across TFs -> all buckets and deques strictly bounded."""
    symbol = "GBPUSD"
    base_time = int(datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc).timestamp())

    # Inject 5000 bars on M15
    for i in range(5000):
        hour = (base_time + i * 900) // 3600
        forces = create_forces(base=50.0 + (i % 20) - 10, spread=8.0)
        if i % 100 == 0 and i > 20:
            forces["gbp"]["value"] = 20.0
            forces["usd"]["value"] = 80.0
        observer.process_closed_bar(symbol, "m15", base_time + i * 900, 1.2500 + (i % 100) * 0.0001, forces, 100)

    # Also inject on H1
    for i in range(500):
        forces = create_forces(base=50.0, spread=5.0)
        observer.process_closed_bar(symbol, "h1", base_time + i * 3600, 1.2500, forces, 200)

    # Verify force_history deques bounded
    for tf in ["m15", "h1"]:
        for ccy in observer.CURRENCIES:
            hist_len = len(observer.force_history[symbol][tf][ccy])
            assert hist_len <= observer.config.history_maxlen, f"{tf} {ccy} history={hist_len} > maxlen"

    for tf, per_hour in (("m15", 4), ("h1", 1)):
        buckets = observer.hourly_buckets[symbol][tf]
        assert set(buckets) == {"gbp", "usd"}
        for hours in (*buckets.values(), *observer.hourly_velocity[symbol][tf].values()):
            for samples in hours.values():
                assert len(samples) <= observer.config.hourly_bucket_days * per_hour

    # Verify velocity history bounded
    for tf in ["m15", "h1"]:
        for ccy in ["gbp", "usd", "gu"]:
            vel_len = len(observer.velocity_history[symbol][tf][ccy])
            assert vel_len <= observer.config.velocity_maxlen, \
                f"{tf} {ccy} velocity={vel_len} > maxlen"

    # Verify tail persistence bounded (just counters, but should not grow unbounded)
    # (they reset when not at extreme, so max is limited by data pattern)

    # Verify JSONL files created
    files = list(tmp_path.glob("cortex_observer/*.jsonl"))
    assert len(files) >= 1
    total_lines = sum(len(f.read_text(encoding="utf-8").strip().split("\n")) for f in files)
    assert total_lines == observer.stats["contexts_logged"]
    assert observer.stats["contexts_logged"] > 0

def test_normalization_whitelist_and_dedup(observer):
    forces = create_forces()
    for symbol, tf, stamp in [
        ("gbpusd", "M15", 1800000000),
        ("GBPUSD", "m15", 1800000000),
        ("GBPUSD", "m15", 1799999999),
        ("BAD", "m15", 1800000001),
        ("GBPUSD", "BAD", 1800000001),
    ]:
        observer.process_closed_bar(symbol, tf, stamp, 1.3, forces)
    assert list(observer.force_history) == ["GBPUSD"]
    assert list(observer.force_history["GBPUSD"]) == ["m15"]
    assert len(observer.force_history["GBPUSD"]["m15"]["gbp"]) == 1
    assert observer.stats["errors"] == 2


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), -0.01, 100.01, "50", None, True])
def test_invalid_forces_keep_price_and_neutralize_sdi(observer, bad):
    forces = create_forces()
    forces["nzd"]["value"] = bad
    ctx = observer.process_closed_bar("GBPUSD", "m15", 1800000000, 1.3, forces, 120)
    assert ctx.sdi_quality == "invalid_sdi" and ctx.sum8 is None and ctx.g_u is None
    assert ctx.bar_close == 1.3 and ctx.tick_volume == 120
    assert not observer.force_history


@pytest.mark.parametrize("field", ["bar_close", "g_u", "sum8", "tick_volume"])
def test_context_invalid_numbers(field):
    ctx = ObserverContext("now", "GBPUSD", "m1", 1800000000, 1.3)
    setattr(ctx, field, float("nan"))
    with pytest.raises(ValueError):
        ctx.to_json()


def test_context_nested_invalid_number():
    ctx = ObserverContext("now", "GBPUSD", "m1", 1800000000, 1.3,
                          dynamic_extreme={"value": float("inf")})
    with pytest.raises(ValueError):
        ctx.to_json()


@pytest.mark.parametrize("tf", ["m15", "m30", "h1", "h4", "d1"])
def test_sum8_is_logged_without_filter(observer, tf):
    forces = {c: {"value": 99.123} for c in observer.CURRENCIES}
    ctx = observer.process_closed_bar("GBPUSD", tf, 1800000000, 1.3, forces)
    assert ctx.sum8 == pytest.approx(8 * 99.123)
    assert ctx.sum8_out_of_range and ctx.sum8_warn
    assert json.loads(ctx.to_json())["sum8"] == ctx.sum8


def test_cache_lkg_naive_priority_and_explicit_end(tmp_path):
    path = tmp_path / "ledger.json"
    events = [
        {"event_utc": "2026-12-01T12:00:00", "window_end_utc": "2026-12-01T12:01:00", "source": "fixed_window", "title": "ROLLOVER"},
        {"event_utc": "2026-12-01T12:00:00", "window_end_utc": "2026-12-01T12:01:00", "source": "fixed_window", "title": "WMR_FIX"},
        {"event_utc": "2026-12-01T12:00:00", "impact": "High"},
    ]
    path.write_text(json.dumps({"events": events}), encoding="utf-8")
    cache = MacroTagCache(str(path), poll_sec=0)
    stamp = int(datetime(2026, 12, 1, 12, tzinfo=timezone.utc).timestamp())
    assert cache.get_macro_tag(stamp) == "TIER1"
    path.write_text("{", encoding="utf-8")
    assert cache.get_macro_tag(stamp) == "TIER1"
    path.unlink()
    assert cache.get_macro_tag(stamp) == "TIER1"
    path.write_text(json.dumps(events[:2]), encoding="utf-8")
    assert cache.get_macro_tag(stamp) == "WMR_FIX"
    assert cache.get_macro_tag(stamp + 120) is None  # valid end forbids +/- fallback


@pytest.mark.parametrize("force_fallback", [False, True])
@pytest.mark.parametrize("iso,tag", [
    ("2026-07-01T14:50:00+00:00", "WMR_FIX"),
    ("2026-12-01T15:50:00+00:00", "WMR_FIX"),
    ("2026-03-16T20:30:00+00:00", "ROLLOVER"), # US/UK DST differs
    ("2026-12-01T21:30:00+00:00", "ROLLOVER"),
    ("2026-07-01T16:30:00+00:00", None),
    ("2026-12-06T22:00:00+00:00", "ROLLOVER"),
    ("2026-07-05T21:00:00+00:00", "ROLLOVER"),
    ("2026-12-05T22:00:00+00:00", None),
])
def test_cache_dst_fallback(tmp_path, iso, tag, force_fallback, monkeypatch):
    import core.v10.v10_cortex_observer as module

    def missing_zone(_):
        raise module.ZoneInfoNotFoundError("no tzdata")

    if force_fallback:
        monkeypatch.setattr(module, "ZoneInfo", missing_zone)
    module._market_zone.cache_clear()
    try:
        cache = MacroTagCache(str(tmp_path / "missing"))
        assert cache.get_macro_tag(int(datetime.fromisoformat(iso).timestamp())) == tag
    finally:
        module._market_zone.cache_clear()


@pytest.mark.parametrize("stamp", [0, -1, 1800000000000, float("nan"), float("inf"), 1800000000.0, "bad", True])
def test_invalid_time(observer, stamp):
    assert observer.macro_cache.get_macro_tag(stamp) is None
    assert observer.process_closed_bar("GBPUSD", "m1", stamp, 1.3, create_forces()) is None
    assert observer.stats["errors"] == 1
    assert not observer.force_history


def test_combined_rotation_restart_utf8(tmp_path, monkeypatch):
    import core.v10.v10_cortex_observer as module
    class Clock(datetime):
        day = 1
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, cls.day, tzinfo=timezone.utc)
    monkeypatch.setattr(module, "datetime", Clock)
    path = tmp_path / "lazy"
    writer = RotatingJsonlWriter(str(path), daily_rotation=True)
    writer.max_size = 12
    assert not path.exists()
    writer.write("éé")  # 5 UTF-8 bytes with LF
    writer.write("éé")
    writer.write("éé")
    assert writer._current_file.name.endswith("_001.jsonl")
    writer.write("éé")
    assert writer._current_file.name.endswith("_001.jsonl")
    writer.close()
    restarted = RotatingJsonlWriter(str(path))
    restarted.max_size = 12
    restarted.write("x")
    assert restarted._current_file == writer._current_file
    assert restarted._current_size == 12
    Clock.day = 2
    restarted.write("é")
    assert restarted._current_file.name == "cortex_observer_20261202.jsonl"
    assert restarted._current_size == 3
    restarted.close()
    assert all(b"\r" not in p.read_bytes() for p in path.glob("*.jsonl"))


def test_writer_permission_retry_and_threads(tmp_path, monkeypatch):
    import builtins
    from concurrent.futures import ThreadPoolExecutor
    writer = RotatingJsonlWriter(str(tmp_path))
    original = builtins.open
    calls = 0
    def flaky(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls < 3:
            raise PermissionError("locked")
        return original(*args, **kwargs)
    monkeypatch.setattr(builtins, "open", flaky)
    writer.write('{"x":0}')
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: writer.write(json.dumps({"x": i})), range(1, 101)))
    lines = [json.loads(line) for p in tmp_path.glob("*.jsonl") for line in p.read_text(encoding="utf-8").splitlines()]
    assert sorted(row["x"] for row in lines) == list(range(101))
    assert writer._current_size == sum(p.stat().st_size for p in tmp_path.glob("*.jsonl"))
    assert calls == 3
    writer.close()


def test_cache_reload_same_mtime_same_size(tmp_path):
    import os
    path = tmp_path / "ledger.json"
    stamp = 1800000000
    event = {"event_utc": datetime.fromtimestamp(stamp, timezone.utc).isoformat(), "impact": "None"}
    path.write_text(json.dumps([event]), encoding="utf-8")
    cache = MacroTagCache(str(path), poll_sec=0)
    assert cache.get_macro_tag(stamp) is None
    stat = path.stat()

    event["impact"] = "High"
    path.write_text(json.dumps([event]), encoding="utf-8")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert path.stat().st_size == stat.st_size
    assert path.stat().st_mtime_ns == stat.st_mtime_ns
    assert cache.get_macro_tag(stamp) == "TIER1"


def test_ewma_centered_reflection_and_effective_size():
    from core.v10.v10_cortex_observer import ewma_quantile

    values = [i % 7 - 3 for i in range(18)]
    assert ewma_quantile(values, 0.94) == pytest.approx(-ewma_quantile([-x for x in values], 0.06))
    assert ewma_quantile(list(range(20)), 0.5, decay=0.999999) == pytest.approx(9.5, abs=1e-4)
    assert ewma_quantile(values, 0.90, decay=0.30) is None
    assert ewma_quantile(values + [float("inf")], 0.90) is None
    assert ewma_quantile(values + [float("nan")], 0.90) is None


def test_ilr_requires_native_domain_and_is_symmetric():
    from core.v10.v10_cortex_observer import compute_ilr_balances

    values = {c: 5.0 + 13.0 * i for i, c in enumerate(CortexObserver.CURRENCIES)}
    balances = compute_ilr_balances(values)
    inverse = compute_ilr_balances({c: 100 - value for c, value in values.items()})
    assert len(balances) == 4
    assert inverse == {name: -value for name, value in balances.items()}
    for invalid in (float("nan"), -1, 101):
        with pytest.raises(ValueError):
            compute_ilr_balances(values | {"gbp": invalid})
    with pytest.raises(ValueError):
        compute_ilr_balances({c.upper(): value for c, value in values.items()})


def test_seasonal_slots_across_dst_and_htfs(observer):
    winter = int(datetime(2026, 3, 27, 8, tzinfo=timezone.utc).timestamp())
    summer = int(datetime(2026, 3, 30, 7, tzinfo=timezone.utc).timestamp())
    for tf in ("m1", "m5", "h4", "d1", "w1"):
        for stamp in (winter, summer):
            observer.process_closed_bar("GBPUSD", tf, stamp, 1.25, create_forces())
        buckets = observer.hourly_buckets["GBPUSD"]
        if tf in {"d1", "w1"}:
            assert tf not in buckets
            continue
        assert set(buckets[tf]["gbp"]) == {8}
        assert len(buckets[tf]["gbp"][8]) == 2

    for day in range(2):
        for minute in range(60):
            observer.process_closed_bar("EURUSD", "m1", winter + day * 86400 + minute * 60, 1.25, create_forces())
    assert len(observer.hourly_buckets["EURUSD"]["m1"]["gbp"][8]) == 120


def test_velocity_uses_local_reference(config):
    config.min_hourly_samples = 12
    config.dynamic_extreme_min_bars = 18
    start = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())
    obs = CortexObserver(config)
    try:
        # Build a quiet opening reference, then make the global history noisy.
        forces = create_forces()
        for day in range(4):
            for quarter in range(4):
                obs.process_closed_bar("GBPUSD", "m15", start + day * 86400 + quarter * 900, 1.25, forces)
        for i in range(40):
            forces["gbp"]["value"] = 20 + 60 * (i % 2)
            obs.process_closed_bar("GBPUSD", "m15", start + 3 * 86400 + 4 * 3600 + i * 900, 1.25, forces)
        forces["gbp"]["value"] = 47.5
        obs.process_closed_bar("GBPUSD", "m15", start + 4 * 86400, 1.25, forces)
        forces["gbp"]["value"] = 52.5
        ctx = obs.process_closed_bar("GBPUSD", "m15", start + 4 * 86400 + 900, 1.25, forces)
        assert ctx.dynamic_extreme is None
        assert ctx.velocity_extreme["delta_gbp"] == "high"
    finally:
        obs.stop()


def test_basket_asymmetry_and_usd_shock(observer):
    forces = {c: 50 for c in observer.CURRENCIES}
    forces["gbp"] = 53.9
    ctx = observer.process_closed_bar("GBPUSD", "m15", 1800000000, 1.25, forces)
    assert ctx.basket_node["count"] == 8
    assert ctx.basket_node["median_force"] == 50
    forces["usd"] = 95
    ctx = observer.process_closed_bar("GBPUSD", "m15", 1800000900, 1.25, forces)
    assert ctx.basket_node["scope"] == "ex_usd"
    assert ctx.basket_node_ex_usd == 7
    assert "USD" not in ctx.basket_node["compressed_currencies"]


@pytest.mark.parametrize("changes", [
    {"aud": 50}, {"gbp": 80, "usd": 20},
])
def test_domino_rejects_ties_and_opposite_extremes(observer, changes):
    past = {"usd": 50, "eur": 40, "gbp": 50, "jpy": 60, "cad": 40, "chf": 70, "aud": 50, "nzd": 50}
    for i in range(15):
        observer.process_closed_bar("GBPUSD", "m15", 1800000000 + i * 900, 1.25, past)
    values = past | {"aud": 90, "nzd": 90, "cad": 80, "jpy": 20} | changes
    ctx = observer.process_closed_bar("GBPUSD", "m15", 1800000000 + 15 * 900, 1.25, values)
    assert ctx is None or ctx.domino_oceanic is None
    assert observer.stats["domino_oceanic_count"] == 0


def test_strict_bridge_inputs_and_counts(observer):
    data = {"symbol": "EURUSD", "bar_time": 1800000000, "close": 1.25, "forces": create_forces()}
    observer.process_message(b"forming.m15", data)
    observer.process_message(b"ticks.m1", data)
    observer.process_message(b"closed.EURUSD.m15", data)
    observer.process_message(b"closed.m15", data | {"symbol": None})
    for invalid in ({"close": 0}, {"close": -1}, {"tick_volume": -1}, {"tick_volume": 1.0}, {"tick_volume": True}):
        observer.process_message(b"closed.m15", data | invalid)
    observer.process_message(b"\xff", data)
    assert not observer.force_history
    observer.process_message(b"closed.M15", data)
    stats = observer.get_stats()
    assert stats["messages_received"] == 11
    assert stats["closed_bars_received"] == 8
    assert stats["errors"] == 8
    assert stats["counts_by_symbol_tf"] == {"EURUSD": {"m15": {"closed_bars_received": 6, "errors": 5}}}


def test_epps_normalizes_config_and_rejects_conflict(config):
    config.epps_filter_tfs = ["M1", "M5"]
    config.multi_currency_tfs = ["M15"]
    config.domino_oceanic_tfs = ["M15"]
    obs = CortexObserver(config)
    assert obs.epps_filter_tfs == {"m1", "m5"}
    assert obs.multi_currency_tfs == obs.domino_oceanic_tfs == {"m15"}
    obs.stop()
    config.domino_oceanic_tfs.append("m1")
    with pytest.raises(ValueError, match="Epps"):
        CortexObserver(config)


def test_writer_undated_restart_and_external_truncation(tmp_path, monkeypatch):
    import core.v10.v10_cortex_observer as module

    class Clock(datetime):
        day = 1

        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, cls.day, tzinfo=timezone.utc)

    monkeypatch.setattr(module, "datetime", Clock)
    writer = RotatingJsonlWriter(str(tmp_path), daily_rotation=False)
    writer.write("first")
    path = writer._current_file
    writer.close()
    Clock.day = 2
    writer = RotatingJsonlWriter(str(tmp_path), daily_rotation=False)
    try:
        writer.write("next")
        assert list(tmp_path.glob("*.jsonl")) == [path]
        path.write_text("", encoding="utf-8")
        writer.write("é")
        assert writer._current_size == len("é\n".encode("utf-8"))
        assert path.read_text(encoding="utf-8") == "é\n"
    finally:
        writer.close()


class TestCortexLiveIntegration:
    @staticmethod
    def test_live_observe_only_full_isolation(tmp_path, monkeypatch):
        import asyncio
        import builtins
        from unittest.mock import AsyncMock
        forbidden = ("numpy", "v10_fatman_v21", "optuna", "sentence_transformers", "sklearn", "v10_risk_shield", "v10_paper_learning")
        original_import = builtins.__import__
        def guarded(name, *args, **kwargs):
            assert not any(part in name for part in forbidden), name
            return original_import(name, *args, **kwargs)
        monkeypatch.setattr(builtins, "__import__", guarded)
        before = list(sys.path)
        import core.v10.v10_cortex_live as module
        monkeypatch.setenv("V10_CORTEX_OUTPUT_DIR", str(tmp_path / "out"))
        monkeypatch.setenv("V10_NEWS_LEDGER_PATH", str(tmp_path / "ledger"))
        monkeypatch.setenv("V10_CORTEX_OBSERVE_ONLY", "1")
        cfg = module.CortexConfig(observe_only=True, symbols=["GBPUSD", "EURUSD"],
                                  paper_ledger_path=str(tmp_path / "paper.db"),
                                  cot_log_path=str(tmp_path / "cot" / "log.jsonl"))
        cortex = module.CortexLive(cfg)
        try:
            assert sys.path == before
            for name in ("risk_shield", "paper_ledger", "strategies", "bayesian", "sizer", "cot_logger"):
                assert getattr(cortex, name) is None
            assert not (tmp_path / "out").exists()
            assert not (tmp_path / "paper.db").exists()
            assert not (tmp_path / "cot").exists()
            cortex._make_decision = AsyncMock(side_effect=AssertionError("decision"))
            cortex._should_decide = lambda *a: pytest.fail("decision gate")
            async def run():
                for symbol, tf, value in [("GBPUSD", "m1", 20), ("GBPUSD", "h1", 80), ("EURUSD", "m1", 30)]:
                    data = {"symbol": symbol, "bar_time": 1800000000, "close": 1.3,
                            "warmup_ok": 1, "forces": {c: {"value": value} for c in cortex.observer.CURRENCIES}}
                    payload = json.dumps(data).encode()
                    await cortex._process_message(f"forming.{tf}", payload)
                    assert tf not in cortex.observer.force_history.get(symbol, {})
                    await cortex._process_message(f"closed.{tf}", payload)
                    await cortex._process_message(f"closed.{tf}", payload)
                    assert list(cortex.observer.force_history[symbol][tf]["gbp"]) == [value]
                await module.CortexLive._make_decision(cortex, "h1", 1800000000)
                cortex._execute_paper_trade("id", "GBPUSD", "h1", "BUY", 1, 1, 1, 1800000000, 1, {})
            asyncio.run(run())
            assert list(cortex.force_history_by_tf[("GBPUSD", "m1")]["gbp"]) == [20]
            assert list(cortex.force_history_by_tf[("GBPUSD", "h1")]["gbp"]) == [80]
            assert ("EURUSD", "m1") not in cortex.force_history_by_tf
            assert cortex.observer.get_stats()["messages_received"] == 6
            assert cortex.get_stats()["risk_status"] is None
            assert cortex.stats["decisions_made"] == cortex.stats["paper_trades"] == 0
            assert cortex.observer.config.output_dir == str(tmp_path / "out")
            cortex._make_decision.assert_not_awaited()
        finally:
            cortex.stop()
            cortex.stop()


    @staticmethod
    def test_live_stop_cancels_tasks(tmp_path):
        import asyncio
        from core.v10.v10_cortex_live import CortexLive, CortexConfig
        cortex = CortexLive(CortexConfig(output_dir=str(tmp_path), news_ledger_path=str(tmp_path / "none")))
        async def run():
            task = asyncio.create_task(asyncio.sleep(1000))
            cortex.pending_decisions["test"] = task
            cortex.stop()
            await asyncio.gather(task, return_exceptions=True)
            assert task.cancelled()
            assert not cortex.pending_decisions
        asyncio.run(run())


    @staticmethod
    def test_live_main_finally(tmp_path, monkeypatch):
        import asyncio
        import core.v10.v10_cortex_live as module
        instances = []
        original = module.CortexLive
        class FailingLive(original):
            def __init__(self, cfg):
                super().__init__(cfg)
                instances.append(self)
            async def start(self):
                raise RuntimeError("controlled failure")
        monkeypatch.setattr(module, "CortexLive", FailingLive)
        monkeypatch.setenv("V10_CORTEX_OUTPUT_DIR", str(tmp_path / "out"))
        monkeypatch.setenv("V10_NEWS_LEDGER_PATH", str(tmp_path / "ledger"))
        monkeypatch.setenv("V10_CORTEX_OBSERVE_ONLY", "1")
        assert asyncio.run(module.main()) == 1
        assert instances[0].zmq_ctx.closed
        assert not (tmp_path / "out").exists()


    @staticmethod
    def test_live_hwm_and_socket_cleanup(tmp_path):
        import asyncio
        from unittest.mock import Mock, AsyncMock
        import core.v10.v10_cortex_live as module
        cortex = module.CortexLive(module.CortexConfig(output_dir=str(tmp_path), news_ledger_path=str(tmp_path / "none")))
        cortex.zmq_ctx.term()
        socket = Mock()
        cortex.observer.config.bootstrap_db_path = None
        socket.recv_multipart = AsyncMock(side_effect=asyncio.CancelledError)
        context = Mock()
        context.socket.return_value = socket
        context.closed = False
        cortex.zmq_ctx = context
        async def run():
            with pytest.raises(asyncio.CancelledError):
                await cortex.start()
        try:
            asyncio.run(run())
            socket.setsockopt.assert_any_call(module.zmq.RCVHWM, 1000)
        finally:
            cortex.stop()
        socket.close.assert_called_once_with(linger=0)



def _bootstrap_db(tmp_path, rows_by_tf, *, name="closed.db", without_rowid=False):
    import sqlite3
    path = tmp_path / name
    with sqlite3.connect(path) as conn:
        for tf, rows in rows_by_tf.items():
            conn.execute(f"CREATE TABLE closed_{tf} (symbol TEXT, bar_time INTEGER, close REAL, "
                         + ", ".join(f"f_{c} REAL" for c in CortexObserver.CURRENCIES)
                         + ", created_at TEXT, bar_time_utc INTEGER, warmup_ok INTEGER"
                         + (", PRIMARY KEY (symbol, bar_time)) WITHOUT ROWID" if without_rowid else ")"))
            conn.executemany(f"INSERT INTO closed_{tf} VALUES ({','.join('?' for _ in range(14))})", rows)
    return path


def _bootstrap_row(stamp, gbp=50, usd=50, *, others=50, created=None, marker=None, symbol="GBPUSD", close=1.3, warmup=1):
    forces = {c: others for c in CortexObserver.CURRENCIES}
    forces.update(gbp=gbp, usd=usd)
    return (symbol, stamp, close, *forces.values(), created, marker, warmup)


@pytest.mark.parametrize("tf", ["h4", "h1", "m15", "m5", "m1"])
def test_bootstrap_readonly_multitf_first_live(tmp_path, monkeypatch, tf):
    import sqlite3
    import core.v10.v10_cortex_observer as module
    now = 1800000000
    monkeypatch.setattr(module.time, "time", lambda: now)
    tfs = ["h4", "h1", "m15", "m5", "m1"]
    starts = {t: now - 50 * module.TF_SECONDS[t] for t in tfs}
    rows = {t: [_bootstrap_row(starts[t] + i * module.TF_SECONDS[t],
                               gbp=40 + i % 15 + j, usd=60 - i % 15 - j)
                for i in range(40)] for j, t in enumerate(tfs)}
    path = _bootstrap_db(tmp_path, rows)
    before = path.read_bytes()
    original_connect = sqlite3.connect
    connections, statements = [], []
    def readonly_connect(database, **kwargs):
        assert database == f"{path.resolve().as_uri()}?mode=ro"
        assert kwargs == {"uri": True, "timeout": 5.0, "isolation_level": None}
        conn = original_connect(database, **kwargs)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("CREATE TABLE forbidden (x)")
        conn.set_trace_callback(statements.append)
        connections.append(conn)
        return conn
    monkeypatch.setattr(module.sqlite3, "connect", readonly_connect)
    cfg = ObserverConfig(output_dir=str(tmp_path / "out"), news_ledger_path=str(tmp_path / "none"), timeframes=tfs)
    obs = CortexObserver(cfg)
    try:
        assert obs.bootstrap_from_closed_db(path) == dict.fromkeys(tfs, 40)
        assert statements[0] == "PRAGMA query_only = ON"
        for t in tfs:
            assert len(obs.force_history["GBPUSD"][t]["gbp"]) == 40
            assert obs.hourly_buckets["GBPUSD"][t]["gbp"]
            assert len(obs.velocity_history["GBPUSD"][t]["gu"]) == 39
            assert obs.hourly_velocity["GBPUSD"][t]["gu"]
            assert obs.last_bar_time[("GBPUSD", t)] == starts[t] + 39 * module.TF_SECONDS[t]
        assert obs.force_history["GBPUSD"]["h4"]["gbp"] is not obs.force_history["GBPUSD"]["h1"]["gbp"]
        assert obs.stats["contexts_logged"] == obs.stats["closed_bars_received"] == 0
        assert obs._pair_counts == {}
        assert not list(tmp_path.rglob("*.jsonl"))
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connections[0].execute("SELECT 1")
        assert path.read_bytes() == before
        values = {c: 50 for c in CortexObserver.CURRENCIES}
        values.update(gbp=90, usd=10)
        ctx = obs.process_closed_bar("GBPUSD", tf, starts[tf] + 40 * module.TF_SECONDS[tf], 1.3, values)
        assert ctx.dynamic_extreme
        assert ctx.quantile_mode in {"hourly_utc", "global_fallback"}
        assert obs.stats["contexts_logged"] == 1
        obs.stop()
        assert len(list((tmp_path / "out").glob("*.jsonl"))) == 1
    finally:
        obs.stop()


def test_bootstrap_normalization_dedup_validation_and_bounds(tmp_path, monkeypatch):
    import core.v10.v10_cortex_observer as module
    now = 1800000000
    monkeypatch.setattr(module.time, "time", lambda: now)
    base = now - 86400
    created = lambda ts: datetime.fromtimestamp(ts, timezone.utc).isoformat()
    rows = {}
    for tf in ("h4", "h1", "m30", "m15", "m5", "m1"):
        duration = module.TF_SECONDS[tf]
        rows[tf] = [
            _bootstrap_row(base + 7200, gbp=70, usd=30, created=created(base + duration), marker=base),
            _bootstrap_row(base, gbp=51, usd=49, created=created(base + duration + 2)),
            _bootstrap_row(base, gbp=52, usd=48, created=created(base + duration + 1)),
            _bootstrap_row(base + duration, gbp=58, usd=42, created=created(base + 2 * duration + 1)),
            _bootstrap_row(base + duration, gbp=59, usd=41, created=created(base + 2 * duration + 2)),
            _bootstrap_row(base + 2 * duration, gbp=80, usd=80, others=80),
            _bootstrap_row(base + 3 * duration, gbp=float("nan")),
            _bootstrap_row(base + 4 * duration, usd=float("inf")),
            _bootstrap_row(base + 5 * duration, close=float("inf")),
            _bootstrap_row(now - 70 * 86400),
            _bootstrap_row(now),  # Not yet closed.
            _bootstrap_row(base, symbol="EURUSD"),
        ]
    path = _bootstrap_db(tmp_path, rows)
    obs = CortexObserver(ObserverConfig(output_dir=str(tmp_path / "out"), news_ledger_path=str(tmp_path / "none")))
    try:
        counts = obs.bootstrap_from_closed_db(path)
        for tf in rows:
            assert counts[tf] == 3
            history = list(obs.force_history["GBPUSD"][tf]["gbp"])
            assert history == [51, 59, 80]
            assert obs.last_bar_time[("GBPUSD", tf)] == base + 2 * module.TF_SECONDS[tf]
        assert "EURUSD" not in obs.force_history
        assert obs.stats["errors"] == obs.stats["contexts_logged"] == 0
        assert not list(tmp_path.rglob("*.jsonl"))
        # Repeated bootstrap cannot replay samples already in causal history.
        assert not any(obs.bootstrap_from_closed_db(path).values())
    finally:
        obs.stop()


@pytest.mark.parametrize("kind", ["absent", "empty", "corrupt", "missing_table", "missing_columns"])
def test_bootstrap_cold_fallback(tmp_path, caplog, kind):
    import sqlite3
    path = tmp_path / "closed.db"
    if kind == "empty":
        path.touch()
    elif kind == "corrupt":
        path.write_bytes(b"not a sqlite database")
    elif kind in {"missing_table", "missing_columns"}:
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE " + ("closed_h1" if kind == "missing_columns" else "other") + " (symbol TEXT)")
    obs = CortexObserver(ObserverConfig(output_dir=str(tmp_path / "out"), news_ledger_path=str(tmp_path / "none"), timeframes=["h1"]))
    try:
        before = path.read_bytes() if path.exists() else None
        with caplog.at_level(logging.WARNING):
            assert obs.bootstrap_from_closed_db(path) == {}
        assert "bootstrap" in caplog.text
        assert obs.force_history == {}
        assert obs.stats["contexts_logged"] == 0
        assert not list(tmp_path.rglob("*.jsonl"))
        assert (path.read_bytes() if path.exists() else None) == before
    finally:
        obs.stop()


def test_bootstrap_config_defaults_and_optout(monkeypatch):
    from core.v10.v10_cortex_live import CortexConfig
    monkeypatch.delenv("V10_CORTEX_BOOTSTRAP_DB", raising=False)
    assert ObserverConfig().bootstrap_db_path is None
    from pathlib import Path
    assert CortexConfig(observe_only=True).bootstrap_db_path == str(
        Path(__file__).resolve().parents[1] / "data" / "v10_closed.db")
    assert CortexConfig(observe_only=False).bootstrap_db_path is None
    monkeypatch.setenv("V10_CORTEX_BOOTSTRAP_DB", "temporary.db")
    assert ObserverConfig().bootstrap_db_path == CortexConfig().bootstrap_db_path == "temporary.db"
    monkeypatch.setenv("V10_CORTEX_BOOTSTRAP_DB", "")
    assert ObserverConfig().bootstrap_db_path is CortexConfig().bootstrap_db_path is None


def test_bootstrap_matches_causal_live_state(tmp_path, monkeypatch):
    import core.v10.v10_cortex_observer as module
    monkeypatch.setattr(module.time, "time", lambda: 1800000000)
    rows = [_bootstrap_row(1799900000 + i * 3600, gbp=45 + i / 2, usd=55 - i / 2) for i in range(25)]
    path = _bootstrap_db(tmp_path, {"h1": rows})
    warm = CortexObserver(ObserverConfig(output_dir=str(tmp_path / "warm"), news_ledger_path=str(tmp_path / "none"), timeframes=["h1"]))
    live = CortexObserver(ObserverConfig(output_dir=str(tmp_path / "live"), news_ledger_path=str(tmp_path / "none"), timeframes=["h1"]))
    try:
        warm.bootstrap_from_closed_db(path)
        for row in rows:
            live.process_closed_bar(row[0], "h1", row[1], row[2], dict(zip(CortexObserver.CURRENCIES, row[3:11])))
        for name in ("force_history", "hourly_buckets", "velocity_history", "hourly_velocity",
                     "tail_persistence", "last_forces", "last_bar_time"):
            assert getattr(warm, name) == getattr(live, name)
        assert warm.tail_persistence["GBPUSD"]["h1"]["gbp"] > 0
        assert not list((tmp_path / "warm").glob("*.jsonl"))
    finally:
        warm.stop()
        live.stop()


def test_live_bootstrap_and_idle_heartbeat(tmp_path, monkeypatch, caplog):
    import asyncio
    from unittest.mock import Mock, AsyncMock
    import core.v10.v10_cortex_live as module
    import core.v10.v10_cortex_observer as observer_module

    path = _bootstrap_db(tmp_path, {"h1": [_bootstrap_row(1700000000 + 3600 * i) for i in range(20)]})
    monkeypatch.setattr(observer_module.time, "time", lambda: 1700100000)
    monkeypatch.setenv("V10_CORTEX_HEARTBEAT_SEC", "0.001")
    cortex = module.CortexLive(module.CortexConfig(
        bootstrap_db_path=str(path), output_dir=str(tmp_path / "out"),
        news_ledger_path=str(tmp_path / "none"), timeframes=["h1"]))
    cortex.zmq_ctx.term()
    socket = Mock()
    context = Mock(closed=False)
    context.socket.return_value = socket
    context.term.side_effect = lambda: setattr(context, "closed", True)
    cortex.zmq_ctx = context
    get_stats = cortex.observer.get_stats
    stats = Mock()

    def flaky_stats():
        if stats.call_count == 1:
            raise RuntimeError("controlled heartbeat failure")
        return get_stats()

    stats.side_effect = flaky_stats
    monkeypatch.setattr(cortex.observer, "get_stats", stats)
    monkeypatch.setattr(module, "CortexLive", lambda cfg: cortex)

    async def run():
        async def idle():
            await asyncio.Event().wait()

        frames = iter([[b"extra"], [b"too", b"many", b"frames"]])
        async def receive():
            frame = next(frames, None)
            return frame if frame is not None else await idle()

        socket.recv_multipart = AsyncMock(side_effect=receive)
        task = asyncio.create_task(module.main())
        try:
            async with asyncio.timeout(3):
                while "history_by_tf={'GBPUSD': {'h1': 20}}" not in caplog.text:
                    await asyncio.sleep(0.001)
        finally:
            task.cancel()
            assert await task == 0

    with caplog.at_level(logging.INFO):
        asyncio.run(run())
    assert cortex._heartbeat_task is None
    assert context.closed
    assert cortex.observer.stats["contexts_logged"] == 0
    assert "bootstrap_bars_by_tf={'h1': 20}" in caplog.text
    assert str((tmp_path / "out").resolve()) in caplog.text
    assert "controlled heartbeat failure" in caplog.text
    assert "msgs=0 closed=0 logged=0 errors=0 uptime=" in caplog.text
    assert "macro_err=0" in caplog.text
    assert caplog.text.count("frames reçues") == 1


def test_live_stop_interrupts_bootstrap_before_socket(tmp_path, monkeypatch):
    import asyncio
    from unittest.mock import Mock
    from core.v10.v10_cortex_live import CortexConfig, CortexLive

    cortex = CortexLive(CortexConfig(output_dir=str(tmp_path), news_ledger_path=str(tmp_path / "none")))
    cortex.zmq_ctx.term()
    cortex.zmq_ctx = Mock(closed=False)

    async def run():
        started = asyncio.Event()
        loop = asyncio.get_running_loop()

        def bootstrap(_):
            loop.call_soon_threadsafe(started.set)
            assert cortex.observer._stop_event.wait(timeout=2)
            return {}

        monkeypatch.setattr(cortex.observer, "bootstrap_from_closed_db", bootstrap)
        task = asyncio.create_task(cortex.start())
        await asyncio.wait_for(started.wait(), timeout=2)
        cortex.stop()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(run())
    cortex.zmq_ctx.socket.assert_not_called()
    assert cortex._observer_task is None


@pytest.mark.parametrize("value", ["nan", "inf", "0", "-1", "invalid"])
def test_invalid_heartbeat_config(monkeypatch, value):
    from core.v10.v10_cortex_live import CortexConfig

    monkeypatch.setenv("V10_CORTEX_HEARTBEAT_SEC", value)
    with pytest.raises(ValueError):
        CortexConfig()


@pytest.mark.parametrize("version", [(3, 11), (3, 12), (3, 14)])
def test_windows_selector_entrypoint(monkeypatch, version):
    from types import SimpleNamespace
    from unittest.mock import Mock
    import core.v10.v10_cortex_live as module

    async def fake_main():
        return 0

    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32", version_info=version))
    monkeypatch.setattr(module, "main", fake_main)
    policy, selector = object(), object()
    setter = Mock()
    run = Mock(side_effect=lambda coro, **kwargs: coro.close() or 0)
    monkeypatch.setattr(module, "asyncio", SimpleNamespace(
        WindowsSelectorEventLoopPolicy=lambda: policy, set_event_loop_policy=setter,
        SelectorEventLoop=selector, run=run))
    assert module._run_main() == 0
    if version < (3, 12):
        setter.assert_called_once_with(policy)
        assert not run.call_args.kwargs
    else:
        setter.assert_not_called()
        assert run.call_args.kwargs == {"loop_factory": selector}


def test_bootstrap_readonly_wal_reserved_path(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing
    import core.v10.v10_cortex_observer as module

    now = 1800000000
    monkeypatch.setattr(module.time, "time", lambda: now)
    path = _bootstrap_db(tmp_path, {"m1": [_bootstrap_row(now - 120)]},
                         name="closed #% archive.db", without_rowid=True)
    obs = CortexObserver(ObserverConfig(timeframes=["m1"], output_dir=str(tmp_path / "out"),
                                         news_ledger_path=str(tmp_path / "none")))
    try:
        with closing(sqlite3.connect(path, isolation_level=None)) as writer:
            assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("UPDATE closed_m1 SET f_gbp=90")
            before = path.read_bytes()
            assert obs.bootstrap_from_closed_db(path) == {"m1": 1}
            assert list(obs.force_history["GBPUSD"]["m1"]["gbp"]) == [50]
            assert writer.in_transaction and path.read_bytes() == before
            writer.rollback()
            assert writer.execute("SELECT f_gbp FROM closed_m1").fetchone() == (50,)
    finally:
        obs.stop()


def test_bootstrap_utc_summer_native_and_copied_marker(tmp_path, monkeypatch):
    import core.v10.v10_cortex_observer as module

    now = 1787000000
    monkeypatch.setattr(module.time, "time", lambda: now)
    summer = now - 60
    native = now - 180
    copied = now - 240
    fallback = now - 300
    iso = datetime.fromtimestamp(summer - 60, timezone.utc).isoformat()
    path = _bootstrap_db(tmp_path, {"m1": [
        _bootstrap_row(summer + 10800, gbp=54, marker=summer),
        _bootstrap_row(summer - 60 + 10800, gbp=53, marker=iso),
        _bootstrap_row(native, gbp=52, marker=native, created=str((native + 60) * 1000)),
        _bootstrap_row(copied + 7200, gbp=51, marker=copied + 7200, created=str(copied + 60)),
        _bootstrap_row(fallback + 7200, gbp=50, marker="0", created=str(fallback + 60)),
        _bootstrap_row(now + 10800, gbp=90, marker=now),
    ]})
    obs = CortexObserver(ObserverConfig(timeframes=["m1"], news_ledger_path=str(tmp_path / "none")))
    try:
        assert obs.bootstrap_from_closed_db(path) == {"m1": 5}
        assert obs.last_bar_time[("GBPUSD", "m1")] == summer
        assert list(obs.force_history["GBPUSD"]["m1"]["gbp"]) == [50, 51, 52, 53, 54]
    finally:
        obs.stop()


def test_bootstrap_dedup_skips_corrupt_priority_and_uses_rowid(tmp_path, monkeypatch):
    import core.v10.v10_cortex_observer as module

    now = 1800000000
    stamp = now - 3600
    monkeypatch.setattr(module.time, "time", lambda: now)
    path = _bootstrap_db(tmp_path, {"m15": [
        _bootstrap_row(stamp, gbp=51, created=stamp + 901),
        _bootstrap_row(stamp, gbp=52, created=stamp + 901),
        _bootstrap_row(stamp, gbp=101, created=stamp + 902),
        _bootstrap_row(stamp, close=0, created=stamp + 903),
        _bootstrap_row(stamp, others=90, created=stamp + 904, warmup=0),
        _bootstrap_row(stamp + 900 + 10800, gbp=55, marker=stamp + 900),
        _bootstrap_row(stamp + 900, gbp=-1),
    ]})
    obs = CortexObserver(ObserverConfig(timeframes=["m15"], news_ledger_path=str(tmp_path / "none")))
    try:
        assert obs.bootstrap_from_closed_db(path) == {"m15": 2}
        assert list(obs.force_history["GBPUSD"]["m15"]["gbp"]) == [52, 55]
        assert obs.get_stats()["errors"] == 0
    finally:
        obs.stop()


@pytest.mark.parametrize("gap", [False, True])
def test_bootstrap_live_transition(tmp_path, monkeypatch, gap):
    import core.v10.v10_cortex_observer as module

    start = 1799900000
    monkeypatch.setattr(module.time, "time", lambda: start + 40 * 60)
    rows = [_bootstrap_row(start + i * 60 + (600 if i >= 5 else 0), gbp=40 + i, usd=60 - i)
            for i in range(25)]
    path = _bootstrap_db(tmp_path, {"m1": rows})
    obs = CortexObserver(ObserverConfig(timeframes=["m1"], news_ledger_path=str(tmp_path / "none")))
    references = obs._reference_bounds
    evaluated = []

    def spy(history, hourly, slot, currencies):
        evaluated.append(currencies)
        return references(history, hourly, slot, currencies)

    monkeypatch.setattr(obs, "_reference_bounds", spy)
    try:
        assert obs.bootstrap_from_closed_db(path) == {"m1": 25}
        assert evaluated == [module.LEVEL_CURRENCIES] * 20
        previous = obs.tail_persistence["GBPUSD"]["m1"]["gbp"]
        assert previous > 1
        values = {c: 50 for c in CortexObserver.CURRENCIES}
        values.update(gbp=94, usd=6)
        last = rows[-1][1]
        for duplicate in (last, last - 60):
            assert obs.process_closed_bar("GBPUSD", "m1", duplicate, 1.3, values) is None
        assert obs.tail_persistence["GBPUSD"]["m1"]["gbp"] == previous
        ctx = obs.process_closed_bar("GBPUSD", "m1", last + (120 if gap else 60), 1.3, values)
        assert ctx.level_tail_persistence["gbp"] == (1 if gap else previous + 1)
        assert (ctx.velocity_extreme is None) == gap
    finally:
        obs.stop()


def test_bootstrap_m1_20000_rows_under_two_seconds(tmp_path, monkeypatch):
    import time
    import core.v10.v10_cortex_observer as module

    now = 1800000000
    monkeypatch.setattr(module.time, "time", lambda: now)
    rows = (_bootstrap_row(now - i * 60, gbp=40 + i % 21, usd=60 - i % 21)
            for i in range(1, 20001))
    path = _bootstrap_db(tmp_path, {"m1": rows}, without_rowid=True)
    obs = CortexObserver(ObserverConfig(timeframes=["m1"], news_ledger_path=str(tmp_path / "none")))
    try:
        started = time.perf_counter()
        assert obs.bootstrap_from_closed_db(path) == {"m1": 14400}
        elapsed = time.perf_counter() - started
        assert elapsed < 2, f"Bootstrap M1: {elapsed:.3f}s"
        assert obs.get_stats()["contexts_logged"] == 0
    finally:
        obs.stop()


@pytest.mark.parametrize(("spread", "expected"), [
    (12.345, 12.35), (0, 0), (None, None), (-1, None), (float("nan"), None),
    (float("inf"), None), ("12", None), (True, None),
])
def test_spread_points_propagation(observer, spread, expected):
    stamp = 1800000000
    data = {"symbol": "GBPUSD", "bar_time": stamp, "close": 1.3,
            "forces": {c: 50 for c in CortexObserver.CURRENCIES}, "spread_points": spread}
    ctx = observer.process_message(b"closed.h1", data)
    assert ctx is not None
    assert ctx.spread_points == expected
    assert json.loads(ctx.to_json())["spread_points"] == expected
    assert observer.get_stats()["errors"] == 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    raise SystemExit(pytest.main([__file__, "-v", "--tb=short"]))

@pytest.mark.parametrize("warm,quality", [(0, "low_warmup"), (None, "unknown_warmup"), (1, "sum8_warn")])
def test_bridge_m15_warmup_gate(observer, warm, quality):
    payload = {"symbol": "GBPUSD", "bar_time": 1800000000, "close": 1.3, "tick_volume": 123,
               "forces": dict.fromkeys(observer.CURRENCIES, 42), "open": 1.31, "high": 1.32, "low": 1.29}
    if warm is not None:
        payload["warmup_ok"] = warm
    ctx = observer.process_message("closed.m15", payload)
    assert ctx.sdi_quality == quality and ctx.tick_volume == 123 and ctx.bar_close == 1.3
    assert (ctx.bar_open, ctx.bar_high, ctx.bar_low) == (1.31, 1.32, 1.29)
    assert ctx.sum8 == (336 if warm == 1 else None)
    assert ctx.sum8_warn is (warm == 1)
    assert bool(observer.force_history) is (warm == 1)
