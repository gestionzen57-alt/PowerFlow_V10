"""Causal GBPUSD price levels, indexed by bar close in UTC."""
from bisect import bisect_right

PIP = 0.0001
CLEARANCE_PIPS = 10.0


class HTFWalls:
    def __init__(self, bars_by_tf=None, *, bounded=False):
        self.bars = {tf: [] for tf in ("w1", "d1", "h4", "m5", "m1")}
        self.ends = {tf: [] for tf in self.bars}
        self.session_ranges = {tf: [] for tf in ("m5", "m1")}
        self.bounded = bounded
        for tf in self.bars:
            for bar in (bars_by_tf or {}).get(tf, ()):
                self.append(tf, bar)

    def append(self, tf, bar):
        if tf not in self.bars or bar.get("high") is None or bar.get("low") is None:
            return
        ends = self.ends[tf]
        end = bar["bar_end_ts"]
        if ends and end <= ends[-1]:
            return
        ends.append(end)
        self.bars[tf].append(bar)
        if tf in self.session_ranges:
            ranges = self.session_ranges[tf]
            day = end // 86400
            high, low = bar["high"], bar["low"]
            if ranges and ranges[-1][0] == day:
                _, earlier_high, earlier_low = ranges[-1]
                high = max(high, earlier_high) if earlier_high is not None else high
                low = min(low, earlier_low) if earlier_low is not None else low
            if bar["ts_utc"] // 86400 != day:
                high = low = None
            ranges.append((day, high, low))
        if self.bounded:
            limit = {"w1": 60, "d1": 100, "h4": 180, "m5": 1000, "m1": 3000}[tf]
            if len(ends) >= 2 * limit:
                del ends[:limit]
                del self.bars[tf][:limit]
                if tf in self.session_ranges:
                    del self.session_ranges[tf][:limit]

    def _closed(self, tf, stamp, lower=None):
        ends = self.ends[tf]
        stop = bisect_right(ends, stamp)
        if lower is None:
            return self.bars[tf][max(0, stop - 1):stop]
        return self.bars[tf][bisect_right(ends, lower):stop]

    @staticmethod
    def _range(levels, name, bars):
        if bars:
            levels[name + "_high"] = max(bar["high"] for bar in bars)
            levels[name + "_low"] = min(bar["low"] for bar in bars)

    def at(self, ts_utc, price, direction=0):
        levels = {}
        self._range(levels, "prev_w1", self._closed("w1", ts_utc))
        self._range(levels, "prev_d1", self._closed("d1", ts_utc))
        h4 = self._closed("h4", ts_utc, ts_utc - 5 * 86400)
        self._range(levels, "h4_5d", h4)
        session = []
        for tf, ranges in self.session_ranges.items():
            index = bisect_right(self.ends[tf], ts_utc) - 1
            if index >= 0:
                day, high, low = ranges[index]
                if day == ts_utc // 86400 and high is not None:
                    session.append({"high": high, "low": low})
        self._range(levels, "session", session)

        for prefix in ("h4_5d", "prev_w1", "prev_d1"):
            high, low = levels.get(prefix + "_high"), levels.get(prefix + "_low")
            if high is not None and high > low:
                levels["fibo_618_down"] = high - 0.618 * (high - low)
                levels["fibo_618_up"] = low + 0.618 * (high - low)
                levels["fibo_source"] = prefix
                break
        walls = {name: value for name, value in levels.items()
                 if name.startswith(("prev_", "h4_5d_"))}
        distances = {name: round((value - price) / PIP, 8) for name, value in walls.items()}
        up = min((d for d in distances.values() if d >= 0), default=None)
        down = min((-d for d in distances.values() if d <= 0), default=None)
        nearest = min(distances, key=lambda name: abs(distances[name]), default=None)
        distance = abs(distances[nearest]) if nearest is not None else None
        return dict(levels, dist_mur_up_pips=up, dist_mur_down_pips=down,
                    dist_mur_in_dir_pips=up if direction > 0 else down if direction < 0 else None,
                    dist_mur_min_pips=distance, dist_mur_pips=distance, nearest_wall_name=nearest,
                    wall_clearance_ok=distance is not None and distance >= CLEARANCE_PIPS)


def near_price_levels(wall, candle, tolerance, direction=0):
    """Rank structural and Fibonacci levels by their distance to the relevant wick."""
    keys = ("low",) if direction > 0 else ("high",) if direction < 0 else ("high", "low")
    extremes = [candle[key] for key in keys if candle.get(key) is not None]
    if not extremes:
        return []
    distances = [(min(abs(level - price) for price in extremes) / PIP, name, level)
                 for name, level in wall.items()
                 if name.startswith(("prev_", "h4_5d_")) or name in ("fibo_618_down", "fibo_618_up")]
    return sorted(item for item in distances if round(item[0], 8) <= tolerance)
