#!/usr/bin/env python3
"""
v10_cortex_observer.py — Cortex Pure Observer (Zone 1, Vase 4)
Mode observabilité cognitive pure : zéro décision, zéro exécution, zéro dépendance lourde.
Architecture: Consomme forces SDI TCSWL 600+ par (symbol, tf), journalise contextes vivants + macro_tag.
"""

from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
import threading
import time
from bisect import bisect_right
from collections import defaultdict, deque
from dataclasses import dataclass, field, fields
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from hashlib import blake2b
from itertools import groupby
from numbers import Integral, Real
from pathlib import Path
from statistics import median
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CURRENCIES = ("usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd")
CURRENCY_SET = frozenset(CURRENCIES)
LEVEL_CURRENCIES = ("gbp", "usd")
TF_SECONDS = dict(m1=60, m5=300, m15=900, m30=1800, h1=3600, h4=14400, d1=86400, w1=604800)
LONDON = "Europe/London"
NEW_YORK = "America/New_York"


def observer_output_dir():
    return os.environ.get("V10_CORTEX_OUTPUT_DIR") or str(Path(__file__).resolve().parents[2] / "exports" / "cortex_observer")


def observer_ledger_path():
    return os.environ.get("V10_NEWS_LEDGER_PATH") or str(Path(__file__).resolve().parents[2] / "exports" / "v10_news_ledger.json")


def finite_number(value):
    try:
        return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)
    except (OverflowError, TypeError, ValueError):
        return False


def valid_bar_time(value):
    return isinstance(value, Integral) and not isinstance(value, bool) and 0 < value < 100_000_000_000


@lru_cache(maxsize=256)
def _ewma_weights(length, decay):
    weights = tuple(decay ** age for age in range(length - 1, -1, -1))
    total = math.fsum(weights)
    effective = total ** 2 / math.fsum(weight ** 2 for weight in weights)
    return weights, total, effective


def _ewma_quantiles(values, qs, decay, min_effective, *, validate=False):
    """Interpolate the weighted CDF at the centers of the sample weights."""
    if not len(values) or not 0 < decay < 1:
        return None
    if validate and not all(finite_number(value) for value in values):
        return None
    weights, total, effective = _ewma_weights(len(values), decay)
    if effective + 1e-12 < min_effective:
        return None
    # Give tied values symmetric endpoints without shrinking the plateau.
    pairs = sorted(zip(values, weights), key=lambda pair: pair[0])
    positions, sorted_values = [], []
    cumulative = 0.0
    for value, group in groupby(pairs, key=lambda pair: pair[0]):
        group_weights = [weight for _, weight in group if weight]
        weight = math.fsum(group_weights)
        if weight:
            edge = 0.5 * weight / len(group_weights)
            positions.append((cumulative + edge) / total)
            sorted_values.append(float(value))
            if len(group_weights) > 1:
                positions.append((cumulative + weight - edge) / total)
                sorted_values.append(float(value))
            cumulative += weight

    result = []
    for q in qs:
        index = bisect_right(positions, q)
        if index == 0:
            result.append(sorted_values[0])
        elif index == len(positions):
            result.append(sorted_values[-1])
        else:
            fraction = (q - positions[index - 1]) / (positions[index] - positions[index - 1])
            result.append((1 - fraction) * sorted_values[index - 1] + fraction * sorted_values[index])
    return tuple(result)


def ewma_quantile(values: List[float], q: float, decay: float = 0.94,
                  min_effective: float = 10.0) -> Optional[float]:
    """Weighted sample quantile, requiring ten effective observations by default."""
    if not finite_number(q) or not 0 < q < 1 or not finite_number(min_effective) or min_effective < 1:
        return None
    result = _ewma_quantiles(values, (q,), decay, min_effective, validate=True)
    return result[0] if result is not None else None


def compute_ilr_balances(forces: Dict[str, float], eps: float = 1.0) -> Dict[str, float]:
    """Four orthogonal SBP contrasts of eight regularized SDI scores.

    The symmetric log-ratio around neutral 50 assigns opposite scores to x
    and 100-x. Three within-group contrasts (carry and funding) are omitted.
    """
    if not finite_number(eps) or not 1 <= eps < 50:
        raise ValueError("ILR floor must be in [1, 50)")
    if any(c not in forces or not finite_number(forces[c]) or not 0 <= forces[c] <= 100
           for c in CURRENCIES):
        raise ValueError("ILR requires eight finite lowercase SDI scores in [0, 100]")
    scores = {
        c: 0.5 * math.log(max(forces[c], eps) / max(100 - forces[c], eps))
        for c in CURRENCIES
    }

    def balance(left, right):
        mean_left = math.fsum(scores[c] for c in left) / len(left)
        mean_right = math.fsum(scores[c] for c in right) / len(right)
        scale = math.sqrt(len(left) * len(right) / (len(left) + len(right)))
        return round(scale * (mean_left - mean_right), 4)

    carry = ("aud", "nzd", "cad")
    funding = ("jpy", "chf")
    european = ("gbp", "eur")
    return {
        "usd_vs_g7": balance(("usd",), european + carry + funding),
        "gbp_eur_vs_rest": balance(european, carry + funding),
        "carry_vs_funding": balance(carry, funding),
        "gbp_vs_eur": balance(("gbp",), ("eur",)),
    }


