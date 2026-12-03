"""Causal, read-only view of the eight GBPUSD closed-bar tables."""
from __future__ import annotations

import math
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.v10.v10_cortex_observer import CURRENCIES, LONDON, NEW_YORK, TF_SECONDS, _market_time
from scripts.v10_news_ledger import hygiene_tags, paris_time

UTC = timezone.utc
SYMBOL = "GBPUSD"
REPO_ROOT = Path(__file__).resolve().parents[2]
PRODUCTION_ROOT = Path("D:/Projet/V10")
SOURCE_DB = PRODUCTION_ROOT / "data/v10_closed.db"


def default_source_db():
    configured = os.environ.get("V10_CLOSED_DB_PATH")
    local = REPO_ROOT / "data/v10_closed.db"
    return Path(configured) if configured else local if local.is_file() else SOURCE_DB


def replace_with_retry(source, destination):
    for attempt in range(5):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.02 * (attempt + 1))


def in_data_dir(path):
    return any(path.is_relative_to((root / "data").resolve()) for root in (REPO_ROOT, PRODUCTION_ROOT))
COALITION_TFS = frozenset({"h4", "h1", "m30", "m15"})
HISTORY_DAYS = dict(w1=42, d1=42, h4=30, h1=45, m30=20, m15=18, m5=8, m1=2)


def open_readonly(path):
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=5.0)
    conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row
    return conn


def cold_backup(source, destination):
    """Publish a complete rollback-journal snapshot, including committed WAL pages."""
    destination = Path(destination).resolve()
    if destination == Path(source).resolve() or in_data_dir(destination):
        raise ValueError("Destination de copie interdite")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, suffix=".tmp", delete=False) as stream:
        tmp = Path(stream.name)
    try:
        deadline = time.monotonic() + 5.0

        def check_timeout(status, _remaining, _total):
            if status != sqlite3.SQLITE_DONE and time.monotonic() > deadline:
                raise TimeoutError("Copie SQLite trop longue")

        with closing(open_readonly(source)) as src, closing(sqlite3.connect(tmp)) as dst:
            src.backup(dst, pages=256, progress=check_timeout, sleep=0.05)
            dst.execute("PRAGMA journal_mode=DELETE")
        with tmp.open("r+b") as stream:
            os.fsync(stream.fileno())
        replace_with_retry(tmp, destination)
    finally:
        tmp.unlink(missing_ok=True)
    return destination


@contextmanager
def cold_snapshot(source):
    with TemporaryDirectory(prefix="v10-oeil-db-") as directory:
        yield cold_backup(source, Path(directory) / "closed.db")


@contextmanager
def cold_connection(source):
    with cold_snapshot(source) as snapshot, closing(open_readonly(snapshot)) as conn:
        yield conn


def _numeric(value):
    try:
        return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
    except OverflowError:
        return False


def epoch(value):
    try:
        try:
            value = float(value) if isinstance(value, str) else value
        except ValueError:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).timestamp()
        if _numeric(value):
            return value / 1000 if abs(value) >= 1e11 else value
    except (ValueError, OverflowError, OSError):
        pass
    return None


def normalize_stamp(raw, duration, marker=None, created=None, version=None, close=None):
    """Return canonical UTC open and broker flag, or None for inconsistent clocks."""
    raw, explicit, close_ts = epoch(raw), epoch(marker), epoch(close)
    if raw is None or raw <= 0 or (marker is not None and explicit is None):
        return None
    if explicit == 0:
        explicit = None
    if explicit is not None and raw - explicit not in (0, 7200, 10800):
        return None
    if explicit is not None and explicit != raw:
        stamp = explicit
    elif close_ts is not None and raw + duration - close_ts in (7200, 10800):
        stamp = close_ts - duration
    elif explicit == raw and version == "v2.0.0":
        # These backfills copied a fixed GMT+2 clock into the UTC column.
        stamp = raw - 7200
    elif created is not None and raw + duration > created + 120:
        # Prefer the smallest broker offset consistent with the insertion time.
        stamp = raw - 7200
        if stamp + duration > created + 120:
            stamp = raw - 10800
        if stamp + duration > created + 120:
            return None
    else:
        stamp = raw
    if close is not None and close_ts not in (raw + duration, stamp + duration):
        return None
    return int(stamp), int(stamp != raw)


