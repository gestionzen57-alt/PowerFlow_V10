#!/usr/bin/env python3
"""Zone 1: cold snapshots and TF-local visibility only; no trading decisions."""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import sqlite3
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.v10 import v10_db_lens as lens
from scripts.v10_news_ledger import atomic_write, paris_time, parse_event_time, format_date_block, inject_fixed_windows, resolve_scope

BACKUP_ROOT = Path("D:/Backup_V10")
COLD_DB = BACKUP_ROOT / "v10_closed_cold.db"
EXPORT_DIR = BACKUP_ROOT / "export_froid"
LEDGER_PATH = BACKUP_ROOT / "v10_news_ledger.json"

SYMBOL = "GBPUSD"
TF_ORDER = ["w1", "d1", "h4", "h1", "m30", "m15", "m5"]
TF_LABELS = {"w1": "W1", "d1": "D1", "h4": "H4", "h1": "H1", "m30": "M30", "m15": "M15", "m5": "M5"}
TF_SECONDS = {"w1": 604800, "d1": 86400, "h4": 14400, "h1": 3600, "m30": 1800, "m15": 900, "m5": 300}
CURRENCIES = ["f_usd", "f_eur", "f_gbp", "f_jpy", "f_cad", "f_chf", "f_aud", "f_nzd"]
PAIR_CURRENCIES = ["f_gbp", "f_usd", "f_eur"]
BASKET_CURRENCIES = ["f_aud", "f_nzd", "f_jpy", "f_cad"]


SOURCE_DB = Path("D:/Projet/V10/data/v10_closed.db")
LOOKBACK_DAYS = {"w1": 210, "d1": 45, "h4": 15, "h1": 5, "m30": 3, "m15": 2, "m5": 2}


def ensure_dirs() -> None:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)


def cold_backup() -> bool:
    """The live source is read-only. Publish only a completed cold copy."""
    tmp = COLD_DB.with_name(COLD_DB.name + ".tmp")
    src_conn = dst_conn = None
    try:
        COLD_DB.parent.mkdir(parents=True, exist_ok=True)
        tmp.unlink(missing_ok=True)
        src_conn = sqlite3.connect(f"file:{SOURCE_DB.as_posix()}?mode=ro", uri=True, timeout=5.0)
        dst_conn = sqlite3.connect(tmp, timeout=20.0)
        src_conn.backup(dst_conn)
        dst_conn.close()
        dst_conn = None
        src_conn.close()
        src_conn = None
        with tmp.open("r+b") as stream:
            os.fsync(stream.fileno())
        os.replace(tmp, COLD_DB)
        print(f"[Cockpit] Cold backup OK -> {COLD_DB}")
        return True
    except (sqlite3.Error, OSError) as exc:
        print(f"[Cockpit] Cold backup échoué: {exc}")
        return False
    finally:
        for conn in (dst_conn, src_conn):
            if conn is not None:
                conn.close()
        tmp.unlink(missing_ok=True)


def load_cold_db() -> sqlite3.Connection:
    return sqlite3.connect(f"file:{COLD_DB.as_posix()}?mode=ro", uri=True, timeout=5.0)


def finite(value) -> bool:
    try:
        return value is not None and math.isfinite(float(value))
    except (ValueError, TypeError, OverflowError):
        return False


def created_timestamp(value) -> float | None:
    return lens.epoch(value)


def normalize_gmt2_to_utc(bars: list[dict]) -> list[dict]:
    result = []
    for original in bars:
        b = dict(original)
        duration = TF_SECONDS[b["_tf"]]
        clock = lens.row_clock(b, duration)
        if clock is None or lens.is_forming(b.get("is_forming")):
            continue
        b["ts_utc"], b["is_gmt2"] = clock
        b["bar_time_utc"] = b["ts_utc"]
        b["bar_end_ts"] = b["ts_utc"] + duration
        result.append(b)
    return result


def deduplicate_bars(bars: list[dict]) -> list[dict]:
    best = {}
    def priority(b):
        created = created_timestamp(b.get("created_at", b.get("created_ts")))
        return (b["is_gmt2"], -(created if created is not None else float("-inf")))
    for b in bars:
        key = (b["_tf"], b["ts_utc"])
        if key not in best or priority(b) < priority(best[key]):
            best[key] = b
    return sorted(best.values(), key=lambda b: (b["ts_utc"], b["_tf"]))


