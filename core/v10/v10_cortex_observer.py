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


def _utc_now():
    return time.time()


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
    g_u: Optional[float] = None              # GBP - USD force delta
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
    sum8_warn: bool = False
    sdi_quality: str = "ok"
    spread_points: Optional[float] = None
    bar_open: Optional[float] = None
    bar_high: Optional[float] = None
    bar_low: Optional[float] = None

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
        from core.v10.v10_db_lens import time_masks

        masks = time_masks(bar_time)
        for tag, key in (("WMR_FIX", "is_wmr_fix"), ("ROLLOVER", "is_rollover")):
            if _in_intervals(intervals[tag], bar_time):
                return tag
            if not _in_intervals(coverage[tag], day) and masks[key]:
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
        from core.v10.v10_db_lens import closed_predicate, epoch, normalize_stamp, sdi_quality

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
            for tf in ("w1", "d1", "h4", "h1", "m30", "m15", "m5", "m1"):
                if tf not in self.timeframes:
                    continue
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
                extra = ("created_at", "bar_time_utc", "fatman_version", "warmup_ok", "bar_close_time")
                selected.extend(f'"{c}"' if c in columns else "NULL" for c in extra)
                creation = "created_ts" if "created_ts" in columns else "created_at"
                selected.append(f'"{creation}"' if creation in columns else "NULL")
                # Production tables use a unique (symbol, bar_time) key WITHOUT ROWID.
                tie_column = "bar_time" if closed_tables[table] else "rowid"
                order = "bar_time DESC" if closed_tables[table] else "bar_time DESC, rowid DESC"
                projection = ", ".join(selected)
                closed_only = closed_predicate(columns)
                for symbol in sorted(self.symbols):
                    best = {}
                    cursor = conn.execute(
                        f'SELECT {tie_column}, {projection} FROM "{table}" WHERE symbol=? AND bar_time>=? AND bar_time<=? '
                        f'{closed_only} ORDER BY {order} LIMIT ?', (symbol, lower, now + 10800, limit))
                    for tie, raw_stamp, close, *samples, created_at, marker, version, warmup, raw_close, creation_time in cursor:
                        if self._stop_event.is_set():
                            return {}
                        if not valid_bar_time(raw_stamp) or not finite_number(close) or close <= 0:
                            continue
                        clock = normalize_stamp(raw_stamp, duration, marker, epoch(creation_time), version, raw_close)
                        if clock is None:
                            continue
                        stamp, is_legacy = clock
                        created = epoch(created_at) if created_at is not None else epoch(creation_time)
                        if stamp < lower or stamp + duration > now:
                            continue
                        values = self._values(dict(zip(CURRENCIES, samples)))
                        quality, _ = sdi_quality(tf, values or {}, warmup)
                        if values is None or quality not in {"ok", "sum8_warn"}:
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
        spread_points: Optional[float] = None, *, warmup_ok=None,
    ) -> Optional[ObserverContext]:
        """Classify against prior closed bars, then add the current sample."""
        with self._lock:
            if self._stop_event.is_set():
                return None
            return self._process_closed_bar(
                symbol, tf, bar_time, bar_close, forces, tick_volume, fatman_version, spread_points,
                warmup_ok=warmup_ok,
            )

    def _process_closed_bar(self, symbol, tf, bar_time, bar_close, forces, tick_volume, fatman_version,
                            spread_points=None, *, bootstrap=False, update_tails=True, warmup_ok=None, ohl=()):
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
        tf_seconds = TF_SECONDS[tf]

        # A future close must not advance last_bar_time or poison later valid bars.
        now_ts = int(_utc_now())
        max_allowed = now_ts + 120
        if bar_time + tf_seconds > max_allowed:
            logging.warning("CortexObserver: rejet clôture future %s %s %s (now=%s, max=%s)",
                            symbol, tf, bar_time + tf_seconds, now_ts, max_allowed)
            if not bootstrap:
                self._count("errors", key)
            return None

        previous_time = self.last_bar_time.get(key, 0)
        if bar_time <= previous_time:
            return None
        from core.v10.v10_db_lens import message_warmup, sdi_quality

        values = forces if bootstrap else self._values(forces)
        warm = message_warmup({"warmup_ok": warmup_ok, "forces": forces})
        quality, basket_sum = ("ok", None) if bootstrap else sdi_quality(tf, values or {}, warm)
        if spread_points is not None:
            if finite_number(spread_points) and spread_points >= 0:
                spread_points = round(float(spread_points), 2)
            else:
                spread_points = None
                now = time.monotonic()
                if now >= self._next_spread_warning:
                    logging.warning("Observer spread_points invalide (%s %s)", symbol, tf)
                    self._next_spread_warning = now + 60

        prices = {f"bar_{name}": float(value) for name, value in ohl
                  if finite_number(value) and value > 0}
        if quality not in {"ok", "sum8_warn"}:
            self.last_bar_time[key] = bar_time
            self.last_forces.pop(key, None)
            if tf in self.tail_persistence.get(symbol, {}):
                self.tail_persistence[symbol][tf].update(dict.fromkeys(LEVEL_CURRENCIES, 0))
            ctx = ObserverContext(
                timestamp=datetime.now(timezone.utc).isoformat(), symbol=symbol, timeframe=tf,
                bar_time=bar_time, bar_close=float(bar_close), tick_volume=int(tick_volume),
                fatman_version=fatman_version, sdi_quality=quality, spread_points=spread_points,
                macro_tag=self.macro_cache.get_macro_tag(bar_time), **prices,
            )
            return self._write_context(ctx, key)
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
        bucket_limit = 120 if tf == "m1" else 300
        bucket_capacity = min(self.config.hourly_bucket_days * max(1, 3600 // tf_seconds), bucket_limit)

        deltas = {}
        velocity_extreme = None
        if key in self.last_forces and 2 * (bar_time - previous_time) <= 3 * tf_seconds:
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

        velocity_active = velocity_extreme and any(status in {"high", "low"} for status in velocity_extreme.values())
        if not (dynamic or domino or basket or velocity_active or quality == "sum8_warn"):
            return None

        macro_tag = self.macro_cache.get_macro_tag(bar_time)
        sum8 = basket_sum
        ctx = ObserverContext(
            timestamp=datetime.now(timezone.utc).isoformat(),
            symbol=symbol, timeframe=tf, bar_time=bar_time, bar_close=float(bar_close),
            dynamic_extreme=dynamic, domino_oceanic=domino, basket_node=basket,
            macro_tag=macro_tag, g_u=round(values["gbp"] - values["usd"], 1),
            e_g=round(values["eur"] - values["gbp"], 1) if multi else None,
            sum8=sum8, sum8_out_of_range=quality == "sum8_warn",
            sum8_warn=quality == "sum8_warn", sdi_quality=quality,
            tick_volume=int(tick_volume), fatman_version=fatman_version, spread_points=spread_points,
            basket_dispersion_all=compute_basket_dispersion(values) if multi else None,
            basket_dispersion_ex_usd=compute_basket_dispersion(values, exclude_usd=True) if multi else None,
            basket_node_ex_usd=len(cluster) if multi else None,
            ilr_balances=compute_ilr_balances(values, self.config.ilr_eps) if multi else None,
            quantile_mode=mode, hour_utc=utc.hour, market_hour_slot=slot,
            velocity_extreme=velocity_extreme, level_tail_persistence={c: abs(n) for c, n in tails.items()},
            epps_filtered=tf in self.epps_filter_tfs, **prices,
        )
        return self._write_context(ctx, key)

    def _write_context(self, ctx, key):
        try:
            self.writer.write(ctx.to_json())
        except (ValueError, TypeError, OSError):
            self._count("errors", key)
            logging.exception("Observer context write rejected")
            return None

        self._count("contexts_logged", key)
        for field, event in (("dynamic_extreme_count", ctx.dynamic_extreme),
                             ("domino_oceanic_count", ctx.domino_oceanic),
                             ("basket_node_count", ctx.basket_node), ("macro_tag_hits", ctx.macro_tag)):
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
            if isinstance(data, dict):
                from core.v10.v10_db_lens import is_forming

                if is_forming(data.get("is_forming")):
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
                data.get("spread_points"), warmup_ok=data.get("warmup_ok"),
                ohl=((name, data.get(name)) for name in ("open", "high", "low")),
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

# GBPUSD closed-bar observations shared by Cortex Live and the DB lens.
EYE_SIGNATURES = {
    "h4": "S1_H4_CADRE_INERTIE",
    "h1": "S2_H1_NOEUD_CENTRAL",
    "m30": "S3_M30_DOUBLE_EXTREME_BLOCS",
    "m15": "S4_M15_EXCES_CHUTE_DIFF",
    "m5": "S5_M5_CHASSE_VOL_MUR",
    "m1": "S6_M1_RESSORT_PARALLELE",
}
S7 = "S7_M15_M5_REPULSION_DUAL_FORCE"
S8 = "S8_H1_M5_PRECURSEUR_ASCENSION_PARALLELE"
S9 = "S9_M30_M15_DOMINO_EURGBP_FILTER"
EURGBP_VETO = "VETO_CONTRADICTION_EURGBP"
ARCHIVE_TFS = {
    S7: frozenset({"m15", "m5"}),
    S8: frozenset({"h1", "m15", "m5"}),
    S9: frozenset({"m30", "h1", "m15"}),
    EURGBP_VETO: frozenset({"m15"}),
}
EYE_GUIDE = {
    "S1": ("Le duel conserve son signe pendant un repli vers un mur.",
           "Une cassure du socle ou du mur invalide la lecture du repli."),
    "S2": ("Le panier se resserre après une phase de dispersion.",
           "Un nœud ne donne pas la direction de sortie. Le veto décrit le duel seul."),
    "S3": ("Deux pivots du SDI divergent du prix pendant une bascule du panier.",
           "Une divergence peut persister tant que le prix prolonge sa jambe."),
    "S4": ("Le prix rejette un mur et l'écart GBP–USD peut s'écarter malgré deux courbes parallèles.",
           "Un écart qui se resserre ou une contradiction EUR–GBP affaiblit la lecture."),
    "S5": ("Un retournement rapide, un réveil du volume ou un écart croissant attire l'œil.",
           "Un mur à moins de 10 pips bloque la remontée de cette piste."),
    "S6": ("Une longue évolution parallèle dans un micro-range précède une rupture du duel.",
           "Le Fix WMR peut déformer la rupture. La veille se réarme à 16h05 UTC."),
    "S7": ("Le duel se repousse sans croisement tenu ou les deux forces divergent du prix.",
           "Sans proximité d'un mur, une divergence de prix manque de contexte."),
    "S8": ("Un pic CHF ou un relais AUD–GBP précède une rotation. En M5, le prix et USD avancent ensemble.",
           "Une rotation peut avorter. Le resserrement M5 est une empreinte locale."),
    "S9": ("Un croisement océanien peut précéder un changement du duel. Le filtre EUR–GBP en révèle les contradictions.",
           "Le précurseur peut durer. Le veto décrit une contradiction entre courbes."),
}
EYE_PERCENTILES = (10, 15, 50, 75, 90)


def simplex_geometry(forces):
    """Eight- and seven-currency dispersion, strict nodes and named ILR balances."""
    balances = compute_ilr_balances(forces)
    result = {
        "ilr_usd_vs_g7": balances["usd_vs_g7"],
        "ilr_risk_on_vs_safe": balances["carry_vs_funding"],
        "ilr_gbp_vs_eur": balances["gbp_vs_eur"],
    }
    for exclude, suffix in ((False, ""), (True, "_ex_usd")):
        values = sorted(value for c, value in forces.items() if not exclude or c != "usd")
        result["span8" + suffix] = values[-1] - values[0]
        result["std8" + suffix] = compute_basket_dispersion(forces, exclude)
        result["node_count" + suffix] = max(
            sum(upper - lower < 4 for upper in values[index:]) for index, lower in enumerate(values)
        )
    return result


class ClosedBarQuantiles:
    """Past-only, UTC-hour EWMA references for one timeframe."""
    def __init__(self):
        self.global_samples = defaultdict(lambda: deque(maxlen=96))
        self.hours = defaultdict(lambda: deque(maxlen=96))

    def append(self, hour, samples):
        for name, value in samples.items():
            self.global_samples[name].append(value)
            self.hours[hour, name].append(value)

    def bounds(self, hour, name):
        local = self.hours[hour, name]
        mode = "hourly_utc" if len(local) >= 15 else "global_fallback"
        samples = local if mode == "hourly_utc" else self.global_samples[name]
        result = _ewma_quantiles(samples, (0.10, 0.15, 0.50, 0.75, 0.90), 0.94, 10.0)
        if result is None:
            return dict(mode="insufficient", n_bloc=len(local))
        return dict(zip((f"p{p}" for p in EYE_PERCENTILES), result), mode=mode, n_bloc=len(local))


def _sign(value):
    return (value > 0) - (value < 0)


def _extreme(value, bounds):
    if bounds and "p10" in bounds and bounds["p10"] < bounds["p90"]:
        if value <= bounds["p10"]:
            return "low"
        if value >= bounds["p90"]:
            return "high"
    return None


class EyeObserver:
    """Independent, bounded closed-bar state for each GBPUSD timeframe."""
    observe_only = True

    # Veto TTL in seconds (5 bars max for H1/M15)
    VETO_TTL_SECONDS = {"h1": 5 * 3600, "m15": 5 * 900}

    def __init__(self, walls=None):
        from core.v10.v10_htf_walls import HTFWalls

        self.walls = HTFWalls(bounded=True) if walls is None else walls
        self.series = {tf: deque(maxlen=20) for tf in EYE_SIGNATURES}
        self.quantiles = {tf: ClosedBarQuantiles() for tf in EYE_SIGNATURES}
        self.reference_blocks = {}
        self.last_close = {}
        self.h1_veto = None
        self.eurgbp_veto = None
        self.h1_veto_ts = None      # timestamp when veto was set
        self.eurgbp_veto_ts = None  # timestamp when veto was set
        self.last_patterns = {}
        self.tail_runs = defaultdict(dict)
        self.last_spring = None
        self.last_m30_pivots = {}

    def _block_bounds(self, tf, open_stamp, names):
        # Freeze the reference at the first bar of each UTC hour. Bars in
        # that hour are added to the historical bucket for later sessions.
        block = open_stamp // 3600
        saved_block, cached = self.reference_blocks.get(tf, (None, {}))
        if block != saved_block:
            cached = {}
            self.reference_blocks[tf] = block, cached
        for name in names:
            if name not in cached:
                cached[name] = self.quantiles[tf].bounds(block % 24, name)
        return {name: cached[name] for name in names}

    def feed(self, tf, bar, *, evaluate=True, record_wall=True):
        from core.v10.v10_db_lens import COALITION_TFS, time_masks

        stamp = bar["bar_end_ts"]

        if stamp <= self.last_close.get(tf, 0):
            return {}, []
        self.last_close[tf] = stamp

        # Expire vetos based on TTL
        if self.h1_veto and self.h1_veto_ts is not None and stamp - self.h1_veto_ts >= self.VETO_TTL_SECONDS["h1"]:
            self.h1_veto = None
            self.h1_veto_ts = None
        if self.eurgbp_veto and self.eurgbp_veto_ts is not None and stamp - self.eurgbp_veto_ts >= self.VETO_TTL_SECONDS["m15"]:
            self.eurgbp_veto = None
            self.eurgbp_veto_ts = None

        if record_wall:
            self.walls.append(tf, bar)
        if tf not in self.series:
            return {}, []
        history = self.series[tf]
        quantiles = self.quantiles[tf]
        hour = datetime.fromtimestamp(bar["ts_utc"], timezone.utc).hour
        metrics = {}
        forces = bar["forces"]
        if "gbp" not in forces or "usd" not in forces:
            history.clear()
            self.tail_runs[tf].clear()
            if tf == "h1":
                self.h1_veto = None
                self.h1_veto_ts = None
            if tf == "m15":
                self.eurgbp_veto = None
                self.eurgbp_veto_ts = None
            if tf in {"m5", "m15"} and bar["tick_volume"] is not None:
                volume = bar["tick_volume"]
                if evaluate:
                    metrics["quantiles"] = self._block_bounds(tf, bar["ts_utc"], ("tick_volume",))
                quantiles.append(hour, {"tick_volume": volume})
            return metrics, []
        interval = TF_SECONDS[tf]
        gap = stamp - history[-1]["bar_end_ts"] if history else 0
        if gap > interval:
            self.tail_runs[tf].clear()
            if tf in {"m1", "m5", "m15", "m30"} and gap > 6 * interval:
                history.clear()
        previous = history[-1] if history and gap <= interval else None
        gu = forces["gbp"] - forces["usd"]
        sample = dict(forces, gu=gu)
        if tf in COALITION_TFS:
            if len(forces) != len(CURRENCIES):
                history.clear()
                return {}, []
            if evaluate:
                metrics.update(simplex_geometry(forces))
            span = max(forces.values()) - min(forces.values())
            without_usd = [value for c, value in forces.items() if c != "usd"]
            sample.update(span8=span, span8_ex_usd=max(without_usd) - min(without_usd))
        if tf in {"m5", "m15"} and bar["tick_volume"] is not None:
            sample["tick_volume"] = bar["tick_volume"]
        delta = {c: forces[c] - previous["forces"][c] for c in forces} if previous else {}
        if previous:
            delta["gu"] = gu - previous["g_u"]
            sample.update({f"d_{key}": value for key, value in delta.items()})
            if tf in {"h1", "m30"}:
                for currency in ("aud", "nzd"):
                    sample[f"d_{currency}_usd"] = delta[currency] - delta["usd"]
        point = dict(bar, g_u=gu, d_force=delta, span8=sample.get("span8"),
                     span8_ex_usd=sample.get("span8_ex_usd"))
        if tf == "h1":
            new_veto = abs(gu) <= 5.0
            self.h1_veto_ts = stamp if new_veto else None
            self.h1_veto = new_veto
        contradiction = None
        if tf == "m15":
            contradiction = self._eurgbp_contradiction(point, previous)
            new_veto = contradiction is not None
            self.eurgbp_veto_ts = stamp if new_veto else None
            self.eurgbp_veto = new_veto
        bounds = {}
        keys = ["gbp", "usd", "d_gbp", "d_usd", "d_gu"]
        if tf == "h1":
            keys.extend(("span8", "span8_ex_usd"))
        if tf in {"m5", "m15"}:
            keys.append("tick_volume")
        if tf in COALITION_TFS:
            keys.extend(c for c in CURRENCIES if c not in LEVEL_CURRENCIES)
        if tf in {"h1", "m30"}:
            keys.extend(("d_aud_usd", "d_nzd_usd"))
        if evaluate:
            bounds = self._block_bounds(tf, bar["ts_utc"], keys)
            metrics["quantile_mode"] = bounds.get("gbp", {}).get("mode", "insufficient")
        else:
            bounds = self._block_bounds(tf, bar["ts_utc"], LEVEL_CURRENCIES)
        levels = {}
        bends, persistence = {}, {}
        point.update(quantiles=bounds)
        for c in LEVEL_CURRENCIES:
            tail = _extreme(forces[c], bounds.get(c))
            old_tail, count = self.tail_runs[tf].get(c, (None, 0))
            count = (count + 1 if tail == old_tail else 1) if tail else 0
            self.tail_runs[tf][c] = tail, count
            velocity_tail = _extreme(delta.get(c, 0), bounds.get(f"d_{c}")) if delta else None
            if old_tail and ((old_tail, velocity_tail) in {("high", "low"), ("low", "high")}):
                bends[c] = dict(level=old_tail, velocity=velocity_tail)
            elif count >= 2:
                persistence[c] = dict(level=tail, bars=count)
            if tail:
                levels[c] = tail
        detected = []
        if evaluate:
            metrics.update(g_u=gu, d_force=delta, quantiles=bounds, dynamic_extreme=levels,
                           extreme_bend=bends, extreme_persistence=persistence)
            wall = self.walls.at(stamp, bar["close"], _sign(gu))
            metrics.update(wall)
            prior = list(history)
            event_context = self._pattern(tf, point, prior, wall, levels)
            if event_context is not None:
                self.last_patterns[tf] = stamp
                if tf in {"m15", "m30", "h1"}:
                    event_context["cascade"] = self._cascade(tf, stamp)
                detected.append((EYE_SIGNATURES[tf], event_context))
            detected.extend(self._archive_patterns(tf, point, prior, wall, contradiction))
        history.append(point)
        quantiles.append(hour, sample)
        if not evaluate:
            return {}, []
        masks = time_masks(stamp)
        common = dict(status="OBSERVATION_ONLY", observe_only=True, timeframe=tf.upper(),
                      tf_chart=tf.upper(), tf_fatman=tf.upper(), symbol="GBPUSD", ts_utc=stamp,
                      bar_open_ts=bar["ts_utc"], close=bar["close"], g_u=gu,
                      veto_cong_h1=self.h1_veto if self.last_close.get("h1", 0) <= stamp else None,
                      veto_contradiction_eurgbp=(
                          self.eurgbp_veto if self.last_close.get("m15", 0) <= stamp else None),
                      **masks, **wall)
        events = []
        if tf == "h1" and self.h1_veto:
            events.append(dict(common, signature="VETO_CONG_H1", details={"threshold": 5.0}))
        for signature, event_context in detected:
            details = dict(event_context, d_force=delta, sdi_quality=bar["sdi_quality"],
                           extreme_persistence=persistence, extreme_bend=bends)
            events.append(dict(common, signature=signature, details=details))
        return metrics, events

    def _pattern(self, tf, point, history, wall, levels):
        from core.v10.v10_htf_walls import PIP, near_price_levels
        bounds = point["quantiles"]
        forces = point["forces"]
        gu = point["g_u"]
        d = point["d_force"]
        if not history or not d and tf != "h1":
            return None
        prev = history[-1]
        old = prev["d_force"]
        if tf == "h4":
            return self._h4(point, history, wall)
        if tf == "h1":
            span_keys = ("span8", "span8_ex_usd")
            recent = [bar for bar in history if point["bar_end_ts"] - bar["bar_end_ts"] <= 12 * 3600]
            if not recent:
                return None
            preceding = {key: max(bar[key] for bar in recent) for key in span_keys}
            for key in span_keys:
                reference = bounds[key]
                if ("p15" not in reference or not point[key] <= reference["p15"] < reference["p75"]
                        or preceding[key] < reference["p75"]):
                    return None
            usd = [bar["forces"]["usd"] for bar in history[-11:]] + [forces["usd"]]
            jpy = [bar["forces"]["jpy"] for bar in history[-11:]] + [forces["jpy"]]
            from statistics import StatisticsError, correlation

            try:
                corr = correlation(usd, jpy)
            except StatisticsError:
                corr = None
            return dict(span8=point["span8"], span8_ex_usd=point["span8_ex_usd"],
                        max_prev_12h=preceding, span_quantiles={key: bounds[key] for key in span_keys},
                        usd_jpy_correlation=corr, usd_jpy_gap=forces["usd"] - forces["jpy"])
        if tf == "m30":
            return self._m30(point, history)
        if tf == "m15":
            velocity = bounds["d_gu"]
            threshold = max(2.0, 0.5 * max(abs(velocity.get("p10", 0)), abs(velocity.get("p90", 0))))
            differential = (d["gbp"] * d["usd"] > 0 and abs(gu) > abs(prev["g_u"]) and
                            abs(d["gu"]) > abs(old.get("gu", 0)) and abs(d["gu"]) >= threshold)
            opening, close, high, low = (point[k] for k in ("open", "close", "high", "low"))
            rejected = None
            if levels and None not in (opening, high, low) and high > low:
                bend = any(old.get(c, 0) * d[c] < 0 and abs(old[c] - d[c]) >= 2 for c in ("gbp", "usd"))
                for side, wick in ((1, min(close, opening) - low), (-1, high - max(close, opening))):
                    if side * (close - opening) < 0 or wick < PIP:
                        continue
                    near = near_price_levels(wall, point, 12, side)
                    rejected = next((name for _, name, level in near if side * (close - level) > 0
                                     and (bend or wick > abs(close - opening))
                                     and (low <= level <= high or wick >= 2 * PIP)), None)
                    if rejected:
                        break
            if rejected or differential:
                return dict(extremes=levels, chute_differentielle=differential, delta_gu_seuil=threshold,
                            pic_extreme_mur=rejected is not None, rejet_mur=rejected,
                            eur_gbp=forces["eur"] - forces["gbp"], contradiction_eur_gbp=self.eurgbp_veto)
            return None
        if tf == "m5":
            sign = _sign(gu)
            recent = [_sign(bar["g_u"]) for bar in history[-5:] if bar["g_u"]]
            recross = bool(sign and recent and recent[-1] != sign and sign in recent[:-1])
            vol = point["tick_volume"]
            previous_vol = prev["tick_volume"]
            vol_bounds = bounds["tick_volume"]
            prev_bounds = prev.get("quantiles", {}).get("tick_volume", vol_bounds)
            release = (vol is not None and previous_vol is not None and
                       _extreme(previous_vol, prev_bounds) == "low" and
                       _extreme(vol, vol_bounds) == "high")
            if recross or release:
                distance = wall["dist_mur_in_dir_pips"]
                return dict(recross=recross, volume_release=release,
                            blocked_by_wall=distance is not None and distance < 10)
            return None
        if tf == "m1":
            return self._m1(point, history)
        return None

    def _cascade(self, tf, stamp):
        """Link timestamps of observed stages. Forces stay in their own timeframe."""
        order = ("m5", "m15", "m30", "h1")
        chain = [(tf.upper(), stamp)]
        latest = stamp
        for slot in reversed(order[:order.index(tf)]):
            observed = self.last_patterns.get(slot)
            if observed is None or not stamp - 3600 <= observed <= latest:
                break
            chain.append((slot.upper(), observed))
            latest = observed
        return dict(reversed(chain))

    @staticmethod
    def _h4(point, history, wall):
        from core.v10.v10_htf_walls import near_price_levels

        prev = history[-1]
        sign = _sign(point["g_u"])
        if not sign or sign != _sign(prev["g_u"]):
            return None
        d, old = point["d_force"], prev["d_force"]
        if not old or old["gbp"] * d["gbp"] >= 0 or old["usd"] * d["usd"] <= 0:
            return None
        near = near_price_levels(wall, point, 10, sign)
        if not near or point["open"] is None or sign * (point["close"] - point["open"]) <= 0:
            return None
        rejected = next((name for _, name, level in near if sign * (point["close"] - level) > 0), None)
        if rejected is None:
            return None
        leg = [bar["close"] for bar in history[-4:]] + [point["close"]]
        high, low = max(leg), min(leg)
        base = low + (0.33 if sign > 0 else 0.67) * (high - low)
        return dict(gbp_bend_before_usd=True, rejected_level=rejected, direction=sign,
                    staircase_closes=leg, base_67=base, base_67_held=sign * (point["close"] - base) >= 0)

    def _m30(self, point, history):
        bars = history[-19:] + [point]
        for currency in ("usd", "gbp"):
            for side in (-1, 1):
                values = [side * b["forces"][currency] for b in bars]
                pivots = [i for i in range(1, len(bars) - 1)
                          if values[i] < values[i - 1] and values[i] < values[i + 1]]
                if len(pivots) < 2:
                    continue
                a, b = pivots[-2:]
                age = len(bars) - 1 - b
                if not 1 <= age <= 3 or values[b] <= values[a]:
                    continue
                price_side = side if currency == "gbp" else -side
                price_key = "low" if price_side > 0 else "high"
                left_price, right_price = [bars[i][price_key] if bars[i][price_key] is not None
                                           else bars[i]["close"] for i in (a, b)]
                if price_side * (right_price - left_price) >= 0:
                    continue
                expected = price_side
                coordinated = set()
                for before, after in zip(bars[max(0, b - 1):-1], bars[max(0, b - 1) + 1:]):
                    for c in CURRENCIES:
                        direction = expected * (-1 if c in {"usd", "jpy", "chf"} else 1)
                        if direction * before["d_force"].get(c, 0) < 0 < direction * after["d_force"].get(c, 0):
                            coordinated.add(c)
                pivot_key = (currency, side)
                pivot_time = bars[b]["bar_end_ts"]
                if len(coordinated) >= 3 and self.last_m30_pivots.get(pivot_key) != pivot_time:
                    self.last_m30_pivots[pivot_key] = pivot_time
                    return dict(currency=currency, direction=expected,
                                pivots_utc=[bars[i]["bar_end_ts"] for i in (a, b)],
                                pivot_forces=[bars[i]["forces"][currency] for i in (a, b)],
                                pivot_prices=[left_price, right_price], coordinated=sorted(coordinated),
                                confirmation_bars=age)
        return None

    def _m1(self, point, history):
        from core.v10.v10_db_lens import time_masks

        stamp = point["bar_end_ts"]
        if not (420 <= stamp % 86400 // 60 < 1020) or len(history) < 8:
            return None
        for transition in range(3):
            run_end = len(history) - transition
            run = history[max(0, run_end - 8):run_end]
            if len(run) < 8 or stamp - run[-1]["bar_end_ts"] != (transition + 1) * 60:
                continue
            if not any(all(direction * b["d_force"].get("gbp", 0) > 0 and
                           direction * b["d_force"].get("usd", 0) > 0 for b in run[1:])
                       for direction in (-1, 1)):
                continue
            if any(b["high"] is None or b["low"] is None for b in run):
                continue
            high, low = max(b["high"] for b in run), min(b["low"] for b in run)
            width = round((high - low) * 10000, 8)
            if width > 5.5 or (self.last_spring is not None and run[0]["bar_end_ts"] <= self.last_spring):
                continue
            d = point["d_force"]
            gu, last_gu = point["g_u"], history[-1]["g_u"]
            crossed = gu * last_gu < 0
            price_break = point["close"] < low or point["close"] > high
            acceleration = abs(d["gu"]) >= max(4.0, 2 * max(abs(b["d_force"]["gu"]) for b in run[1:]))
            split = d["gbp"] * d["usd"] <= 0 and (price_break or abs(gu - run[-1]["g_u"]) >= 3)
            if crossed or split or acceleration:
                if point["is_wmr_fix"] and not crossed and not time_masks(stamp + 60)["is_wmr_fix"]:
                    return None
                self.last_spring = stamp
                return dict(parallel_bars=7, transition_bars=transition, range_pips=width,
                            prior_gu_range=[min(b["g_u"] for b in run), max(b["g_u"] for b in run)],
                            direction=_sign(d["gu"]), veto_wmr_fix=point["is_wmr_fix"],
                            post_fix_armed=point["post_fix_armed"])
        return None


    def _archive_patterns(self, tf, point, history, wall, contradiction):
        from core.v10.v10_htf_walls import near_price_levels

        if not history or not point["d_force"]:
            return []
        distance = wall["dist_mur_pips"]
        near = distance is not None and distance <= 10
        events = []
        if tf in ARCHIVE_TFS[S7]:
            details = self._repulsion(tf, point, history, near)
            if details:
                events.append((S7, details))
        if tf in ARCHIVE_TFS[S8]:
            zone = near or bool(near_price_levels(wall, point, 10))
            details = (self._parallel_ascent(point, history, zone) if tf == "m5" else
                       self._rotation(point, history, zone, tf))
            if details:
                events.append((S8, details))
        if tf in {"m30", "h1"}:
            details = self._oceanic_precursor(point, history[-1], near)
            if details:
                events.append((S9, details))
        if contradiction:
            events.extend(((S9, contradiction), (EURGBP_VETO, contradiction)))
        return events

    def _repulsion(self, tf, point, history, near):
        details = {}
        prev = history[-1]
        sign = _sign(point["g_u"])
        if len(history) >= 2 and sign and sign == _sign(history[-2]["g_u"]):
            before = history[-2]
            axis = all(abs(prev["forces"][c] - 50) <= 4 for c in LEVEL_CURRENCIES)
            previous_wall = self.walls.at(prev["bar_end_ts"], prev["close"])["dist_mur_pips"]
            entry = abs(before["g_u"]) - abs(prev["g_u"])
            exit_gap = abs(point["g_u"]) - abs(prev["g_u"])
            if ((axis or near or (previous_wall is not None and previous_wall <= 10)) and
                    0 <= sign * prev["g_u"] <= 4 and entry >= 5 and exit_gap >= 5):
                details["repulsion"] = dict(axis_50=axis, gaps=[b["g_u"] for b in (before, prev, point)])
        if near and len(history) >= 3:
            for price_key, direction in (("low", 1), ("high", -1)):
                prior = [b for b in history[-6:] if b.get(price_key) is not None]
                if not prior or point.get(price_key) is None:
                    continue
                pivot = min(prior, key=lambda b: direction * b[price_key])
                if point["bar_end_ts"] - pivot["bar_end_ts"] < 3 * TF_SECONDS[tf]:
                    continue
                gbp = point["forces"]["gbp"] - pivot["forces"]["gbp"]
                usd = point["forces"]["usd"] - pivot["forces"]["usd"]
                if (direction * point[price_key] < direction * pivot[price_key] and
                        direction * gbp >= 5 and direction * usd <= -5):
                    details["dual_force"] = dict(extreme=price_key, prior_pivot_utc=pivot["bar_end_ts"],
                                                 delta_gbp=gbp, delta_usd=usd)
                    break
        return details

    @staticmethod
    def _cross_direction(point, prev):
        side = _sign(point["g_u"])
        return side if side and side * prev["g_u"] <= 0 else 0

    @classmethod
    def _parallel_ascent(cls, point, history, near):
        if not near or len(history) < 6:
            return None
        side = cls._cross_direction(point, history[-1])
        if not side:
            return None
        tight = []
        for bar in (history[-1], point):
            eur = bar.get("eur_local")
            if eur is not None:
                values = [bar["forces"]["gbp"], bar["forces"]["usd"], eur]
                tight.append(max(values) - min(values))
        if not tight or min(tight) > 3:
            return None
        candidates = history[:-5]
        start = min(candidates, key=lambda bar: -side * bar["forces"]["usd"])
        leg = history[history.index(start):] + [point]
        usd_delta = point["forces"]["usd"] - start["forces"]["usd"]
        price_delta = point["close"] - start["close"]
        if -side * usd_delta < 20 or -side * price_delta <= 0:
            return None
        progressing = sum(-side * (b["close"] - a["close"]) > 0 for a, b in zip(leg, leg[1:]))
        if progressing < (.55 * (len(leg) - 1)):
            return None
        return dict(ascension_parallele=True, usd_delta=usd_delta, price_delta_pips=round(price_delta * 10000, 2),
                    bars=len(leg), gap_gbp_eur_usd=min(tight), direction=side,
                    cross="baissier" if side < 0 else "haussier")

    @staticmethod
    def _rotation(point, history, near, tf):
        prev = history[-1]
        level = point["quantiles"]["chf"]
        recent_peak = next((b for b in reversed(history[-3:]) if
                            _extreme(b["forces"]["chf"], b.get("quantiles", {}).get("chf", level)) == "high"), None)
        bend = prev["d_force"].get("gbp", 0) * point["d_force"]["gbp"] < 0
        if recent_peak is not None and bend and abs(point["d_force"]["gbp"]) >= 2 and (near or tf == "h1"):
            return dict(rotation="pic_chf_puis_pliure_gbp", chf_peak=recent_peak["forces"]["chf"],
                        chf_peak_utc=recent_peak["bar_end_ts"])
        if (near and max(prev["forces"], key=prev["forces"].get) == "aud" and
                max(point["forces"], key=point["forces"].get) == "gbp"):
            return dict(rotation="aud_vers_gbp", aud=point["forces"]["aud"], gbp=point["forces"]["gbp"])
        return None

    @staticmethod
    def _oceanic_precursor(point, prev, near):
        if not near:
            return None
        current = point["forces"]
        gbp_tail = _extreme(current["gbp"], point["quantiles"]["gbp"])
        for c in ("aud", "nzd"):
            prior_gap = prev["forces"][c] - prev["forces"]["usd"]
            gap = current[c] - current["usd"]
            direction = _sign(gap)
            spread_velocity = gap - prior_gap
            velocity = _extreme(spread_velocity, point["quantiles"][f"d_{c}_usd"])
            if (direction and direction * prior_gap <= 0 and
                    (velocity, gbp_tail) == (("high", "low") if direction > 0 else ("low", "high"))):
                return dict(domino_precurseur=True, currency=c, before=prior_gap, after=gap,
                            velocity=spread_velocity, gbp_extreme=gbp_tail)
        return None

    @classmethod
    def _eurgbp_contradiction(cls, point, prev):
        if prev is None:
            return None
        side = cls._cross_direction(point, prev)
        eg = point["forces"]["eur"] - point["forces"]["gbp"]
        if side and side * eg >= 20:
            return dict(veto_contradiction_eurgbp=True, e_g=eg, previous_g_u=prev["g_u"],
                        threshold=20.0)
        return None