def compute_basket_dispersion(forces: Dict[str, float], exclude_usd: bool = False) -> float:
    """
    Population standard deviation of 8 (or 7 excl USD) currency forces.
    Returns dispersion rounded to 2 decimals.
    """
    currencies = ["eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"] if exclude_usd else \
                 ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]
    values = [forces[c] for c in currencies]
    if not values:
        return 0.0
    mean = sum(values) / len(values)
    var = sum((v - mean) ** 2 for v in values) / len(values)  # population variance
    return round(math.sqrt(var), 2)


def count_basket_node_ex_usd(forces: Dict[str, float], threshold: float = 4.0) -> int:
    """Count the largest non-USD cluster spanning strictly less than threshold."""
    return len(_non_usd_cluster(forces, threshold))


def _non_usd_cluster(forces, threshold):
    values = {c.lower(): value for c, value in forces.items() if c.lower() in CURRENCIES}
    ordered = sorted((value, c) for c, value in values.items() if c != "usd")
    best = []
    left = 0
    for right, (value, _) in enumerate(ordered):
        while left < right and value - ordered[left][0] >= threshold:
            left += 1
        if right - left + 1 > len(best):
            best = ordered[left:right + 1]
    return best


# ──────────────────────────────────────────────────────────────────────────────
# CONFIGURATION
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class ObserverConfig:
    """Configuration for Cortex Observer (lightweight, no heavy deps)."""
    # Input
    zmq_sub_addr: str = "tcp://127.0.0.1:5555"
    topics: List[str] = field(default_factory=lambda: ["forming.", "closed.", "ticks."])

    # TF identity (strict isolation per symbol+tf)
    symbols: List[str] = field(default_factory=lambda: ["GBPUSD"])
    timeframes: List[str] = field(default_factory=lambda: ["m1", "m5", "m15", "m30", "h1", "h4", "d1", "w1"])
    history_maxlen: int = 200  # bounded deque per (symbol, tf, currency)

    bootstrap_db_path: Optional[str] = field(
        default_factory=lambda: os.environ.get("V10_CORTEX_BOOTSTRAP_DB") or None)

    # Context detection thresholds
    dynamic_extreme_min_bars: int = 15  # need >=15 bars for P10/P90
    basket_node_threshold_pts: float = 4.0  # compression threshold in points
    domino_oceanic_tfs: List[str] = field(default_factory=lambda: ["m15", "m30", "h1", "h4"])

    # Macro tag join
    news_ledger_path: str = field(default_factory=observer_ledger_path)
    macro_tag_window_min: int = 15  # ±15 min for Tier-1

    # JSONL output with rotation
    output_dir: str = field(default_factory=observer_output_dir)
    jsonl_max_size_mb: float = 10
    jsonl_daily_rotation: bool = True

    # Logging
    log_level: str = "INFO"

    # Observe only flag
    observe_only: bool = True

    # ─── Acquis #1: Simplex/ILR Geometry ───
    # Multi-currency TFs (>= M15) for simplex calculations
    multi_currency_tfs: List[str] = field(default_factory=lambda: ["m15", "m30", "h1", "h4", "d1", "w1"])
    # ILR safe floor to avoid log(0)
    ilr_eps: float = 1.0

    # ─── Acquis #2: Hourly UTC Deseasonalized Quantiles ───
    # Minimum prior samples per London market slot before using seasonal quantiles
    min_hourly_samples: int = 15
    # Capacity per slot scales with cadence, capped at 120 samples in M1 and 300 otherwise.
    hourly_bucket_days: int = 60

    # ─── Acquis #3: EWMA Quantiles + Velocity ───
    # EWMA decay factor for quantile estimation (0.94 = half-life ~11 bars)
    ewma_decay: float = 0.94
    # Max length for velocity/delta history
    velocity_maxlen: int = 200
    ewma_min_effective: float = 10.0
    domino_min_bars: int = 10

    # ─── Acquis #5: Epps Boundary ───
    # TFs below this are considered noisy (Epps effect) and get multi-currency disabled
    epps_filter_tfs: List[str] = field(default_factory=lambda: ["m1", "m5"])


# ──────────────────────────────────────────────────────────────────────────────
# DATA STRUCTURES
# ──────────────────────────────────────────────────────────────────────────────

@dataclass(slots=True)
class ObserverContext:
    """Single observable context detected at bar close."""
    timestamp: str                    # ISO UTC
    symbol: str
    timeframe: str
    bar_time: int                     # epoch seconds
    bar_close: float

    # 3 Core context types (mutually non-exclusive)
    dynamic_extreme: Optional[Dict[str, Any]] = None      # GBP/USD vs P10/P90
    domino_oceanic: Optional[Dict[str, Any]] = None       # AUD/NZD vs GBP/USD + CAD/JPY
    basket_node: Optional[Dict[str, Any]] = None          # compressed currencies < 4pts

    # Macro tag join (cached from news ledger)
    macro_tag: Optional[str] = None                       # "TIER1", "WMR_FIX", "ROLLOVER", or None

    # Core metrics
    g_u: float = 0.0              # GBP - USD force delta
    e_g: Optional[float] = None              # EUR - GBP force delta
    sum8: Optional[float] = None             # sum of 8 currency forces
    tick_volume: int = 0

    # ─── Acquis #1: Simplex/ILR Geometry ───
    basket_dispersion_all: Optional[float] = None         # pop std of 8 forces
    basket_dispersion_ex_usd: Optional[float] = None      # pop std of 7 forces excl USD
    basket_node_ex_usd: Optional[int] = None              # non-USD currencies in < 4pts
    ilr_balances: Optional[Dict[str, float]] = None       # Four regularized SBP balances

    # ─── Acquis #2: Hourly UTC Deseasonalized Quantiles ───
    quantile_mode: Optional[str] = None                   # "hourly_utc" | "global_fallback" | "insufficient"
    hour_utc: Optional[int] = None                        # 0..23 of the closed bar

    market_hour_slot: Optional[int] = None                # London hour (H4: slot start)

    # ─── Acquis #3: EWMA Quantiles + Velocity ───
    velocity_extreme: Optional[Dict[str, Optional[str]]] = None     # {delta_gbp, delta_usd, delta_gu} -> "high"/"low"/"normal"/None
    level_tail_persistence: Optional[Dict[str, int]] = None  # {gbp, usd} -> consecutive bars at P90/P10

    # ─── Acquis #5: Epps Boundary ───
    epps_filtered: bool = False                           # True for M1/M5 (noisy TFs)

    # Metadata
    fatman_version: str = ""
    observer_version: str = "v2.0.0"

    sum8_out_of_range: bool = False
    spread_points: Optional[float] = None

    def to_json(self) -> str:
        return json.dumps(
            {item.name: getattr(self, item.name) for item in fields(self)},
            separators=(",", ":"), ensure_ascii=False, allow_nan=False,
        )


