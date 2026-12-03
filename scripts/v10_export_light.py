#!/usr/bin/env python3
"""Exporte un CSV V10 de 23 colonnes depuis un CSV brut ou une copie froide."""

from __future__ import annotations

import argparse
import csv
import re
import sqlite3
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.v10.v10_db_lens import CURRENCIES, TF_SECONDS, cold_connection, default_source_db, load_bars, paris_time
from scripts.v10_rotation_rangs import EXPORT_DIR, atomic_write_csv

UTC = timezone.utc
LIGHT_COLUMNS = [
    "tf", "is_forming", "dt_utc", "dt_paris", "ts_utc",
    "open", "high", "low", "close", "tick_volume", "spread_points",
    *(f"f_{c}" for c in CURRENCIES),
    "g_u", "e_g", "sum8", "warmup_ok",
]


def compute_light_row(bar: dict, tf: str) -> dict:
    forces = bar["forces"]
    gbp, usd = forces.get("gbp"), forces.get("usd")
    eur = forces.get("eur", bar.get("eur_local"))
    stamp = datetime.fromtimestamp(bar["ts_utc"], UTC)
    return {
        "tf": tf.upper(),
        "is_forming": 0,
        "dt_utc": stamp.strftime("%Y-%m-%d %H:%M:%S UTC"),
        "dt_paris": paris_time(stamp).strftime("%Y-%m-%d %H:%M:%S %Z"),
        **{key: bar.get(key) for key in ("ts_utc", "open", "high", "low", "close",
                                        "tick_volume", "spread_points", "sum8", "warmup_ok")},
        **{f"f_{c}": forces.get(c) for c in CURRENCIES},
        "f_eur": eur,
        "f_jpy": forces.get("jpy", bar.get("radar_jpy")),
        "g_u": round(gbp - usd, 2) if gbp is not None and usd is not None else None,
        "e_g": round(eur - gbp, 2) if eur is not None and gbp is not None else None,
    }


def export_from_db_range(start_date: date, end_date: date, no_m1: bool = False,
                         output_path: Path | None = None) -> tuple[int, int, int, Path]:
    if start_date > end_date:
        raise ValueError("La date de début doit précéder la date de fin.")
    start = datetime.combine(start_date, time.min, UTC).timestamp()
    stop = datetime.combine(end_date + timedelta(days=1), time.min, UTC).timestamp()
    frames = tuple(reversed(TF_SECONDS))
    order = {tf.upper(): i for i, tf in enumerate(frames)}
    rows = []
    count_in = 0
    with cold_connection(default_source_db()) as conn:
        for tf in frames:
            bars = load_bars(conn, tf, start - TF_SECONDS[tf], stop)
            bars = [bar for bar in bars if start <= bar["bar_end_ts"] < stop]
            count_in += len(bars)
            if not (no_m1 and tf == "m1"):
                rows.extend(compute_light_row(bar, tf) for bar in bars)
    rows.sort(key=lambda row: (row["ts_utc"], order[row["tf"]]))
    if output_path is None:
        suffix = "_nom1" if no_m1 else ""
        if start_date == end_date:
            filename = f"live_light{suffix}_{start_date:%Y-%m-%d}.csv"
        else:
            filename = f"semaine_light{suffix}_{start_date:%Y-%m-%d}_to_{end_date:%Y-%m-%d}.csv"
        output_path = EXPORT_DIR / filename
    atomic_write_csv(output_path, rows, LIGHT_COLUMNS)
    return count_in, len(rows), output_path.stat().st_size, output_path


def export_from_db(target_date: date, no_m1: bool = False,
                   output_path: Path | None = None) -> tuple[int, int, int, Path]:
    return export_from_db_range(target_date, target_date, no_m1, output_path)


def export_from_csv(input_path: Path, output_path: Path | None, no_m1: bool) -> tuple[int, int, int, Path]:
    if output_path is None:
        match = re.search(r"\d{4}-\d{2}-\d{2}", input_path.name)
        day = match.group() if match else "unknown"
        suffix = "_nom1" if no_m1 else ""
        output_path = input_path.with_name(f"live_light{suffix}_{day}.csv")
    if input_path.resolve() == output_path.resolve():
        raise ValueError("La sortie CSV doit être distincte du fichier source.")
    rows = []
    with input_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if "tf" not in (reader.fieldnames or ()):
            raise ValueError("Colonne tf absente du CSV source.")
        count_in = 0
        for row in reader:
            count_in += 1
            if not (no_m1 and (row.get("tf") or "").strip().upper() == "M1"):
                rows.append({column: row.get(column, "") for column in LIGHT_COLUMNS})
    atomic_write_csv(output_path, rows, LIGHT_COLUMNS)
    return count_in, len(rows), output_path.stat().st_size, output_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Export CSV léger V10 (23 colonnes)")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--db", action="store_true", help="Copie froide SQLite")
    source.add_argument("--csv", type=Path, help="CSV brut source")
    days = parser.add_mutually_exclusive_group()
    days.add_argument("--replay-date", type=date.fromisoformat, metavar="YYYY-MM-DD")
    days.add_argument("--replay-range", type=date.fromisoformat, nargs=2, metavar=("START", "END"))
    parser.add_argument("--no-m1", action="store_true", help="Exclut le timeframe M1")
    parser.add_argument("--out", type=Path, help="Chemin de sortie")
    args = parser.parse_args(argv)
    if args.csv and (args.replay_date or args.replay_range):
        parser.error("--replay-date et --replay-range nécessitent --db.")

    try:
        if args.csv:
            count_in, count_out, size, path = export_from_csv(args.csv, args.out, args.no_m1)
        elif args.replay_range:
            count_in, count_out, size, path = export_from_db_range(*args.replay_range, args.no_m1, args.out)
        else:
            day = args.replay_date or datetime.now(UTC).date()
            count_in, count_out, size, path = export_from_db(day, args.no_m1, args.out)
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"[ERREUR] {error}", file=sys.stderr)
        return 1
    print(f"[OK] {path} · {count_out}/{count_in} lignes · {size} octets · {len(LIGHT_COLUMNS)} colonnes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