def filter_warmup_sum8(bars: list[dict], tf: str) -> list[dict]:
    result = []
    for row in bars:
        b = dict(row)
        keys = PAIR_CURRENCIES if tf == "m5" else CURRENCIES
        forces = {key: b.get(key) for key in keys
                  if lens._numeric(b.get(key)) and 0 <= b[key] <= 100}
        quality, total = lens.sdi_quality(tf, forces, b.get("warmup_ok"))
        if tf != "m5" and total is None:
            forces = {}
        b.update({key: forces.get(key) for key in CURRENCIES},
                 sdi_quality=quality, sum8=total, sum8_warn=quality == "sum8_warn")
        result.append(b)
    return result


def get_bars(conn: sqlite3.Connection, tf: str, target_date: datetime) -> list[dict]:
    """Validate schema, normalize, deduplicate, then bound by UTC close time."""
    if tf not in TF_SECONDS:
        raise ValueError(f"TF inconnu: {tf}")
    table = f"closed_{tf}"
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return []
    columns = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')}
    required = {"symbol", "bar_time", "close"}
    if not required <= columns:
        return []
    start = utc_day_start(target_date)
    lower = int((start - timedelta(days=LOOKBACK_DAYS[tf])).timestamp())
    end = int((start + timedelta(days=1)).timestamp())
    cutoff = min(end, int(datetime.now(timezone.utc).timestamp()))
    cursor = conn.execute(f'SELECT * FROM "{table}" WHERE symbol=? AND bar_time>=? AND bar_time<?',
                          (SYMBOL, lower, end + 10800))
    names = [col[0] for col in cursor.description]
    raw = [dict(zip(names, row), _tf=tf) for row in cursor]
    bars = deduplicate_bars(normalize_gmt2_to_utc(raw))
    bars = [b for b in bars if lower <= b["ts_utc"] and b["bar_end_ts"] <= cutoff
            and all(finite(b.get(c)) and b[c] > 0 for c in ("open", "high", "low", "close"))]
    return filter_warmup_sum8(bars, tf)


def compute_atr14(bars: list[dict]) -> float | None:
    if len(bars) < 15:
        return None
    recent = bars[-15:]
    if not all(finite(b.get(c)) for b in recent for c in ("high", "low", "close")):
        return None
    trs = [max(b["high"] - b["low"], abs(b["high"] - prev["close"]), abs(b["low"] - prev["close"]))
           for prev, b in zip(recent, recent[1:])]
    return round(sum(trs) / 14 * 10000, 1)

def compute_percentile_bounds(values: list[float], p: float) -> float:
    """Calcule le percentile p sur une liste de valeurs."""
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    idx = int(len(sorted_vals) * p / 100)
    idx = min(idx, len(sorted_vals) - 1)
    return sorted_vals[idx]


def analyze_tf(bars: list[dict], tf: str, key_levels: dict) -> dict:
    """Analyse complète d'un TF."""
    # Structure par défaut pour barres vides
    default = {
        "tf": TF_LABELS[tf],
        "bars": 0,
        "close": 0.0,
        "g": 0.0, "u": 0.0, "e": 0.0,
        "gu": 0.0, "eg": 0.0,
        "top2": "", "bot2": "",
        "pos_pct": 0.0,
        "atr14": None,
        "walls": "",
    }

    if not bars:
        return default

    last = bars[-1]
    g, u, e = (last.get(c) for c in PAIR_CURRENCIES)
    gu = g - u if g is not None and u is not None else None
    eg = e - g if e is not None and g is not None else None
    basket_vals = {c: last[c] for c in BASKET_CURRENCIES if finite(last.get(c))}
    sorted_basket = sorted(basket_vals.items(), key=lambda x: x[1], reverse=True)
    top2 = [f"{k[2:].upper()}:{v:.1f}" for k, v in sorted_basket[:2]]
    bot2 = [f"{k[2:].upper()}:{v:.1f}" for k, v in sorted_basket[-2:]]

    # Position vs bornes P10/P90 sur barres propres dispo
    closes = [b["close"] for b in bars]
    p10 = compute_percentile_bounds(closes, 10)
    p90 = compute_percentile_bounds(closes, 90)
    pos_pct = 0.0
    if p90 != p10:
        pos_pct = round((last["close"] - p10) / (p90 - p10) * 100, 1)

    # ATR14
    atr14 = compute_atr14(bars)

    return {
        "tf": TF_LABELS[tf],
        "bars": len(bars),
        "close": last["close"],
        "g": g, "u": u, "e": e, "gu": gu, "eg": eg,
        "top2": " ".join(top2),
        "bot2": " ".join(bot2),
        "pos_pct": pos_pct,
        "atr14": atr14,
        "walls": "",
    }