# ──────────────────────────────────────────────────────────────────────────────
# MACRO TAG CACHE (throttled content polling)
# ──────────────────────────────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def _warn_missing_market_zones():
    logging.warning("Zones IANA indisponibles, calendrier DST de secours actif")


@lru_cache(maxsize=2)
def _market_zone(name):
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        _warn_missing_market_zones()
        return None


@lru_cache(maxsize=32)
def _dst_utc_bounds(year, zone):
    # Modern EU rules (since 1996) and US rules (since 2007).
    def sunday_on_or_after(month, day, hour):
        dt = datetime(year, month, day, hour, tzinfo=timezone.utc)
        return dt + timedelta(days=(6 - dt.weekday()) % 7)

    if zone == LONDON:
        return sunday_on_or_after(3, 25, 1), sunday_on_or_after(10, 25, 1)
    return sunday_on_or_after(3, 8, 7), sunday_on_or_after(11, 1, 6)


def _market_time(utc, zone):
    tz = _market_zone(zone)
    if tz is None:
        start, end = _dst_utc_bounds(utc.year, zone)
        offset = (0 if zone == LONDON else -5) + int(start <= utc < end)
        tz = timezone(timedelta(hours=offset))
    return utc.astimezone(tz)


def _index_intervals(intervals):
    starts, ends = [], []
    for start, end in sorted(intervals):
        starts.append(start)
        ends.append(max(ends[-1], end) if ends else end)
    return starts, ends


def _in_intervals(index, stamp):
    starts, ends = index
    i = bisect_right(starts, stamp) - 1
    return i >= 0 and stamp <= ends[i]


class MacroTagCache:
    """Indexed ledger snapshot with throttled reload and last-good retention."""

    TAGS = ("TIER1", "WMR_FIX", "ROLLOVER")

    def __init__(self, ledger_path: str, window_min: int = 15, poll_sec: float = 5.0):
        self.ledger_path = Path(ledger_path)
        self.window_sec = window_min * 60
        self.poll_sec = poll_sec
        self._intervals = {tag: ((), ()) for tag in self.TAGS}
        self._coverage = {tag: ((), ()) for tag in self.TAGS[1:]}
        self._signature = None
        self._next_poll = 0.0
        self._last_error = None
        self.reload_errors = 0
        self._lock = threading.RLock()

    @staticmethod
    def _parse_utc(value):
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)

    def _build_index(self, events):
        intervals = {tag: [] for tag in self.TAGS}
        coverage = {tag: [] for tag in self.TAGS[1:]}
        for event in events:
            try:
                dt = self._parse_utc(event.get("event_utc", ""))
                stamp = dt.timestamp()
                start, end = stamp - self.window_sec, stamp + self.window_sec
                if event.get("source") == "fixed_window":
                    title = str(event.get("title", "")).upper()
                    tag = "WMR_FIX" if "WMR" in title else "ROLLOVER" if "ROLLOVER" in title else None
                    if tag is None:
                        continue
                    first_day = last_day = dt.date().toordinal()
                    try:
                        end_dt = self._parse_utc(event.get("window_end_utc", ""))
                        if end_dt >= dt:
                            start, end = stamp, end_dt.timestamp()
                            last_day = end_dt.date().toordinal()
                    except (ValueError, TypeError, AttributeError, OverflowError):
                        pass
                    coverage[tag].append((first_day, last_day))
                elif str(event.get("impact", "")).lower() == "high":
                    tag = "TIER1"
                else:
                    continue
                intervals[tag].append((start, end))
            except (ValueError, TypeError, AttributeError, OverflowError):
                continue
        return (
            {tag: _index_intervals(entries) for tag, entries in intervals.items()},
            {tag: _index_intervals(entries) for tag, entries in coverage.items()},
        )

    def _reload_if_needed(self) -> None:
        now = time.monotonic()
        if now < self._next_poll:
            return
        self._next_poll = now + self.poll_sec
        signature = None
        try:
            raw = self.ledger_path.read_bytes()
            # A fingerprint also detects in-place edits with unchanged Windows metadata.
            signature = blake2b(raw, digest_size=16).digest()
            if signature == self._signature:
                self._last_error = None
                return
            data = json.loads(raw.decode("utf-8"))
            if isinstance(data, dict):
                data = data.get("events")
            if not isinstance(data, list) or not all(isinstance(e, dict) for e in data):
                raise ValueError("Invalid events list")
            self._intervals, self._coverage = self._build_index(data)
            self._signature = signature
            self._last_error = None
        except (ValueError, OSError) as exc:
            self.reload_errors += 1
            error = (signature, type(exc), str(exc))
            if error != self._last_error:
                logging.warning("Ledger Cortex %s : %s", self.ledger_path, exc)
                self._last_error = error

    def get_macro_tag(self, bar_time: int) -> Optional[str]:
        if not valid_bar_time(bar_time):
            return None
        with self._lock:
            self._reload_if_needed()
            intervals, coverage = self._intervals, self._coverage
        if _in_intervals(intervals["TIER1"], bar_time):
            return "TIER1"
        utc = datetime.fromtimestamp(int(bar_time), tz=timezone.utc)
        day = utc.date().toordinal()
        for tag, zone, start, end in (
            ("WMR_FIX", LONDON, 15*3600+45*60, 16*3600+5*60),
            ("ROLLOVER", NEW_YORK, 16*3600, 18*3600),
        ):
            if _in_intervals(intervals[tag], bar_time):
                return tag
            if _in_intervals(coverage[tag], day):
                continue
            local = _market_time(utc, zone)
            second = local.hour * 3600 + local.minute * 60 + local.second
            weekday = local.weekday()
            if (weekday < 5 or (tag == "ROLLOVER" and weekday == 6)) and start <= second <= end:
                return tag
        return None


