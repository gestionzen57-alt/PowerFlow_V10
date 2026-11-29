"""Durable paper hypotheses and cost-adjusted outcomes on confirmed closes."""
from __future__ import annotations

import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path

PERIOD_SECONDS = {
    "M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600,
    "H4": 14400, "D1": 86400, "W1": 604800,
}
PAPER_SCHEMA = """
CREATE TABLE IF NOT EXISTS paper_watermarks (
    pair TEXT, timeframe TEXT, strategy TEXT, bar_time INTEGER NOT NULL,
    PRIMARY KEY(pair,timeframe,strategy)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS paper_hypotheses (
    pair TEXT NOT NULL, timeframe TEXT NOT NULL, strategy TEXT NOT NULL,
    bar_time INTEGER NOT NULL, due_time INTEGER NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('BUY','SELL')), entry_close REAL NOT NULL,
    expected_outcome TEXT NOT NULL, cost_pips REAL NOT NULL,
    context TEXT NOT NULL, params TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','closed','missing_bar')),
    exit_close REAL, gross_pips REAL, net_pips REAL,
    PRIMARY KEY(pair,timeframe,strategy,bar_time)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS paper_due ON paper_hypotheses(pair,timeframe,strategy,due_time)
    WHERE status='pending';
CREATE TABLE IF NOT EXISTS paper_posteriors (
    pair TEXT, timeframe TEXT, strategy TEXT,
    wins INTEGER NOT NULL DEFAULT 0, losses INTEGER NOT NULL DEFAULT 0,
    net_pips REAL NOT NULL DEFAULT 0,
    PRIMARY KEY(pair,timeframe,strategy)
) WITHOUT ROWID;
"""


class PaperLearningLedger:
    """A close-price mark with an explicit round-trip cost. No order submission."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(PAPER_SCHEMA)

    def on_closed_bar(
        self, *, pair: str, timeframe: str, bar_time: int, close: float,
        action: str, strategy: str, context: dict, params: dict, cost_pips: float,
        horizon_bars: int = 1,
    ) -> dict:
        """Resolve due marks first, then record a directional hypothesis, atomically.

        bar_time is the UTC epoch of the candle open for *all* calls. Late data or
        retries never change a settled outcome. Missing exit marks are censored.
        A flat net result counts as a non-win in the Beta(1,1) success model.
        """
        if (timeframe not in PERIOD_SECONDS or action not in {"WAIT", "BUY", "SELL"}
                or not isinstance(bar_time, int) or isinstance(bar_time, bool) or bar_time <= 0
                or not isinstance(horizon_bars, int) or isinstance(horizon_bars, bool)
                or horizon_bars < 1 or not strategy or len(pair) != 6 or not pair.isalpha()
                or not math.isfinite(close) or close <= 0
                or not math.isfinite(cost_pips) or cost_pips < 0):
            raise ValueError("Invalid paper bar, horizon, action or round-trip cost")
        key = (pair.upper(), timeframe, strategy)
        pip_factor = 100 if key[0].endswith("JPY") else 10000
        due_time = bar_time + horizon_bars * PERIOD_SECONDS[timeframe]
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute(
                "SELECT bar_time FROM paper_watermarks WHERE (pair,timeframe,strategy)=(?,?,?)",
                key,
            ).fetchone()
            if prior is not None and bar_time <= prior[0]:
                return {"status": "replayed_or_late", "opened": False, "resolved": 0}
            expired = db.execute(
                "UPDATE paper_hypotheses SET status='missing_bar' "
                "WHERE (pair,timeframe,strategy)=(?,?,?) AND status='pending' AND due_time<?",
                (*key, bar_time),
            ).rowcount
            due = db.execute(
                "SELECT bar_time,action,entry_close,cost_pips FROM paper_hypotheses "
                "WHERE (pair,timeframe,strategy)=(?,?,?) AND status='pending' AND due_time=? "
                "ORDER BY bar_time",
                (*key, bar_time),
            ).fetchall()
            for entry_time, side, entry, cost in due:
                gross = round((close - entry) * pip_factor * (1 if side == "BUY" else -1), 8)
                net = round(gross - cost, 8)
                db.execute(
                    "UPDATE paper_hypotheses SET status='closed',exit_close=?,gross_pips=?,net_pips=? "
                    "WHERE (pair,timeframe,strategy,bar_time)=(?,?,?,?)",
                    (close, gross, net, *key, entry_time),
                )
                db.execute(
                    "INSERT INTO paper_posteriors VALUES (?,?,?,?,?,?) "
                    "ON CONFLICT(pair,timeframe,strategy) DO UPDATE SET wins=wins+excluded.wins,"
                    "losses=losses+excluded.losses,net_pips=net_pips+excluded.net_pips",
                    (*key, int(net > 0), int(net <= 0), net),
                )
            if action != "WAIT":
                context_json = json.dumps(context, sort_keys=True, allow_nan=False)
                params_json = json.dumps(params, sort_keys=True, allow_nan=False)
                db.execute(
                    "INSERT INTO paper_hypotheses "
                    "(pair,timeframe,strategy,bar_time,due_time,action,entry_close,"
                    "expected_outcome,cost_pips,context,params,status) "
                    "VALUES (?,?,?,?,?,?,?,'net_pips>0',?,?,?,'pending')",
                    (*key, bar_time, due_time, action, close, cost_pips, context_json, params_json),
                )
            db.execute(
                "INSERT INTO paper_watermarks VALUES (?,?,?,?) ON CONFLICT(pair,timeframe,strategy) "
                "DO UPDATE SET bar_time=excluded.bar_time",
                (*key, bar_time),
            )
            wins, losses, total_pips = db.execute(
                "SELECT wins,losses,net_pips FROM paper_posteriors "
                "WHERE (pair,timeframe,strategy)=(?,?,?)", key,
            ).fetchone() or (0, 0, 0.0)
            return {
                "status": "accepted", "opened": action != "WAIT", "resolved": len(due),
                "missing_bar": expired, "alpha": 1 + wins, "beta": 1 + losses,
                "net_pips": total_pips,
            }