def row_clock(row, duration):
    created = epoch(row.get("created_ts"))
    if created is None:
        created = epoch(row.get("created_at"))
    return normalize_stamp(row.get("bar_time"), duration, row.get("bar_time_utc"),
                           created, row.get("fatman_version"), row.get("bar_close_time"))


def warmup_status(value):
    text = str(value).strip().lower()
    if text in {"1", "1.0", "true"}:
        return 1
    if text in {"0", "0.0", "false"}:
        return 0
    return None


def message_warmup(row):
    warm = row.get("warmup_ok")
    if warm is None and isinstance(row.get("forces"), dict):
        ref = row["forces"].get("gbp", row["forces"].get("GBP"))
        warm = ref.get("warmup_ok") if isinstance(ref, dict) else None
    return warm


def sdi_quality(tf, forces, warm, *, full_basket=False):
    """A valid basket carries its sum even when it warrants a warning."""
    if tf in {"m1", "m5"} and not full_basket:
        return "ok", None
    if warmup_status(warm) == 0:
        return "low_warmup", None
    if tf == "w1":
        return "neutral_w1", None
    if warmup_status(warm) != 1:
        return "unknown_warmup", None
    if len(forces) != len(CURRENCIES):
        return "invalid_sdi", None
    total = math.fsum(forces.values())
    return ("ok" if 350 <= total <= 450 else "sum8_warn"), total


def is_forming(value):
    return value == 1 or isinstance(value, str) and value.strip().lower() in {"1", "true"}


def closed_predicate(columns):
    return (" AND lower(trim(CAST(COALESCE(is_forming, 0) AS TEXT))) NOT IN ('1', 'true')"
            if "is_forming" in columns else "")


def time_masks(ts_utc):
    utc = datetime.fromtimestamp(ts_utc, UTC)
    london = _market_time(utc, LONDON)
    ny = _market_time(utc, NEW_YORK)
    minute = london.hour * 60 + london.minute
    ny_minute = ny.hour * 60 + ny.minute
    weekday = london.weekday() < 5
    fix = weekday and 945 <= minute < 965
    london_open = weekday and 420 <= minute < 540
    overlap = weekday and 720 <= minute < 945
    return {
        **hygiene_tags(utc),
        "is_rollover": ny.weekday() in (0, 1, 2, 3, 4, 6) and 960 <= ny_minute < 1080,
        "is_wmr_fix": fix,
        "is_london_open": london_open,
        "is_ny_overlap": overlap,
        "post_fix_armed": weekday and minute >= 965,
        "session_active": london_open or overlap or weekday and 965 <= minute < 1020,
    }