def get_key_levels(conn: sqlite3.Connection, target_date: datetime, bars_by_tf=None) -> dict:
    bars_by_tf = bars_by_tf if bars_by_tf is not None else {tf: get_bars(conn, tf, target_date) for tf in TF_ORDER}
    day_start = int(utc_day_start(target_date).timestamp())
    levels = {}
    for tf in ("w1", "d1"):
        previous = [b for b in bars_by_tf[tf] if b["ts_utc"] < day_start and b["ts_utc"] + TF_SECONDS[tf] <= day_start]
        if previous:
            levels[f"prev_{tf}_high"] = previous[-1]["high"]
            levels[f"prev_{tf}_low"] = previous[-1]["low"]
    for tf in ("h1", "m15"):
        today = [b for b in bars_by_tf[tf] if b["ts_utc"] >= day_start]
        if today:
            levels[f"today_{tf}_high"] = max(b["high"] for b in today)
            levels[f"today_{tf}_low"] = min(b["low"] for b in today)
    return levels


def load_macro_ledger() -> list[dict]:
    try:
        data = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
        return [e for e in data if isinstance(e, dict) and parse_event_time(e.get("event_utc"))] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def macro_tag(ts: int, events: list[dict]) -> str:
    dt = datetime.fromtimestamp(ts, timezone.utc)
    tags = []
    for event in events:
        start = parse_event_time(event.get("event_utc"))
        end = parse_event_time(event.get("window_end_utc"))
        if start and ((start <= dt <= end) if end else abs((dt-start).total_seconds()) <= 900):
            if event.get("title") and event["title"] not in tags:
                tags.append(event["title"])
    return " | ".join(tags)


def utc_day_start(target_date: datetime) -> datetime:
    if target_date.utcoffset() is None:
        target_date = target_date.replace(tzinfo=timezone.utc)
    return target_date.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def get_macro_veto_block(target_date: datetime, ledger=None) -> str:
    """Affiche le bloc macro et les compteurs CORE/BASKET pour le jour UTC."""
    ledger = load_macro_ledger() if ledger is None else ledger
    start = utc_day_start(target_date)
    end = start + timedelta(days=1)
    core = basket = 0
    for event in ledger:
        if not isinstance(event, dict):
            continue
        dt = parse_event_time(event.get("event_utc"))
        if dt is None or not start <= dt < end:
            continue
        if resolve_scope(event) == "core_pair":
            core += 1
        else:
            basket += 1
    base = format_date_block(f"{start:%Y-%m-%d}", ledger)
    return f"{base}\n  [SCOPE] CORE:{core} | BASKET:{basket}"


