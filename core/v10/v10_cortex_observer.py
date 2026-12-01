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
import threading
import time
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from numbers import Real
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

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
    return finite_number(value) and 0 < value < 100_000_000_000 and value == int(value)


def validate_json_numbers(value):
    if isinstance(value, dict):
        for item in value.values():
            validate_json_numbers(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            validate_json_numbers(item)
    elif isinstance(value, Real) and not isinstance(value, bool) and not math.isfinite(value):
        raise ValueError("Non-finite context number")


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

    # Context detection thresholds
    dynamic_extreme_min_bars: int = 15  # need >=15 bars for P10/P90
    basket_node_threshold_pts: float = 4.0  # compression threshold in points
    domino_oceanic_tfs: List[str] = field(default_factory=lambda: ["m15", "m30", "h1", "h4"])

    # Macro tag join
    news_ledger_path: str = field(default_factory=observer_ledger_path)
    macro_tag_window_min: int = 15  # ±15 min for Tier-1

    # JSONL output with rotation
    output_dir: str = field(default_factory=observer_output_dir)
    jsonl_max_size_mb: int = 10
    jsonl_daily_rotation: bool = True

    # Logging
    log_level: str = "INFO"

    # Observe only flag
    observe_only: bool = True


# ──────────────────────────────────────────────────────────────────────────────
# DATA STRUCTURES
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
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
    e_g: float = 0.0              # EUR - GBP force delta
    sum8: float = 0.0             # sum of 8 currency forces
    tick_volume: int = 0

    # Metadata
    fatman_version: str = ""
    observer_version: str = "v1.0.0"

    sum8_out_of_range: bool = False

    def to_json(self) -> str:
        for value in (self.bar_close, self.g_u, self.e_g, self.sum8, self.tick_volume):
            if not finite_number(value):
                raise ValueError("Invalid context metric")
        if not valid_bar_time(self.bar_time):
            raise ValueError("Invalid bar_time")
        payload = asdict(self)
        validate_json_numbers(payload)
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


# ──────────────────────────────────────────────────────────────────────────────
# MACRO TAG CACHE (mtime-based reload)
# ──────────────────────────────────────────────────────────────────────────────

class MacroTagCache:
    """Loads news ledger with mtime-based hot reload, tolerant to missing/corrupt files."""

    def __init__(self, ledger_path: str, window_min: int = 15):
        self.ledger_path = Path(ledger_path)
        self.window_sec = window_min * 60
        self._cache: List[Dict[str, Any]] = []
        self._signature = None
        self._lock = threading.RLock()

    @staticmethod
    def _parse_utc(value):
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)

    def _reload_if_needed(self) -> None:
        # Publish only a complete valid snapshot; failures retain the last good one.
        with self._lock:
            try:
                stat = self.ledger_path.stat()
                signature = (stat.st_mtime_ns, stat.st_size)
                if signature == self._signature:
                    return
                data = json.loads(self.ledger_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data = data.get("events")
                if not isinstance(data, list) or not all(isinstance(e, dict) for e in data):
                    return
                self._cache = data
                self._signature = signature
            except (ValueError, UnicodeError, OSError):
                return

    def get_macro_tag(self, bar_time: int) -> Optional[str]:
        if not valid_bar_time(bar_time):
            return None
        self._reload_if_needed()
        bar_dt = datetime.fromtimestamp(bar_time, tz=timezone.utc)
        tags = set()
        fixed_coverage = set()
        with self._lock:
            events = list(self._cache)
        for event in events:
            try:
                ev_time = self._parse_utc(event.get("event_utc", ""))
                title = str(event.get("title", "")).upper()
                if event.get("source") == "fixed_window":
                    tag = "WMR_FIX" if "WMR" in title else "ROLLOVER" if "ROLLOVER" in title else None
                    if not tag:
                        continue
                    try:
                        end = self._parse_utc(event.get("window_end_utc", ""))
                        if end < ev_time:
                            raise ValueError("Reversed window")
                    except (ValueError, TypeError, AttributeError):
                        end = None
                    if end is not None:
                        if ev_time.date() <= bar_dt.date() <= end.date():
                            fixed_coverage.add(tag)
                        matches = ev_time <= bar_dt <= end
                    else:
                        matches = abs((bar_dt - ev_time).total_seconds()) <= self.window_sec
                        if ev_time.date() == bar_dt.date():
                            fixed_coverage.add(tag)
                    if matches:
                        tags.add(tag)
                elif str(event.get("impact", "")).lower() == "high":
                    if abs((bar_dt - ev_time).total_seconds()) <= self.window_sec:
                        tags.add("TIER1")
            except (ValueError, TypeError, AttributeError, OverflowError):
                continue
        # Fallback for missing/stale fixed windows, using each market's local clock.
        for tag, zone, start, end in (
            ("WMR_FIX", "Europe/London", 15*60+45, 16*60+5),
            ("ROLLOVER", "America/New_York", 16*60, 18*60),
        ):
            if tag in fixed_coverage:
                continue
            try:
                local = bar_dt.astimezone(ZoneInfo(zone))
            except ZoneInfoNotFoundError:
                continue
            minute = local.hour * 60 + local.minute + (local.second + local.microsecond / 1e6) / 60
            if local.weekday() < 5 and start <= minute <= end:
                tags.add(tag)
        return next((tag for tag in ("TIER1", "WMR_FIX", "ROLLOVER") if tag in tags), None)


# ──────────────────────────────────────────────────────────────────────────────
# JSONL ROTATING WRITER (bounded memory, daily/size rotation)
# ──────────────────────────────────────────────────────────────────────────────

class RotatingJsonlWriter:
    """Thread-safe JSONL writer with daily and size-based rotation."""

    def __init__(self, output_dir: str, max_size_mb: int = 10, daily_rotation: bool = True):
        self.output_dir = Path(output_dir)
        if not finite_number(max_size_mb) or max_size_mb <= 0:
            raise ValueError("JSONL size limit must be positive and finite")
        self.max_size = max_size_mb * 1024 * 1024
        self.daily_rotation = daily_rotation
        self._current_file: Optional[Path] = None
        self._current_size: int = 0
        self._current_date: str = ""
        self._lock = threading.RLock()

    def _get_target_file(self) -> Path:
        today = datetime.now(timezone.utc).strftime("%Y%m%d")
        return self.output_dir / f"cortex_observer_{today}.jsonl"

    def _rotate_if_needed(self, incoming_size: int = 0) -> None:
        with self._lock:
            today = datetime.now(timezone.utc).strftime("%Y%m%d")
            if self._current_file is None or (self.daily_rotation and today != self._current_date):
                self.output_dir.mkdir(parents=True, exist_ok=True)
                self._current_date = today
                base = self._get_target_file()
                candidates = [(0, base)]
                for path in self.output_dir.glob(f"{base.stem}_*.jsonl"):
                    suffix = path.stem[len(base.stem)+1:]
                    if suffix.isdigit():
                        candidates.append((int(suffix), path))
                seq, self._current_file = max(candidates, key=lambda item: item[0])
                self._sequence = seq
                self._base = base
                self._current_size = self._current_file.stat().st_size if self._current_file.exists() else 0
            if self._current_size and self._current_size + incoming_size > self.max_size:
                self._sequence += 1
                self._current_file = self._base.with_name(f"{self._base.stem}_{self._sequence:03d}.jsonl")
                self._current_size = 0

    def write(self, line: str) -> None:
        payload = line + "\n"
        size = len(payload.encode("utf-8"))
        with self._lock:
            for attempt in range(3):
                try:
                    self._rotate_if_needed(size)
                    with open(self._current_file, "a", encoding="utf-8", newline="\n") as stream:
                        stream.write(payload)
                    self._current_size += size
                    return
                except PermissionError:
                    if attempt == 2:
                        raise
                    time.sleep(0.01 * (attempt + 1))


# ──────────────────────────────────────────────────────────────────────────────
# CORTEX OBSERVER ENGINE (Pure Observer)
# ──────────────────────────────────────────────────────────────────────────────

class CortexObserver:
    """
    Pure cognitive observer for V10 Cortex Live.
    - observe_only=True: zero paper, zero strategy, zero embedding init
    - TF isolation: bounded deques per (symbol, tf, currency)
    - Detects 3 context types + macro_tag join
    - Outputs JSONL with rotation
    """

    OBSERVER_VERSION = "v1.0.0"
    CURRENCIES = ["usd", "eur", "gbp", "jpy", "cad", "chf", "aud", "nzd"]

    def __init__(self, config: ObserverConfig):
        self.config = config
        self.symbols = {s.upper() for s in config.symbols}
        self.timeframes = {tf.lower() for tf in config.timeframes}
        if config.history_maxlen < 1:
            raise ValueError("history_maxlen must be positive")
        self.running = False

        # Macro tag cache (lightweight, mtime-based)
        self.macro_cache = MacroTagCache(config.news_ledger_path, config.macro_tag_window_min)

        # JSONL output with rotation
        self.writer = RotatingJsonlWriter(
            config.output_dir,
            config.jsonl_max_size_mb,
            config.jsonl_daily_rotation
        )

        # State: per (symbol, tf) isolated histories
        # structure: {symbol: {tf: {currency: deque(maxlen=history_maxlen)}}}
        self.force_history: Dict[str, Dict[str, Dict[str, deque]]] = defaultdict(
            lambda: defaultdict(lambda: defaultdict(
                lambda: deque(maxlen=config.history_maxlen)
            ))
        )

        # Track last bar_time per (symbol, tf) for closed-bar detection
        self.last_bar_time: Dict[Tuple[str, str], int] = {}

        # Stats
        self.stats = {
            "bars_received": 0,
            "contexts_logged": 0,
            "dynamic_extreme_count": 0,
            "domino_oceanic_count": 0,
            "basket_node_count": 0,
            "macro_tag_hits": 0,
            "start_time": time.time(),
            "errors": 0,
        }

        logging.info(f"Cortex Observer initialized: observe_only={config.observe_only}")
        logging.info(f"  Symbols: {config.symbols}, TFs: {config.timeframes}")
        logging.info(f"  History maxlen: {config.history_maxlen}")
        logging.info(f"  Output: {config.output_dir}")

    def _ensure_history_structure(self, symbol: str, tf: str) -> None:
        """Ensure history structure exists for symbol+tf."""
        if tf not in self.force_history[symbol]:
            for ccy in self.CURRENCIES:
                self.force_history[symbol][tf][ccy] = deque(maxlen=self.config.history_maxlen)

    def _update_forces(self, symbol: str, tf: str, forces: Dict[str, Any]) -> bool:
        symbol, tf = symbol.upper(), tf.lower()
        if symbol not in self.symbols or tf not in self.timeframes:
            self.stats["errors"] += 1
            return False
        # Validate the entire snapshot before changing any deque.
        if not isinstance(forces, dict):
            self.stats["errors"] += 1
            return False
        values = {}
        for ccy, data in forces.items():
            name = str(ccy).lower()
            if name in self.CURRENCIES:
                value = data.get("value") if isinstance(data, dict) else data
                if not finite_number(value):
                    self.stats["errors"] += 1
                    return False
                values[name] = float(value)
        if set(values) != set(self.CURRENCIES):
            self.stats["errors"] += 1
            return False
        if not all(math.isfinite(v) for v in (
            sum(values.values()), values["gbp"] - values["usd"],
            values["eur"] - values["gbp"], max(values.values()) - min(values.values()),
        )):
            self.stats["errors"] += 1
            return False
        self._ensure_history_structure(symbol, tf)
        for ccy, value in values.items():
            self.force_history[symbol][tf][ccy].append(value)
        return True

    def _detect_dynamic_extreme(self, symbol: str, tf: str) -> Optional[Dict[str, Any]]:
        """Detect if GBP/USD are at dynamic extremes (P10/P90) vs their TF history."""
        if tf not in self.force_history[symbol]:
            return None

        gbp_hist = list(self.force_history[symbol][tf].get("gbp", []))
        usd_hist = list(self.force_history[symbol][tf].get("usd", []))

        min_bars = self.config.dynamic_extreme_min_bars
        if len(gbp_hist) < min_bars or len(usd_hist) < min_bars:
            return None

        gbp_arr = np.array(gbp_hist)
        usd_arr = np.array(usd_hist)

        gbp_p10, gbp_p90 = np.percentile(gbp_arr, [10, 90])
        usd_p10, usd_p90 = np.percentile(usd_arr, [10, 90])

        gbp_curr = gbp_hist[-1]
        usd_curr = usd_hist[-1]

        extremes = []
        if gbp_curr < gbp_p10:
            extremes.append({"currency": "GBP", "type": "P10_LOW", "value": gbp_curr, "threshold": gbp_p10})
        elif gbp_curr > gbp_p90:
            extremes.append({"currency": "GBP", "type": "P90_HIGH", "value": gbp_curr, "threshold": gbp_p90})

        if usd_curr < usd_p10:
            extremes.append({"currency": "USD", "type": "P10_LOW", "value": usd_curr, "threshold": usd_p10})
        elif usd_curr > usd_p90:
            extremes.append({"currency": "USD", "type": "P90_HIGH", "value": usd_curr, "threshold": usd_p90})

        if extremes:
            return {
                "extremes": extremes,
                "gbp_p10": float(gbp_p10), "gbp_p90": float(gbp_p90),
                "usd_p10": float(usd_p10), "usd_p90": float(usd_p90),
                "bars_used": len(gbp_hist),
            }
        return None

    def _detect_domino_oceanic(self, symbol: str, tf: str) -> Optional[Dict[str, Any]]:
        """Detect domino oceanic: AUD/NZD vs GBP/USD + CAD/JPY relative state."""
        if tf not in self.config.domino_oceanic_tfs:
            return None
        if tf not in self.force_history[symbol]:
            return None

        hist = self.force_history[symbol][tf]
        aud = list(hist.get("aud", []))
        nzd = list(hist.get("nzd", []))
        gbp = list(hist.get("gbp", []))
        usd = list(hist.get("usd", []))
        cad = list(hist.get("cad", []))
        jpy = list(hist.get("jpy", []))

        if len(aud) < 10 or len(nzd) < 10 or len(gbp) < 10 or len(usd) < 10 or len(cad) < 10 or len(jpy) < 10:
            return None

        # Current values
        aud_c, nzd_c = aud[-1], nzd[-1]
        gbp_c, usd_c = gbp[-1], usd[-1]
        cad_c, jpy_c = cad[-1], jpy[-1]

        # Rank within TF history (0=weakest, 1=strongest)
        def rank(val, arr):
            arr_np = np.array(arr)
            return float(np.sum(arr_np <= val) / len(arr_np))

        ranks = {
            "AUD": rank(aud_c, aud),
            "NZD": rank(nzd_c, nzd),
            "GBP": rank(gbp_c, gbp),
            "USD": rank(usd_c, usd),
            "CAD": rank(cad_c, cad),
            "JPY": rank(jpy_c, jpy),
        }

        # Domino: AUD/NZD extreme vs GBP/USD middle + CAD/JPY divergence
        aud_nzd_avg = (ranks["AUD"] + ranks["NZD"]) / 2
        gbp_usd_avg = (ranks["GBP"] + ranks["USD"]) / 2
        cad_jpy_diff = abs(ranks["CAD"] - ranks["JPY"])

        # Signal if AUD/NZD compressed (both high or both low) while GBP/USD neutral
        # and CAD/JPY diverging
        if (aud_nzd_avg > 0.8 or aud_nzd_avg < 0.2) and 0.3 < gbp_usd_avg < 0.7 and cad_jpy_diff > 0.4:
            return {
                "type": "domino_oceanic",
                "aud_nzd_rank_avg": round(aud_nzd_avg, 3),
                "gbp_usd_rank_avg": round(gbp_usd_avg, 3),
                "cad_jpy_rank_diff": round(cad_jpy_diff, 3),
                "ranks": {k: round(v, 3) for k, v in ranks.items()},
            }
        return None

    def _detect_basket_node(self, symbol: str, tf: str) -> Optional[Dict[str, Any]]:
        """Detect basket node: currencies compressed within < 4pts range."""
        if tf not in self.force_history[symbol]:
            return None

        hist = self.force_history[symbol][tf]
        curr_values = {}
        for ccy in self.CURRENCIES:
            h = hist.get(ccy, ())
            if h:
                curr_values[ccy.upper()] = h[-1]

        if len(curr_values) < 8:
            return None

        values = list(curr_values.values())
        spread = max(values) - min(values)
        threshold = self.config.basket_node_threshold_pts

        if spread < threshold:
            # Find which currencies are in the compressed cluster
            median_val = np.median(values)
            compressed = [ccy for ccy, v in curr_values.items() if abs(v - median_val) < threshold / 2]

            return {
                "type": "basket_node",
                "spread_pts": round(spread, 2),
                "threshold_pts": threshold,
                "compressed_currencies": compressed,
                "count": len(compressed),
                "median_force": round(float(median_val), 1),
                "all_forces": {k: round(v, 1) for k, v in curr_values.items()},
            }
        return None

    def _compute_core_metrics(self, symbol: str, tf: str) -> Tuple[float, float, float]:
        """Compute G_U, E_G, SUM8 for current bar."""
        if tf not in self.force_history[symbol]:
            return 0.0, 0.0, 0.0

        hist = self.force_history[symbol][tf]
        gbp = hist["gbp"][-1]
        usd = hist["usd"][-1]
        eur = hist["eur"][-1]

        g_u = round(gbp - usd, 1)
        e_g = round(eur - gbp, 1)

        sum8 = 0.0
        for ccy in self.CURRENCIES:
            h = hist.get(ccy, ())
            if h:
                sum8 += h[-1]

        return g_u, e_g, sum8

    def process_closed_bar(
        self,
        symbol: str,
        tf: str,
        bar_time: int,
        bar_close: float,
        forces: Dict[str, Any],
        tick_volume: int = 0,
        fatman_version: str = ""
    ) -> Optional[ObserverContext]:
        """
        Process a closed bar: update history, detect contexts, log JSONL.
        Returns ObserverContext if any context detected, None otherwise.
        """
        if not isinstance(symbol, str) or not isinstance(tf, str):
            self.stats["errors"] += 1
            return None
        symbol, tf = symbol.upper(), tf.lower()
        key = (symbol, tf)
        if symbol not in self.symbols or tf not in self.timeframes:
            self.stats["errors"] += 1
            return None
        if not valid_bar_time(bar_time) or not finite_number(bar_close) or not finite_number(tick_volume):
            self.stats["errors"] += 1
            return None
        if bar_time <= self.last_bar_time.get(key, 0):
            return None
        if not self._update_forces(symbol, tf, forces):
            return None
        self.last_bar_time[key] = bar_time

        # Detect 3 context types
        dyn_ext = self._detect_dynamic_extreme(symbol, tf)
        domino = self._detect_domino_oceanic(symbol, tf)
        basket = self._detect_basket_node(symbol, tf)

        # Macro tag
        macro_tag = self.macro_cache.get_macro_tag(bar_time)

        # Core metrics
        g_u, e_g, sum8 = self._compute_core_metrics(symbol, tf)

        # Only log if at least one context detected
        if not (dyn_ext or domino or basket):
            return None

        if macro_tag:
            self.stats["macro_tag_hits"] += 1

        # Build context
        ctx = ObserverContext(
            timestamp=datetime.now(timezone.utc).isoformat(),
            symbol=symbol,
            timeframe=tf,
            bar_time=bar_time,
            bar_close=bar_close,
            dynamic_extreme=dyn_ext,
            domino_oceanic=domino,
            basket_node=basket,
            macro_tag=macro_tag,
            g_u=g_u,
            e_g=e_g,
            sum8=sum8,
            sum8_out_of_range=tf in {"h4", "h1", "m30", "m15"} and not 350 <= sum8 <= 450,
            tick_volume=tick_volume,
            fatman_version=fatman_version,
        )

        # Write JSONL
        try:
            self.writer.write(ctx.to_json())
        except (ValueError, TypeError, OSError):
            self.stats["errors"] += 1
            logging.exception("Observer context write rejected")
            return None

        # Update stats
        self.stats["contexts_logged"] += 1
        if dyn_ext:
            self.stats["dynamic_extreme_count"] += 1
        if domino:
            self.stats["domino_oceanic_count"] += 1
        if basket:
            self.stats["basket_node_count"] += 1

        return ctx

    def process_message(self, topic: str, data: Dict[str, Any]) -> Optional[ObserverContext]:
        """Process incoming ZMQ message (forming/closed/ticks)."""
        self.stats["bars_received"] += 1

        if topic.startswith("closed.") and isinstance(data, dict):
            parts = topic.split(".")
            if len(parts) != 2:
                return None
            return self.process_closed_bar(
                data.get("symbol", "GBPUSD"), parts[1],
                data.get("bar_time", 0), data.get("close", 0.0),
                data.get("forces", {}), data.get("tick_volume", 0),
                data.get("fatman_version", ""),
            )

        return None

    def get_stats(self) -> Dict[str, Any]:
        """Return observer statistics."""
        uptime = time.time() - self.stats["start_time"]
        return {
            **self.stats,
            "uptime_sec": round(uptime, 1),
            "history_sizes": {
                symbol: {
                    tf: {ccy: len(dq) for ccy, dq in tfs.items()}
                    for tf, tfs in symbol_tfs.items()
                }
                for symbol, symbol_tfs in self.force_history.items()
            },
        }

    def stop(self) -> None:
        self.running = False
        logging.info(f"Cortex Observer stopped: {self.get_stats()}")


# ──────────────────────────────────────────────────────────────────────────────
# FACTORY (for CortexLive integration)
# ──────────────────────────────────────────────────────────────────────────────

def create_observer(config: Optional[ObserverConfig] = None) -> CortexObserver:
    """Factory to create CortexObserver with optional config."""
    if config is None:
        config = ObserverConfig()
    return CortexObserver(config)