def make_bar(row, tf, *, live=False, full_basket=False):
    """Apply the historical clock rule. Bridge messages use explicit UTC."""
    stamp = row.get("bar_time")
    if not _numeric(stamp) or stamp <= 0 or is_forming(row.get("is_forming")):
        return None
    duration = TF_SECONDS[tf]
    if live:
        raw = epoch(row.get("bar_time_utc"))
        stamp, shifted = int(raw if raw is not None and raw > 0 else stamp), 0
        if row.get("bar_close_time") is not None and epoch(row["bar_close_time"]) != stamp + duration:
            return None
    else:
        clock = row_clock(row, duration)
        if clock is None:
            return None
        stamp, shifted = clock
    close = row.get("close")
    if not _numeric(close) or close <= 0:
        return None
    bar = dict(tf_chart=tf.upper(), tf_fatman=tf.upper(), symbol=SYMBOL, ts_utc=stamp,
               bar_end_ts=stamp + duration, is_gmt2=int(shifted), close=close)
    for key in ("open", "high", "low"):
        value = row.get(key)
        bar[key] = value if _numeric(value) and value > 0 else None
    volume = row.get("tick_volume")
    bar["tick_volume"] = max(0, volume) if _numeric(volume) else None

    spread = row.get("spread_points")
    bar["spread_points"] = spread if _numeric(spread) and spread >= 0 else None
    bar["warmup_ok"] = warmup_status(message_warmup(row))

    raw_forces = row.get("forces") if live else {c: row.get(f"f_{c}") for c in CURRENCIES}
    raw_forces = raw_forces if isinstance(raw_forces, dict) else {}
    forces = {}
    for currency in CURRENCIES:
        value = raw_forces.get(currency)
        if isinstance(value, dict):
            value = value.get("value")
        if _numeric(value) and 0 <= value <= 100:
            forces[currency] = value
    quality, total = sdi_quality(tf, forces, message_warmup(row) if live else row.get("warmup_ok"), full_basket=full_basket)
    # B#1: when full_basket=True and total is None (low_warmup/unknown_warmup/invalid_sdi),
    # clear forces for ALL timeframes including m1
    if full_basket and total is None:
        forces = {}
    elif tf not in {"m1", "m5"} and total is None:
        forces = {}
    if tf in {"m1", "m5"}:
        bar["eur_local"] = forces.get("eur")
        if tf == "m5":
            bar["radar_jpy"] = forces.get("jpy")
            # 8-currency basket for M5 (B#1)
            warm = message_warmup(row) if live else row.get("warmup_ok")
            ws = warmup_status(warm)
            if ws == 0:
                q8, t8, f8 = "low_warmup", None, {}
            elif ws != 1:
                q8, t8, f8 = "unknown_warmup", None, {}
            elif len(forces) != len(CURRENCIES):
                q8, t8, f8 = "invalid_sdi", None, {}
            else:
                t8 = math.fsum(forces.values())
                q8 = "ok" if 350 <= t8 <= 450 else "sum8_warn"
                f8 = dict(forces)
            bar["forces_8"] = f8
            bar["sdi_quality_8"] = q8
            bar["sum8_8"] = t8
            bar["sum8_warn_8"] = (q8 == "sum8_warn")
            # If full_basket and quality_8 is not ok, clear forces for consistency
            if full_basket and q8 not in ("ok", "sum8_warn"):
                forces = {}
        if not full_basket:
            forces = {key: forces[key] for key in ("gbp", "usd") if key in forces}
    bar.update(forces=forces, sdi_quality=quality, sum8=total,
               sum8_warn=quality == "sum8_warn", **time_masks(bar["bar_end_ts"]))
    return bar


def _closed_projection(conn, tf, *, timestamps_only=False):
    table = f"closed_{tf}"
    columns = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
    if not {"symbol", "bar_time", "close"} <= columns:
        return None
    clock_columns = ("bar_time", "bar_time_utc", "created_ts", "created_at", "fatman_version", "bar_close_time", "close")
    wanted = clock_columns if timestamps_only else (
        *clock_columns, "open", "high", "low", "tick_volume", "spread_points", "warmup_ok", *(f"f_{c}" for c in CURRENCIES)
    )
    fields = ", ".join(f'"{c}"' for c in wanted if c in columns)
    closed = closed_predicate(columns)
    return f'SELECT {fields} FROM "{table}" WHERE symbol=?{closed}'


