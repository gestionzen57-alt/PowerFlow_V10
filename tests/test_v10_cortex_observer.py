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
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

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
    assert cache.get_macro_tag(0) is None


def test_macro_cache_tolerates_corrupt_json(tmp_path):
    """MacroTagCache handles corrupt JSON gracefully."""
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not valid json}", encoding="utf-8")
    cache = MacroTagCache(str(corrupt))
    assert cache.get_macro_tag(0) is None


def test_macro_cache_reloads_on_mtime_change(tmp_news_ledger):
    """MacroTagCache reloads when file mtime changes."""
    cache = MacroTagCache(str(tmp_news_ledger), window_min=15)

    # Initial load
    bar_time = int(datetime(2026, 12, 1, 12, 30, tzinfo=timezone.utc).timestamp())
    assert cache.get_macro_tag(bar_time) == "TIER1"

    # Modify file
    time.sleep(0.01)  # Ensure mtime changes
    data = [{"event_utc": "2026-12-01T12:30:00Z", "currency": "USD", "title": "CPI", "impact": "High", "source": "faireconomy"}]
    tmp_news_ledger.write_text(json.dumps(data), encoding="utf-8")

    # Should reload and still find TIER1
    assert cache.get_macro_tag(bar_time) == "TIER1"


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
    content = files[0].read_text(encoding="utf-8").strip().split("\n")
    assert len(content) == 2
    assert json.loads(content[0])["test"] == 1
    assert json.loads(content[1])["test"] == 2


def test_jsonl_writer_rotates_on_size(tmp_observer_dir):
    """RotatingJsonlWriter rotates when size exceeded."""
    writer = RotatingJsonlWriter(str(tmp_observer_dir), max_size_mb=0.001, daily_rotation=False)  # ~1KB

    # Write enough to trigger rotation
    for i in range(200):
        writer.write(f'{{"idx": {i}, "data": "x" * 50}}')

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

def create_forces(base: float = 50.0, spread: float = 10.0) -> Dict[str, Dict[str, float]]:
    """Create forces dict with controllable spread."""
    # Spread currencies around base
    offsets = [-3, -2, -1, 0, 1, 2, 3, 4]  # 8 currencies
    currencies = ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]
    return {c: {"value": base + o * spread / 4} for c, o in zip(currencies, offsets)}


def test_dynamic_extreme_detection(observer):
    """Detects GBP/USD at P10/P90 extremes."""
    symbol = "GBPUSD"
    tf = "m15"
    base_time = int(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp())

    # Feed 20 bars with GBP around 50, USD around 50
    for i in range(20):
        forces = create_forces(base=50.0, spread=10.0)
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
    assert ctx.basket_node["count"] >= 4  # At least some compressed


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

    # Even if no context detected, we can test metrics via process_closed_bar internals
    g_u, e_g, sum8 = observer._compute_core_metrics(symbol, tf)
    assert g_u == 30.0   # 70 - 40
    assert e_g == -10.0  # 60 - 70
    assert sum8 == 420.0 # sum of all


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
        forces = create_forces(base=50.0 + (i % 20) - 10, spread=8.0)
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
            "forces": create_forces(50.0, 10.0),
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
    # bars_received should count all messages
    assert observer.stats["bars_received"] == 21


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
        forces = create_forces(50.0, 10.0)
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

    assert "bars_received" in stats
    assert "contexts_logged" in stats
    assert "dynamic_extreme_count" in stats
    assert "domino_oceanic_count" in stats
    assert "basket_node_count" in stats
    assert "macro_tag_hits" in stats
    assert "uptime_sec" in stats
    assert "history_sizes" in stats
    assert stats["bars_received"] == 21  # 20 warmup closed + 1 extreme closed
    assert stats["dynamic_extreme_count"] == 1
    assert stats["history_sizes"][symbol][tf]["gbp"] <= observer.config.history_maxlen


# ──────────────────────────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    pytest.main([__file__, "-v", "--tb=short"])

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


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), "50", None, True])
def test_bad_forces_atomic_rejection(observer, bad):
    forces = create_forces()
    forces["nzd"]["value"] = bad
    observer.process_closed_bar("GBPUSD", "m15", 1800000000, 1.3, forces)
    assert not observer.force_history
    assert not observer.last_bar_time
    assert observer.stats["errors"] == 1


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


@pytest.mark.parametrize("tf,flag", [("m1", False), ("m5", False), ("m15", True), ("m30", True), ("h1", True), ("h4", True)])
def test_sum8_is_logged_without_filter(observer, tf, flag):
    forces = {c: {"value": 99.123} for c in observer.CURRENCIES}
    ctx = observer.process_closed_bar("GBPUSD", tf, 1800000000, 1.3, forces)
    assert ctx is not None
    assert ctx.sum8 == pytest.approx(sum(99.123 for _ in range(8)))
    assert ctx.sum8_out_of_range is flag
    assert json.loads(ctx.to_json())["sum8"] == ctx.sum8


