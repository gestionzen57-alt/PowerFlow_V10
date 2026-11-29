"""Capital guard for a USD-denominated account, with atomic paper reservations."""

from __future__ import annotations

import json
import logging
import math
import os
import tempfile
import threading
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

from filelock import FileLock

log = logging.getLogger(__name__)
R10_CONFIG = {"max_drawdown_pct": 10.0, "max_position_pct": 2.0, "max_leverage": 5.0}
DEFAULT_STATE = Path(__file__).resolve().parents[2] / "data" / "risk_shield_state.json"


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _notional(pair, size, price):
    """USD account, standard FX lots. Crosses need a separate conversion quote."""
    if pair.endswith("USD"):
        return size * 100_000 * price
    if pair.startswith("USD"):
        return size * 100_000
    raise ValueError("USD conversion quote required")


@dataclass
class Position:
    id: str
    pair: str
    direction: str
    size: float
    entry_price: float
    current_price: float
    unrealized_pnl_pips: float = 0.0
    unrealized_pnl_usd: float = 0.0
    margin_used: float = 0.0
    opened_at: str = ""
    stop_loss: float = 0.0
    take_profit: float = 0.0


@dataclass
class RiskMetrics:
    timestamp: str
    equity: float = 0.0
    balance: float = 0.0
    drawdown_pct: float = 0.0
    max_drawdown_pct: float = 0.0
    daily_pnl_pct: float = 0.0
    total_exposure_pct: float = 0.0
    leverage: float = 0.0
    margin_used_pct: float = 0.0
    free_margin_pct: float = 0.0
    open_positions: int = 0
    kill_switch_triggered: bool = False
    kill_switch_reason: str = ""
    alerts: list[str] = field(default_factory=list)