def load_bars(conn, tf, start, end, *, return_conflicts=False, full_basket=False):
    """Inclusive bounds on open and close, respectively, in UTC.

    Args:
        conn: SQLite connection (read-only)
        tf: Timeframe string (m1, m5, m15, m30, h1, h4, d1, w1)
        start: Start timestamp (inclusive, bar open time)
        end: End timestamp (inclusive, bar close time)
        return_conflicts: If True, returns (bars, conflicts). If False (default), returns bars only for backward compatibility.
        full_basket: If True, keeps all 8 forces for m1/m5 instead of truncating to gbp/usd.

    Returns:
        bars: List of bar dicts, or (bars, conflicts) if return_conflicts=True
    """
    if tf not in TF_SECONDS:
        raise ValueError(f"TF inconnu {tf}")
    query = _closed_projection(conn, tf)
    if query is None:
        return ([], []) if return_conflicts else []
    rows = conn.execute(query + " AND bar_time BETWEEN ? AND ?", (SYMBOL, start, end + 10800))
    best = {}
    conflicts = []
    for record in rows:
        row = dict(record)
        bar = make_bar(row, tf, full_basket=full_basket)
        if bar is None or bar["ts_utc"] < start or bar["bar_end_ts"] > end:
            continue
        created = epoch(row.get("created_at", row.get("created_ts")))
        priority = (bar["is_gmt2"], -created if created is not None else float("inf"))
        stamp = bar["ts_utc"]
        if stamp not in best:
            best[stamp] = (priority, bar, [row])  # keep original row for provenance
        else:
            # Conflict detected - track provenance
            existing_priority, existing_bar, existing_rows = best[stamp]
            if priority < existing_priority:
                # New row wins, old becomes rejected
                rejected = [{
                    "bar_time": r.get("bar_time"),
                    "bar_time_utc": r.get("bar_time_utc"),
                    "created_at": r.get("created_at", r.get("created_ts")),
                    "fatman_version": r.get("fatman_version"),
                    "shifted": existing_bar["is_gmt2"],
                    "provenance": "rejected_in_favor_of_earlier_created"
                } for r in existing_rows]
                best[stamp] = (priority, bar, [row])
                conflicts.append({
                    "stamp": stamp,
                    "chosen": bar,
                    "rejected": rejected,
                    "conflict_type": "utc_normalization_priority"
                })
            else:
                # Existing wins, new becomes rejected
                rejected = [{
                    "bar_time": row.get("bar_time"),
                    "bar_time_utc": row.get("bar_time_utc"),
                    "created_at": row.get("created_at", row.get("created_ts")),
                    "fatman_version": row.get("fatman_version"),
                    "shifted": bar["is_gmt2"],
                    "provenance": "rejected_in_favor_of_earlier_created"
                }]
                existing_rows.append(row)
                conflicts.append({
                    "stamp": stamp,
                    "chosen": existing_bar,
                    "rejected": rejected,
                    "conflict_type": "utc_normalization_priority"
                })
    bars = [best[stamp][1] for stamp in sorted(best)]
    if return_conflicts:
        return bars, conflicts
    return bars


def latest_close(conn, now):
    latest = None
    for tf, duration in TF_SECONDS.items():
        query = _closed_projection(conn, tf, timestamps_only=True)
        if query is None:
            continue
        cursor = conn.execute(query + " AND bar_time<=? ORDER BY bar_time DESC",
                              (SYMBOL, now - duration + 10800))
        for row in cursor:
            if latest is not None and row["bar_time"] + duration <= latest:
                break
            bar = make_bar(dict(row), tf)
            if bar is not None and bar["bar_end_ts"] <= now:
                latest = max(latest or 0, bar["bar_end_ts"])
    return latest


def clock_labels(ts_utc):
    utc = datetime.fromtimestamp(ts_utc, UTC)
    broker = utc.astimezone(timezone(timedelta(hours=2)))
    return (utc.strftime("%Y-%m-%d %H:%M UTC"), paris_time(utc).strftime("%H:%M %Z"),
            broker.strftime("%H:%M GMT+2"))



def paris_to_utc(local, *, fold=0):
    """Convert a Paris civil time, rejecting the missing spring hour."""
    if fold not in (0, 1):
        raise ValueError("fold doit être 0 ou 1")
    if local.tzinfo is not None:
        return local.astimezone(UTC)
    try:
        zone = ZoneInfo("Europe/Paris")
        candidate = local.replace(tzinfo=zone, fold=fold).astimezone(UTC)
        if paris_time(candidate).replace(tzinfo=None) == local:
            return candidate
    except ZoneInfoNotFoundError:
        candidates = [local.replace(tzinfo=UTC) - timedelta(hours=offset) for offset in (2, 1)]
        matches = [stamp for stamp in candidates if paris_time(stamp).replace(tzinfo=None) == local]
        if matches:
            return matches[fold] if len(matches) > 1 else matches[0]
    raise ValueError("Heure civile inexistante en Europe/Paris")