# ──────────────────────────────────────────────────────────────────────────────
# JSONL ROTATING WRITER (bounded memory, daily/size rotation)
# ──────────────────────────────────────────────────────────────────────────────

class RotatingJsonlWriter:
    """Thread-safe JSONL append with a persistent, explicitly flushed handle."""

    def __init__(self, output_dir: str, max_size_mb: float = 10, daily_rotation: bool = True):
        self.output_dir = Path(output_dir)
        if not finite_number(max_size_mb) or max_size_mb <= 0:
            raise ValueError("JSONL size limit must be positive and finite")
        self.max_size = max_size_mb * 1024 * 1024
        self.daily_rotation = daily_rotation
        self._current_file = None
        self._current_size = 0
        self._current_date = None
        self._stream = None
        self._lock = threading.RLock()

    def _rotate_if_needed(self, incoming_size):
        today = datetime.now(timezone.utc).strftime("%Y%m%d") if self.daily_rotation else ""
        if self._current_file is None or today != self._current_date:
            self.close()
            self.output_dir.mkdir(parents=True, exist_ok=True)
            stem = f"cortex_observer_{today}" if today else "cortex_observer_undated"
            self._base = self.output_dir / f"{stem}.jsonl"
            candidates = [(0, self._base)]
            for path in self.output_dir.glob(f"{stem}_*.jsonl"):
                suffix = path.stem[len(stem)+1:]
                if suffix.isascii() and suffix.isdigit():
                    candidates.append((int(suffix), path))
            self._sequence, self._current_file = max(candidates, key=lambda item: item[0])
            self._current_date = today

        self._current_size = (
            os.fstat(self._stream.fileno()).st_size if self._stream is not None
            else self._size_on_disk()
        )
        if self._current_size and self._current_size + incoming_size > self.max_size:
            self.close()
            self._sequence += 1
            self._current_file = self._base.with_name(f"{self._base.stem}_{self._sequence:03d}.jsonl")
            self._current_size = self._size_on_disk()

    def _size_on_disk(self):
        try:
            return self._current_file.stat().st_size
        except FileNotFoundError:
            return 0

    def close(self):
        with self._lock:
            if self._stream is not None:
                stream, self._stream = self._stream, None
                stream.close()

    def write(self, line: str) -> None:
        payload = (line + "\n").encode("utf-8")
        with self._lock:
            for attempt in range(5):
                try:
                    self._rotate_if_needed(len(payload))
                    if self._stream is None:
                        self._stream = open(self._current_file, "ab", buffering=0)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.025 * 2 ** attempt)
            try:
                if self._stream.write(payload) != len(payload):
                    raise OSError("Partial JSONL write")
                self._stream.flush()
            except OSError:
                try:
                    self._stream.truncate(self._current_size)
                finally:
                    self.close()
                    self._current_size = self._size_on_disk()
                raise
            self._current_size += len(payload)


# ──────────────────────────────────────────────────────────────────────────────
# CORTEX OBSERVER ENGINE (Pure Observer)
# ──────────────────────────────────────────────────────────────────────────────