class RiskShield:
    """The lock covers reload, validation and reservation across processes."""

    def __init__(self, initial_capital=10000.0, config=None, state_path=None):
        if not _finite(initial_capital) or initial_capital <= 0:
            raise ValueError("initial_capital must be positive and finite")
        self.config = {**R10_CONFIG, **(config or {})}
        for key, maximum in R10_CONFIG.items():
            value = self.config[key]
            if not _finite(value) or not 0 < value <= maximum:
                raise ValueError(f"{key} must be positive and at most {maximum}")
        for key in ("max_daily_loss_pct", "max_concurrent_positions"):
            value = self.config.get(key)
            if value is not None and (not _finite(value) or value <= 0):
                raise ValueError(f"Invalid {key}")
        self.initial_capital = initial_capital
        self.peak_equity = self.daily_start_equity = self._equity = self._balance = initial_capital
        self.daily_start_date = datetime.now(timezone.utc).date()
        self._max_dd = 0.0
        self._positions = {}
        self._kill_switch_triggered = False
        self._kill_switch_reason = ""
        self._lock = threading.RLock()
        self._state_path = Path(state_path) if state_path else None
        self._file_lock = None
        if self._state_path:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._file_lock = FileLock(str(self._state_path) + ".lock", timeout=3)
            with self._access():
                pass

    @contextmanager
    def _access(self, *, write=False):
        with self._lock, self._file_lock or nullcontext():
            if self._state_path and self._state_path.exists():
                self._load_state()
            yield
            if write and self._state_path:
                self._save_state()

    def _load_state(self):
        data = json.loads(self._state_path.read_text(encoding="utf-8"))
        # Legacy files only carried peak and start-of-day values.
        peak = data["peak_equity"]
        daily = data["daily_start_equity"]
        equity = data.get("equity", self.initial_capital)
        balance = data.get("balance", self.initial_capital)
        max_dd = data.get("max_drawdown_pct", 0.0)
        halted = data.get("kill_switch_triggered", False)
        if (not all(_finite(v) for v in (peak, daily, equity, balance, max_dd))
                or peak <= 0 or daily <= 0 or max_dd < 0 or type(halted) is not bool):
            raise ValueError("Invalid persisted risk state")
        self.peak_equity, self.daily_start_equity = peak, daily
        self._equity, self._balance, self._max_dd = equity, balance, max_dd
        self.daily_start_date = datetime.fromisoformat(data["daily_start_date"]).date()
        self._positions = {row["id"]: Position(**row) for row in data.get("positions", [])}
        self._kill_switch_triggered = halted
        self._kill_switch_reason = data.get("kill_switch_reason", "")
        if self._drawdown() >= self.config["max_drawdown_pct"]:
            self._halt("Drawdown exceeds limit")

    def _save_state(self):
        data = {
            "peak_equity": self.peak_equity, "daily_start_equity": self.daily_start_equity,
            "daily_start_date": self.daily_start_date.isoformat(), "equity": self._equity,
            "balance": self._balance, "max_drawdown_pct": self._max_dd,
            "kill_switch_triggered": self._kill_switch_triggered,
            "kill_switch_reason": self._kill_switch_reason,
            "positions": [asdict(p) for p in self._positions.values()],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        fd, name = tempfile.mkstemp(dir=self._state_path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(name, self._state_path)
        finally:
            Path(name).unlink(missing_ok=True)

    def _drawdown(self):
        return max(0.0, 100 * (self.peak_equity - self._equity) / self.peak_equity)

    def _exposure(self):
        return sum(_notional(p.pair, p.size, p.current_price) for p in self._positions.values())

    def _halt(self, reason):
        if not self._kill_switch_triggered:
            self._kill_switch_triggered = True
            self._kill_switch_reason = reason
            log.critical("R10 HALT: %s", reason)

    def _mark_equity(self, equity):
        self._equity = equity
        self.peak_equity = max(self.peak_equity, equity)
        dd = self._drawdown()
        self._max_dd = max(self._max_dd, dd)
        if dd >= self.config["max_drawdown_pct"]:
            self._halt(f"Drawdown {dd:.2f}% >= {self.config['max_drawdown_pct']}%")
        today = datetime.now(timezone.utc).date()
        if today != self.daily_start_date and equity > 0:
            self.daily_start_date, self.daily_start_equity = today, equity
        daily_limit = self.config.get("max_daily_loss_pct")
        if daily_limit and 100 * (1 - equity / self.daily_start_equity) >= daily_limit:
            self._halt("Daily loss limit reached")
        if equity > 0 and self._exposure() / equity > self.config["max_leverage"]:
            self._halt("Aggregate leverage exceeds limit")

    def update_equity(self, equity, balance=None):
        with self._access(write=True):
            if not _finite(equity) or (balance is not None and not _finite(balance)):
                self._halt("Invalid equity or balance")
                return
            self._balance = balance if balance is not None else equity - sum(
                p.unrealized_pnl_usd for p in self._positions.values())
            self._mark_equity(equity)

    def manual_kill_switch(self, reason="Manual CEO override"):
        with self._access(write=True):
            self._halt(reason)

    def reset_kill_switch(self, ceo_confirmation=""):
        with self._access(write=True):
            if (ceo_confirmation != "CEO_CONFIRMED" or self._equity <= 0
                    or self._drawdown() >= self.config["max_drawdown_pct"]
                    or self._exposure() / self._equity > self.config["max_leverage"]):
                return False
            self._kill_switch_triggered = False
            self._kill_switch_reason = ""
            return True

    def _check_notional_pct(self, pct):
        if self._kill_switch_triggered:
            return False, f"Kill switch active: {self._kill_switch_reason}"
        if not _finite(pct) or self._equity <= 0 or pct <= 0:
            return False, "Invalid position size or equity"
        if pct > self.config["max_position_pct"]:
            return False, f"Position size {pct:.3f}% > max {self.config['max_position_pct']}%"
        limit = self.config.get("max_concurrent_positions")
        if limit is not None and len(self._positions) >= limit:
            return False, f"Max positions ({limit}) reached"
        if self._exposure() / self._equity + pct / 100 > self.config["max_leverage"]:
            return False, "Leverage limit exceeded"
        return True, "OK"

    def can_allocate_notional_pct(self, pct):
        """Pre-quote screening only. A fill requires a priced reservation."""
        with self._access():
            return self._check_notional_pct(pct)

    def _check_position(self, pair, direction, size, price, sl, tp):
        if self._kill_switch_triggered:
            return False, f"Kill switch active: {self._kill_switch_reason}"
        if (not isinstance(pair, str) or len(pair) != 6 or not pair.isalpha()
                or not isinstance(direction, str) or direction.upper() not in {"BUY", "SELL", "LONG", "SHORT"}
                or not all(_finite(v) for v in (size, price, sl, tp))
                or min(size, price) <= 0 or min(sl, tp) < 0 or self._equity <= 0):
            return False, "Invalid position or equity"
        try:
            value = _notional(pair.upper(), size, price)
        except ValueError as exc:
            return False, str(exc)
        return self._check_notional_pct(100 * value / self._equity)

    def can_open_position(self, pair, direction, size, entry_price, sl, tp):
        with self._access():
            return self._check_position(pair, direction, size, entry_price, sl, tp)

    def add_position(self, position):
        with self._access(write=True):
            if not position.id or position.id in self._positions:
                return False
            if not _finite(position.current_price) or position.current_price <= 0:
                return False
            if not _finite(position.margin_used) or position.margin_used < 0:
                return False
            if not _finite(position.unrealized_pnl_usd) or not _finite(position.unrealized_pnl_pips):
                return False
            ok, _ = self._check_position(position.pair, position.direction, position.size,
                                         position.entry_price, position.stop_loss, position.take_profit)
            if not ok:
                return False
            ok, _ = self._check_position(position.pair, position.direction, position.size,
                                         position.current_price, position.stop_loss, position.take_profit)
            if not ok:
                return False
            self._positions[position.id] = replace(position, pair=position.pair.upper(),
                                                    direction=position.direction.upper())
            return True

    def _mark_position(self, pos, price):
        if not _finite(price) or price <= 0:
            raise ValueError("Invalid mark price")
        pos.current_price = price
        change = (price - pos.entry_price) * (1 if pos.direction in {"LONG", "BUY"} else -1)
        pos.unrealized_pnl_pips = change * (100 if pos.pair.endswith("JPY") else 10000)
        pnl_quote = change * pos.size * 100_000
        pos.unrealized_pnl_usd = pnl_quote if pos.pair.endswith("USD") else pnl_quote / price

    def update_position(self, position_id, current_price):
        with self._access(write=True):
            pos = self._positions.get(position_id)
            if pos is not None:
                self._mark_position(pos, current_price)
                self._mark_equity(self._balance + sum(p.unrealized_pnl_usd for p in self._positions.values()))

    def close_position(self, position_id, exit_price, reason=""):
        with self._access(write=True):
            pos = self._positions.get(position_id)
            if pos is None:
                return None
            self._mark_position(pos, exit_price)
            self._positions.pop(position_id)
            self._balance += pos.unrealized_pnl_usd
            self._mark_equity(self._balance + sum(p.unrealized_pnl_usd for p in self._positions.values()))
            return pos

    def get_status(self):
        with self._access():
            equity = self._equity
            exposure = self._exposure()
            leverage = exposure / equity if equity > 0 else 0.0
            margin = sum(p.margin_used for p in self._positions.values())
            margin_pct = 100 * margin / equity if equity > 0 else 0.0
            dd = self._drawdown()
            alerts = []
            if dd >= self.config["max_drawdown_pct"] * 0.8:
                alerts.append(f"Drawdown approaching limit: {dd:.2f}%")
            if leverage >= self.config["max_leverage"] * 0.8:
                alerts.append(f"Leverage approaching limit: {leverage:.2f}x")
            return RiskMetrics(
                timestamp=datetime.now(timezone.utc).isoformat(), equity=equity, balance=self._balance,
                drawdown_pct=dd, max_drawdown_pct=self._max_dd,
                daily_pnl_pct=100 * (equity / self.daily_start_equity - 1),
                total_exposure_pct=leverage * 100, leverage=leverage,
                margin_used_pct=margin_pct, free_margin_pct=100 - margin_pct,
                open_positions=len(self._positions), kill_switch_triggered=self._kill_switch_triggered,
                kill_switch_reason=self._kill_switch_reason, alerts=alerts)

    def get_positions(self):
        with self._access():
            return [replace(p) for p in self._positions.values()]

    def set_initial_capital(self, capital):
        if not _finite(capital) or capital <= 0:
            raise ValueError("capital must be positive and finite")
        with self._access(write=True):
            cash_change = capital - self.initial_capital
            self.initial_capital = capital
            self._balance += cash_change
            self.peak_equity = max(1e-8, self.peak_equity + cash_change)
            self.daily_start_equity = max(1e-8, self.daily_start_equity + cash_change)
            self._mark_equity(self._equity + cash_change)


def create_risk_shield(initial_capital=10000.0, config=None, state_path=None):
    path = state_path if state_path is not None else os.getenv("V10_RISK_STATE", str(DEFAULT_STATE))
    return RiskShield(initial_capital, config, path)