def build_cockpit(target_date: datetime, export_csv: bool = False, replay: bool = False) -> tuple[str, str | None]:
    target_date = utc_day_start(target_date)
    if not replay and not cold_backup():
        raise RuntimeError("Cold backup échoué; cockpit existant conservé")
    conn = load_cold_db()
    try:
        bars_by_tf = {tf: get_bars(conn, tf, target_date) for tf in TF_ORDER}
        levels = get_key_levels(conn, target_date, bars_by_tf)
    finally:
        conn.close()
    ledger = load_macro_ledger()  # One disk read for text and CSV, all TFs.
    events = [event for event in ledger if event.get("source") != "fixed_window"]
    for offset in (-1, 0, 1):
        events.extend(inject_fixed_windows(target_date + timedelta(days=offset)))
    events = list({(e.get("event_utc"), e.get("currency"), e.get("title")): e for e in events}.values())
    events.sort(key=lambda e: parse_event_time(e["event_utc"]))
    mode = " REPLAY" if replay else ""
    lines = [f"=== V10 COCKPIT{mode} {target_date:%Y-%m-%d} UTC ===",
             f"Generated: {paris_time(datetime.now(timezone.utc)):%H:%M:%S %Z} (Europe/Paris)",
             "MURS HTF | " + " | ".join(f"{k}:{v:.5f}" for k, v in levels.items()),
             "TF   Close      G     U     E     G-U    E-G    Top2 / Bot2                 Pos%   ATR14"]
    csv_rows = []
    headers = ["tf", "bar_time_utc", "bar_time_paris", "open", "high", "low", "close"] + CURRENCIES + ["macro_tag", "sdi_quality", "sum8", "sum8_warn", "tick_volume", "bar_end_utc"]
    for tf, bars in bars_by_tf.items():
        if not bars:
            lines.append(f"{TF_LABELS[tf]:<4} N/A (aucune barre close valide dans le lookback)")
            continue
        a = analyze_tf(bars, tf, {})
        atr = f"{a['atr14']:.1f}" if a["atr14"] is not None else "N/A (<15 barres closes)"
        metrics = " ".join(f"{format(a[key], spec) if a[key] is not None else '—':>5}"
                           for key, spec in (("g", ".1f"), ("u", ".1f"), ("e", ".1f"),
                                             ("gu", "+.1f"), ("eg", "+.1f")))
        basket = f"{a['top2']} / {a['bot2']}" if a["top2"] else "—"
        quality = bars[-1]["sdi_quality"]
        lines.append(f"{a['tf']:<4} {a['close']:.5f} {metrics} {basket} {a['pos_pct']:5.1f} {atr} · {quality}")
        if export_csv:
            day_start = int(target_date.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
            for b in bars:
                if not day_start <= b["ts_utc"] < day_start + 86400:
                    continue
                dt = datetime.fromtimestamp(b["ts_utc"], timezone.utc)
                csv_rows.append([TF_LABELS[tf], dt.isoformat(), paris_time(dt).isoformat(),
                                 *[b.get(c) for c in ("open", "high", "low", "close")],
                                 *[b[c] for c in CURRENCIES], macro_tag(b["bar_end_ts"], events),
                                 b["sdi_quality"], b["sum8"], b["sum8_warn"], b.get("tick_volume"),
                                 datetime.fromtimestamp(b["bar_end_ts"], timezone.utc).isoformat()])
    lines.extend(["", get_macro_veto_block(target_date, events)])
    csv_path = None
    if export_csv:
        path = EXPORT_DIR / f"extract_{target_date:%Y-%m-%d}_tagged.csv"
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerow(headers)
        writer.writerows(csv_rows)
        atomic_write(path, buffer.getvalue())
        csv_path = str(path)
    return "\n".join(lines), csv_path


def build_cockpit_live() -> str:
    return build_cockpit(datetime.now(timezone.utc))[0]


def build_cockpit_replay(target_date: datetime, export_csv: bool = False) -> tuple[str, str | None]:
    return build_cockpit(target_date, export_csv, replay=True)


def write_cockpit_file(content: str, target_date: datetime, export_dir: Path | None = None) -> Path:
    path = (export_dir if export_dir is not None else EXPORT_DIR) / f"cockpit_{target_date:%Y-%m-%d}.txt"
    atomic_write(path, content)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="V10 cockpit Zone 1")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--live", action="store_true")
    group.add_argument("--replay")
    parser.add_argument("--csv", action="store_true")
    args = parser.parse_args()
    try:
        target = datetime.now(timezone.utc) if args.live else datetime.strptime(args.replay, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        target = target.replace(hour=0, minute=0, second=0, microsecond=0)
        content, _ = build_cockpit(target, args.csv, replay=not args.live)
        path = write_cockpit_file(content, target)
        print(f"[Cockpit] Écrit: {path}")
        print(content)
        return 0
    except (RuntimeError, OSError, sqlite3.Error, ValueError) as exc:
        print(f"[Cockpit] ERREUR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