def test_cache_lkg_naive_priority_and_explicit_end(tmp_path):
    path = tmp_path / "ledger.json"
    events = [
        {"event_utc": "2026-12-01T12:00:00", "window_end_utc": "2026-12-01T12:01:00", "source": "fixed_window", "title": "ROLLOVER"},
        {"event_utc": "2026-12-01T12:00:00", "window_end_utc": "2026-12-01T12:01:00", "source": "fixed_window", "title": "WMR_FIX"},
        {"event_utc": "2026-12-01T12:00:00", "impact": "High"},
    ]
    path.write_text(json.dumps({"events": events}), encoding="utf-8")
    cache = MacroTagCache(str(path))
    stamp = int(datetime(2026, 12, 1, 12, tzinfo=timezone.utc).timestamp())
    assert cache.get_macro_tag(stamp) == "TIER1"
    path.write_text("{", encoding="utf-8")
    assert cache.get_macro_tag(stamp) == "TIER1"
    path.unlink()
    assert cache.get_macro_tag(stamp) == "TIER1"
    path.write_text(json.dumps(events[:2]), encoding="utf-8")
    assert cache.get_macro_tag(stamp) == "WMR_FIX"
    assert cache.get_macro_tag(stamp + 120) is None  # valid end forbids +/- fallback


@pytest.mark.parametrize("iso,tag", [
    ("2026-07-01T14:50:00+00:00", "WMR_FIX"),
    ("2026-12-01T15:50:00+00:00", "WMR_FIX"),
    ("2026-03-16T20:30:00+00:00", "ROLLOVER"), # US/UK DST differs
    ("2026-12-01T21:30:00+00:00", "ROLLOVER"),
    ("2026-07-01T16:30:00+00:00", None),
])
def test_cache_dst_fallback(tmp_path, iso, tag):
    cache = MacroTagCache(str(tmp_path / "missing"))
    assert cache.get_macro_tag(int(datetime.fromisoformat(iso).timestamp())) == tag


@pytest.mark.parametrize("stamp", [0, -1, 1800000000000, float("nan"), float("inf"), "bad", True])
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
    restarted = RotatingJsonlWriter(str(path))
    restarted.max_size = 12
    restarted.write("x")
    assert restarted._current_file == writer._current_file
    assert restarted._current_size == 12
    Clock.day = 2
    restarted.write("é")
    assert restarted._current_file.name == "cortex_observer_20261202.jsonl"
    assert restarted._current_size == 3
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
    lines = [json.loads(line) for p in tmp_path.glob("*.jsonl") for line in p.read_text().splitlines()]
    assert sorted(row["x"] for row in lines) == list(range(101))
    assert writer._current_size == sum(p.stat().st_size for p in tmp_path.glob("*.jsonl"))


def test_live_observe_only_full_isolation(tmp_path, monkeypatch):
    import asyncio
    import builtins
    import importlib
    from unittest.mock import AsyncMock
    forbidden = ("optuna", "sentence_transformers", "sklearn", "v10_risk_shield", "v10_paper_learning")
    original_import = builtins.__import__
    def guarded(name, *args, **kwargs):
        assert not any(part in name for part in forbidden), name
        return original_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", guarded)
    before = list(sys.path)
    module = importlib.import_module("core.v10.v10_cortex_live")
    module = importlib.reload(module)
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
                        "forces": {c: {"value": value} for c in cortex.observer.CURRENCIES}}
                payload = json.dumps(data).encode()
                await cortex._process_message(f"forming.{tf}", payload)
                assert (symbol, tf) not in cortex.force_history_by_tf
                await cortex._process_message(f"closed.{tf}", payload)
                await cortex._process_message(f"closed.{tf}", payload)
                assert list(cortex.force_history_by_tf[(symbol, tf)]["gbp"]) == [value]
            await module.CortexLive._make_decision(cortex, "h1", 1800000000)
            cortex._execute_paper_trade("id", "GBPUSD", "h1", "BUY", 1, 1, 1, 1800000000, 1, {})
        asyncio.run(run())
        assert cortex.get_stats()["risk_status"] is None
        assert cortex.stats["decisions_made"] == cortex.stats["paper_trades"] == 0
        assert cortex.observer.config.output_dir == str(tmp_path / "out")
        cortex._make_decision.assert_not_awaited()
    finally:
        cortex.stop()
        cortex.stop()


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


def test_cache_reload_same_mtime_changed_size(tmp_path):
    import os
    path = tmp_path / "ledger.json"
    path.write_text("[]")
    cache = MacroTagCache(str(path))
    stamp = 1800000000
    cache.get_macro_tag(stamp)
    stat = path.stat()
    event = {"event_utc": datetime.fromtimestamp(stamp, timezone.utc).isoformat(), "impact": "High"}
    path.write_text(json.dumps([event]))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert cache.get_macro_tag(stamp) == "TIER1"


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


def test_live_hwm_and_socket_cleanup(tmp_path):
    import asyncio
    from unittest.mock import Mock, AsyncMock
    import core.v10.v10_cortex_live as module
    cortex = module.CortexLive(module.CortexConfig(output_dir=str(tmp_path), news_ledger_path=str(tmp_path / "none")))
    cortex.zmq_ctx.term()
    socket = Mock()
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