class CortexObserver:
    """Observe closed SDI bars with bounded state per (symbol, timeframe)."""

    CURRENCIES = CURRENCIES
    OBSERVER_VERSION = "v2.0.0"

    def __init__(self, config: ObserverConfig):
        self.config = config
        self.symbols = {s.upper() for s in config.symbols}
        self.timeframes = {tf.lower() for tf in config.timeframes}
        self.epps_filter_tfs = {tf.lower() for tf in config.epps_filter_tfs}
        self.multi_currency_tfs = {tf.lower() for tf in config.multi_currency_tfs}
        self.domino_oceanic_tfs = {tf.lower() for tf in config.domino_oceanic_tfs}
        if not config.observe_only:
            raise ValueError("CortexObserver requires observe_only=True")
        if self.epps_filter_tfs & (self.multi_currency_tfs | self.domino_oceanic_tfs):
            raise ValueError("An Epps-filtered timeframe cannot enable multi-currency observations")
        if self.timeframes - TF_SECONDS.keys():
            raise ValueError("Observer timeframe without a nominal duration")
        if min(config.history_maxlen, config.velocity_maxlen, config.hourly_bucket_days,
               config.min_hourly_samples, config.dynamic_extreme_min_bars, config.domino_min_bars) < 1:
            raise ValueError("Observer history sizes and sample counts must be positive")
        if (not 0 < config.ewma_decay < 1 or not finite_number(config.ewma_min_effective)
                or config.ewma_min_effective < 1):
            raise ValueError("Invalid EWMA configuration")
        if not 1 <= config.ilr_eps < 50 or not 0 < config.basket_node_threshold_pts <= 100:
            raise ValueError("Invalid ILR floor or basket width")

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._next_spread_warning = 0.0
        self.macro_cache = MacroTagCache(config.news_ledger_path, config.macro_tag_window_min)
        self.writer = RotatingJsonlWriter(
            config.output_dir, config.jsonl_max_size_mb, config.jsonl_daily_rotation,
        )
        self.force_history = {}
        self.hourly_buckets = {}
        self.velocity_history = {}
        self.hourly_velocity = {}
        self.tail_persistence = {}
        self.last_bar_time = {}
        self.last_forces = {}
        self._pair_counts = {}
        self._started_at = time.monotonic()
        self.stats = {
            "messages_received": 0,
            "closed_bars_received": 0,
            "contexts_logged": 0,
            "dynamic_extreme_count": 0,
            "domino_oceanic_count": 0,
            "basket_node_count": 0,
            "macro_tag_hits": 0,
            "start_time": time.time(),
            "errors": 0,
        }

    def bootstrap_from_closed_db(self, db_path: str | Path) -> dict[str, int]:
        """Replay bounded closed history into causal state, without live counters or output."""
        path = Path(db_path)
        if not path.is_file():
            logging.warning("Cortex bootstrap: fichier absent %s", path)
            return {}
        loaded = {}
        staged = []
        conn = None
        try:
            conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True,
                                   timeout=5.0, isolation_level=None)
            conn.execute("PRAGMA query_only = ON")
            now = int(time.time())
            closed_tables = {row[1]: row[4] for row in conn.execute("PRAGMA main.table_list")
                             if row[2] == "table"}
            for tf in sorted(self.timeframes):
                if self._stop_event.is_set():
                    return {}
                table = f"closed_{tf}"
                if table not in closed_tables:
                    logging.warning("Cortex bootstrap: table absente %s", table)
                    continue
                columns = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')}
                force_columns = [f"f_{c}" for c in CURRENCIES]
                required = {"symbol", "bar_time", "close", *force_columns}
                if not required <= columns:
                    logging.warning("Cortex bootstrap: colonnes manquantes %s: %s", table, sorted(required - columns))
                    continue
                duration = TF_SECONDS[tf]
                days = min(self.config.hourly_bucket_days, {"m1": 10, "m5": 20}.get(tf, 366))
                span = days * 86400
                if tf in {"d1", "w1"}:
                    span = max(span, max(self.config.history_maxlen, self.config.velocity_maxlen + 1) * duration)
                lower = max(1, now - span)
                limit = min(250000, 2 * (span // duration + 2))
                selected = [f'"{c}"' for c in ("bar_time", "close", *force_columns)]
                selected.extend(f'"{c}"' if c in columns else "NULL" for c in ("created_at", "bar_time_utc"))
                # Production tables use a unique (symbol, bar_time) key WITHOUT ROWID.
                tie_column = "bar_time" if closed_tables[table] else "rowid"
                order = "bar_time DESC" if closed_tables[table] else "bar_time DESC, rowid DESC"
                projection = ", ".join(selected)
                check_sum = tf in {"h4", "h1", "m30", "m15"}
                for symbol in sorted(self.symbols):
                    best = {}
                    cursor = conn.execute(
                        f'SELECT {tie_column}, {projection} FROM "{table}" WHERE symbol=? AND bar_time>=? AND bar_time<=? '
                        f'ORDER BY {order} LIMIT ?', (symbol, lower, now + 10800, limit))
                    for tie, raw_stamp, close, *samples, created_at, bar_time_utc in cursor:
                        if self._stop_event.is_set():
                            return {}
                        if not valid_bar_time(raw_stamp) or not finite_number(close) or close <= 0:
                            continue
                        utc_stamp = bar_time_utc if valid_bar_time(bar_time_utc) else None
                        if utc_stamp is None and isinstance(bar_time_utc, str) and bar_time_utc.strip() not in ("", "0"):
                            try:
                                parsed = int(self._iso_epoch(bar_time_utc))
                                utc_stamp = parsed if valid_bar_time(parsed) else None
                            except (ValueError, OverflowError, OSError):
                                pass
                        created = self._created_epoch(created_at) if created_at is not None else None
                        stamp = raw_stamp
                        is_legacy = utc_stamp is not None and utc_stamp != raw_stamp
                        if is_legacy:
                            stamp = utc_stamp
                        elif created is not None and stamp + duration > created + 120:
                            stamp -= 7200
                            is_legacy = True
                        if stamp < lower or stamp + duration > now:
                            continue
                        values = self._values(dict(zip(CURRENCIES, samples)))
                        if values is None or (check_sum and not 350 <= math.fsum(values.values()) <= 450):
                            continue
                        priority = (is_legacy, -(created if created is not None else float("-inf")), -tie)
                        if stamp not in best or priority < best[stamp][0]:
                            best[stamp] = (priority, close, values)
                    bars = [(stamp, close, values) for stamp, (_, close, values) in sorted(best.items())]
                    tail_start = 0
                    for i in range(len(bars) - 1, 0, -1):
                        if 2 * (bars[i][0] - bars[i - 1][0]) > 3 * duration:
                            tail_start = i
                            break
                    staged.append((symbol, tf, bars, tail_start))
        except (sqlite3.Error, OSError, ValueError, TypeError, OverflowError) as exc:
            logging.warning("Cortex bootstrap indisponible %s, démarrage à froid: %s", path, exc)
            return {}
        finally:
            if conn is not None:
                conn.close()

        # Release the lock between batches so shutdown and snapshots can run.
        for symbol, tf, bars, tail_start in staged:
            key = (symbol, tf)
            loaded.setdefault(tf, 0)
            for offset in range(0, len(bars), 256):
                with self._lock:
                    for index, (stamp, close, values) in enumerate(bars[offset:offset + 256], offset):
                        if self._stop_event.is_set():
                            return loaded
                        if stamp <= self.last_bar_time.get(key, 0):
                            continue
                        self._process_closed_bar(symbol, tf, stamp, close, values, 0, "",
                                                 bootstrap=True, update_tails=index >= tail_start)
                        if self.last_bar_time.get(key) == stamp:
                            loaded[tf] += 1
        if not any(loaded.values()):
            logging.warning("Cortex bootstrap: aucun historique exploitable dans %s", path)
        logging.info("Cortex bootstrap %s: bars_by_tf=%s", path, loaded)
        return loaded

    @staticmethod
    def _iso_epoch(value):
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return (dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)).timestamp()

    @classmethod
    def _created_epoch(cls, value):
        try:
            stamp = float(value)
        except (ValueError, TypeError, OverflowError):
            try:
                stamp = cls._iso_epoch(value)
            except (ValueError, TypeError, OverflowError, OSError):
                return None
        return (stamp / 1000 if stamp > 1e12 else stamp) if math.isfinite(stamp) else None

    @staticmethod
    def _values(forces):
        if not isinstance(forces, dict):
            return None
        values = {}
        for ccy, data in forces.items():
            name = str(ccy).lower()
            if name in CURRENCY_SET:
                value = data.get("value") if isinstance(data, dict) else data
                if name in values or not finite_number(value) or not 0 <= value <= 100:
                    return None
                values[name] = float(value)
        return values if values.keys() == CURRENCY_SET else None

    def _count(self, field, key=None):
        self.stats[field] += 1
        if key is not None:
            self._pair_counts.setdefault(key, defaultdict(int))[field] += 1

    def _ensure_history_structure(self, symbol, tf):
        if tf in self.force_history.get(symbol, {}):
            return
        currencies = LEVEL_CURRENCIES if tf in self.epps_filter_tfs else CURRENCIES
        self.force_history.setdefault(symbol, {})[tf] = {
            c: deque(maxlen=self.config.history_maxlen) for c in currencies
        }
        self.velocity_history.setdefault(symbol, {})[tf] = {
            c: deque(maxlen=self.config.velocity_maxlen) for c in (*LEVEL_CURRENCIES, "gu")
        }
        self.tail_persistence.setdefault(symbol, {})[tf] = dict.fromkeys(LEVEL_CURRENCIES, 0)
        if tf not in {"d1", "w1"}:
            self.hourly_buckets.setdefault(symbol, {})[tf] = {c: {} for c in LEVEL_CURRENCIES}
            self.hourly_velocity.setdefault(symbol, {})[tf] = {c: {} for c in (*LEVEL_CURRENCIES, "gu")}

    @staticmethod
    def _market_slot(utc, tf):
        if tf in {"d1", "w1"}:
            return None
        hours = 4 if tf == "h4" else 1
        return _market_time(utc, LONDON).hour // hours * hours

    def _reference_bounds(self, history, hourly, slot, currencies):
        # The legacy JSON mode name is retained; market_hour_slot carries the slot.
        for source, minimum, mode in (
            ({c: hourly.get(c, {}).get(slot, ()) for c in currencies},
             self.config.min_hourly_samples, "hourly_utc"),
            (history, self.config.dynamic_extreme_min_bars, "global_fallback"),
        ):
            bars = len(source[currencies[0]])
            if bars < minimum:
                continue
            bounds = {
                c: _ewma_quantiles(source[c], (0.1, 0.9), self.config.ewma_decay, self.config.ewma_min_effective)
                for c in currencies
            }
            if all(value is not None for value in bounds.values()):
                return bounds, mode, bars
        return {}, "insufficient", 0

    @staticmethod
    def _classify(value, bounds, require_spread=False):
        if bounds is None:
            return None
        low, high = bounds
        if require_spread and high <= low:
            return "normal"
        if value > high:
            return "high"
        if value < low:
            return "low"
        return "normal"

    def _level_observation(self, values, bounds, mode, bars, tails):
        extremes = []
        for c in LEVEL_CURRENCIES:
            status = self._classify(values[c], bounds.get(c), require_spread=True)
            direction = 1 if status == "high" else -1 if status == "low" else 0
            if direction:
                p10, p90 = bounds[c]
                label, threshold = ("P90_HIGH", p90) if direction > 0 else ("P10_LOW", p10)
                extremes.append({"currency": c.upper(), "type": label, "value": round(values[c], 2),
                                 "threshold": round(threshold, 2)})
            previous = tails[c]
            tails[c] = previous + direction if previous * direction > 0 else direction
        if not extremes:
            return None
        return {
            "extremes": extremes,
            "gbp_p10": round(bounds["gbp"][0], 2), "gbp_p90": round(bounds["gbp"][1], 2),
            "usd_p10": round(bounds["usd"][0], 2), "usd_p90": round(bounds["usd"][1], 2),
            "bars_used": bars, "quantile_mode": mode,
        }

    def _detect_domino_oceanic(self, history, values):
        currencies = ("aud", "nzd", "gbp", "usd", "cad", "jpy")
        if any(len(history[c]) < self.config.domino_min_bars for c in currencies):
            return None

        def rank(c):
            value = values[c]
            return sum(1 if past < value else 0.5 if past == value else 0 for past in history[c]) / len(history[c])

        aud, nzd, gbp, usd, cad, jpy = ranks = tuple(rank(c) for c in currencies)
        divergence = abs(cad - jpy)
        if (min(aud, nzd) > 0.8 or max(aud, nzd) < 0.2) and 0.3 < gbp < 0.7 and 0.3 < usd < 0.7 and divergence > 0.4:
            return {
                "type": "domino_oceanic",
                "aud_nzd_rank_avg": round((aud + nzd) / 2, 3),
                "gbp_usd_rank_avg": round((gbp + usd) / 2, 3),
                "cad_jpy_rank_diff": round(divergence, 3),
                "ranks": {c.upper(): round(v, 3) for c, v in zip(currencies, ranks)},
            }
        return None

    def _detect_basket_node(self, values, cluster):
        threshold = self.config.basket_node_threshold_pts
        spread = max(values.values()) - min(values.values())
        if spread < threshold:
            selected = values
            scope = "all"
        elif len(cluster) >= 5 and all(abs(values["usd"] - value) >= threshold for value, _ in cluster):
            selected = {c: value for value, c in cluster}
            scope = "ex_usd"
            spread = cluster[-1][0] - cluster[0][0]
        else:
            return None
        return {
            "type": "basket_node", "scope": scope, "spread_pts": round(spread, 2),
            "threshold_pts": threshold, "compressed_currencies": [c.upper() for c in selected],
            "count": len(selected), "median_force": round(median(selected.values()), 1),
            "all_forces": {c.upper(): round(v, 1) for c, v in values.items()},
        }

    @staticmethod
    def _append_sample(history, hourly, slot, values, capacity):
        for c, value in values.items():
            history[c].append(value)
            if slot is not None and c in hourly:
                slots = hourly[c]
                if slot not in slots:
                    slots[slot] = deque(maxlen=capacity)
                slots[slot].append(value)

    def process_closed_bar(
        self, symbol: str, tf: str, bar_time: int, bar_close: float,
        forces: Dict[str, Any], tick_volume: int = 0, fatman_version: str = "",
        spread_points: Optional[float] = None,
    ) -> Optional[ObserverContext]:
        """Classify against prior closed bars, then add the current sample."""
        with self._lock:
            if self._stop_event.is_set():
                return None
            return self._process_closed_bar(
                symbol, tf, bar_time, bar_close, forces, tick_volume, fatman_version, spread_points,
            )

    def _process_closed_bar(self, symbol, tf, bar_time, bar_close, forces, tick_volume, fatman_version,
                            spread_points=None, *, bootstrap=False, update_tails=True):
        if not isinstance(symbol, str) or not isinstance(tf, str):
            if not bootstrap:
                self._count("closed_bars_received")
                self._count("errors")
            return None
        symbol, tf = symbol.upper(), tf.lower()
        key = (symbol, tf)
        if symbol not in self.symbols or tf not in self.timeframes:
            if not bootstrap:
                self._count("closed_bars_received")
                self._count("errors")
            return None
        if not bootstrap:
            self._count("closed_bars_received", key)
        if (not valid_bar_time(bar_time) or not finite_number(bar_close) or bar_close <= 0
                or not isinstance(tick_volume, Integral) or isinstance(tick_volume, bool) or tick_volume < 0
                or not isinstance(fatman_version, str)):
            if not bootstrap:
                self._count("errors", key)
            return None
        bar_time = int(bar_time)
        previous_time = self.last_bar_time.get(key, 0)
        if bar_time <= previous_time:
            return None
        values = forces if bootstrap else self._values(forces)
        if values is None:
            if not bootstrap:
                self._count("errors", key)
            return None

        self._ensure_history_structure(symbol, tf)
        history = self.force_history[symbol][tf]
        velocity = self.velocity_history[symbol][tf]
        hour_levels = self.hourly_buckets.get(symbol, {}).get(tf, {})
        hour_velocity = self.hourly_velocity.get(symbol, {}).get(tf, {})
        tails = self.tail_persistence[symbol][tf]
        utc = datetime.fromtimestamp(bar_time, tz=timezone.utc)
        slot = self._market_slot(utc, tf)
        tf_seconds = TF_SECONDS[tf]
        bucket_limit = 120 if tf == "m1" else 300
        bucket_capacity = min(self.config.hourly_bucket_days * max(1, 3600 // tf_seconds), bucket_limit)

        deltas = {}
        velocity_extreme = None
        if previous_time and 2 * (bar_time - previous_time) <= 3 * tf_seconds:
            last = self.last_forces[key]
            deltas = {c: values[c] - last[c] for c in LEVEL_CURRENCIES}
            deltas["gu"] = deltas["gbp"] - deltas["usd"]
            if not bootstrap:
                vel_bounds, _, _ = self._reference_bounds(velocity, hour_velocity, slot, tuple(deltas))
                if vel_bounds:
                    velocity_extreme = {f"delta_{c}": self._classify(value, vel_bounds.get(c))
                                        for c, value in deltas.items()}
        else:
            tails.update(dict.fromkeys(LEVEL_CURRENCIES, 0))
        dynamic = None
        if update_tails:
            bounds, mode, bars = self._reference_bounds(history, hour_levels, slot, LEVEL_CURRENCIES)
            dynamic = self._level_observation(values, bounds, mode, bars, tails)
        domino = self._detect_domino_oceanic(history, values) if not bootstrap and tf in self.domino_oceanic_tfs else None
        multi = not bootstrap and tf in self.multi_currency_tfs
        cluster = _non_usd_cluster(values, self.config.basket_node_threshold_pts) if multi else []
        basket = self._detect_basket_node(values, cluster) if multi else None

        self._append_sample(history, hour_levels, slot, {c: values[c] for c in history}, bucket_capacity)
        self._append_sample(velocity, hour_velocity, slot, deltas, bucket_capacity)
        self.last_forces[key] = {c: values[c] for c in LEVEL_CURRENCIES}
        self.last_bar_time[key] = bar_time
        if bootstrap:
            return None

        if spread_points is not None:
            if finite_number(spread_points) and spread_points >= 0:
                spread_points = round(float(spread_points), 2)
            else:
                spread_points = None
                now = time.monotonic()
                if now >= self._next_spread_warning:
                    logging.warning("Observer spread_points invalide (%s %s)", symbol, tf)
                    self._next_spread_warning = now + 60

        velocity_active = velocity_extreme and any(status in {"high", "low"} for status in velocity_extreme.values())
        if not (dynamic or domino or basket or velocity_active):
            return None

        macro_tag = self.macro_cache.get_macro_tag(bar_time)
        sum8 = math.fsum(values.values()) if multi else None
        ctx = ObserverContext(
            timestamp=datetime.now(timezone.utc).isoformat(),
            symbol=symbol, timeframe=tf, bar_time=bar_time, bar_close=float(bar_close),
            dynamic_extreme=dynamic, domino_oceanic=domino, basket_node=basket,
            macro_tag=macro_tag, g_u=round(values["gbp"] - values["usd"], 1),
            e_g=round(values["eur"] - values["gbp"], 1) if multi else None,
            sum8=sum8, sum8_out_of_range=sum8 is not None and not 350 <= sum8 <= 450,
            tick_volume=int(tick_volume), fatman_version=fatman_version, spread_points=spread_points,
            basket_dispersion_all=compute_basket_dispersion(values) if multi else None,
            basket_dispersion_ex_usd=compute_basket_dispersion(values, exclude_usd=True) if multi else None,
            basket_node_ex_usd=len(cluster) if multi else None,
            ilr_balances=compute_ilr_balances(values, self.config.ilr_eps) if multi else None,
            quantile_mode=mode, hour_utc=utc.hour, market_hour_slot=slot,
            velocity_extreme=velocity_extreme, level_tail_persistence={c: abs(n) for c, n in tails.items()},
            epps_filtered=tf in self.epps_filter_tfs,
        )
        try:
            self.writer.write(ctx.to_json())
        except (ValueError, TypeError, OSError):
            self._count("errors", key)
            logging.exception("Observer context write rejected")
            return None

        self._count("contexts_logged", key)
        for field, event in (("dynamic_extreme_count", dynamic), ("domino_oceanic_count", domino),
                             ("basket_node_count", basket), ("macro_tag_hits", macro_tag)):
            if event:
                self._count(field, key)
        return ctx

    def process_message(self, topic: str | bytes, data: Dict[str, Any]) -> Optional[ObserverContext]:
        """Route accepted bridge topics without sampling forming bars or ticks."""
        with self._lock:
            if self._stop_event.is_set():
                return None
            self._count("messages_received")
            try:
                if isinstance(topic, bytes):
                    topic = topic.decode("utf-8")
            except UnicodeError:
                self._count("errors")
                return None
            if not isinstance(topic, str):
                self._count("errors")
                return None
            if not topic.startswith("closed."):
                return None
            parts = topic.split(".")
            if len(parts) != 2 or not isinstance(data, dict):
                self._count("closed_bars_received")
                self._count("errors")
                return None
            return self._process_closed_bar(
                data.get("symbol"), parts[1], data.get("bar_time"), data.get("close"),
                data.get("forces"), data.get("tick_volume", 0), data.get("fatman_version", ""),
                data.get("spread_points"),
            )

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            uptime = time.monotonic() - self._started_at
            counts = {}
            for (symbol, tf), counters in self._pair_counts.items():
                counts.setdefault(symbol, {})[tf] = dict(counters)
            return {
                **self.stats, "uptime_sec": round(uptime, 1), "macro_reload_errors": self.macro_cache.reload_errors,
                "counts_by_symbol_tf": counts,
                "history_sizes": {
                    symbol: {tf: {c: len(samples) for c, samples in currencies.items()}
                             for tf, currencies in timeframes.items()}
                    for symbol, timeframes in self.force_history.items()
                },
            }

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            self.writer.close()


# ──────────────────────────────────────────────────────────────────────────────
# FACTORY (for CortexLive integration)
# ──────────────────────────────────────────────────────────────────────────────

def create_observer(config: Optional[ObserverConfig] = None) -> CortexObserver:
    """Factory to create CortexObserver with optional config."""
    if config is None:
        config = ObserverConfig()
    return CortexObserver(config)