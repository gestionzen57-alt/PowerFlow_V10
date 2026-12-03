"""Balises GBPUSD sur clôtures UTC, en observation seule."""

from bisect import bisect_right
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from math import floor, fsum, log, sqrt
from statistics import mean, median, pstdev

from core.v10.v10_db_lens import TF_SECONDS
from core.v10.v10_htf_walls import PIP
from core.v10.v10_cortex_observer import LONDON, NEW_YORK, _market_time
from scripts import v10_news_ledger as news
from scripts.v10_rotation_rangs import compact_rotation, m5_alert_eligible, m5_session

UTC = timezone.utc
DUO = ("gbp", "usd")
BLOCKS = (("gbp", "eur", "nzd", "aud"), ("usd", "jpy", "cad", "chf"))
RADAR_TFS = ("h4", "h1", "m30", "m15", "m5", "m1")
CONTEXT_TFS = ("w1", "d1", *RADAR_TFS)
COOLDOWNS = {"h1": 60, "m30": 60, "m15": 30, "m5": 15, "m1": 10}
DEFAULT_DAILY_CAP = 16
DAILY_GROUPS = {"h1": "ambient", "m30": "ambient", "m1": "m1"}
DAILY_GROUP_CAPS = {"ambient": 4, "m1": 6}
M1_VOLUME_START = int(datetime(2026, 11, 27, tzinfo=UTC).timestamp())
NY_RESERVE = 6


def utc(stamp):
    return datetime.fromtimestamp(stamp, UTC)


def sign(value):
    return (value > 0) - (value < 0)


def sg(values):
    """Dérivées par barre au bord droit de 7 observations consécutives."""
    if len(values) != 7:
        raise ValueError("Savitzky-Golay requiert sept valeurs")
    return (fsum(v * k for v, k in zip(values, (7, -2, -7, -8, -5, 2, 13))) / 28,
            fsum(v * k for v, k in zip(values, (5, 0, -3, -4, -3, 0, 5))) / 42)


def cohesion(velocities):
    signs = Counter(sign(value) for value in velocities)
    return (max(signs[1], signs[-1]) / len(velocities),
            abs(mean(velocities)) / max(pstdev(velocities), 1e-6))


def dominance(gbp, usd):
    total = abs(gbp) + abs(usd)
    return (abs(gbp) - abs(usd)) / total if total else 0


def session_anchor(now, name, hour):
    local = _market_time(now, name)
    midday = datetime.combine(local.date(), time(12), UTC)
    return _market_time(midday, name).replace(hour=hour, minute=0).astimezone(UTC)


def anchored_vwaps(bars, now):
    now = now.astimezone(UTC)
    anchors = {"vwap_ldn": session_anchor(now, "Europe/London", 8),
               "vwap_ny": session_anchor(now, "America/New_York", 8),
               "vwap_day": now.replace(hour=0, minute=0, second=0, microsecond=0)}
    priced = [(bar["ts_utc"], (bar["high"] + bar["low"] + bar["close"]) / 3, bar["tick_volume"])
              for bar in bars if bar["bar_end_ts"] <= now.timestamp() and valid_ohlcv(bar)]
    result = {}
    for key, anchor in anchors.items():
        result[f"{key}_anchor_utc"] = anchor.isoformat()
        window = [(price, vol) for stamp, price, vol in priced if stamp >= anchor.timestamp()
                  and (key != "vwap_day" or not in_rollover(utc(stamp)))]
        total = fsum(vol for _, vol in window)
        # Six complete M5 bars are the thirty-minute warm-up.
        result[key] = fsum(price * vol for price, vol in window) / total if len(window) >= 6 else None
    return result


def in_rollover(now):
    return time(16) <= _market_time(now, NEW_YORK).time() < time(18)


@lru_cache(maxsize=8)
def daily_windows(day):
    return tuple(news.fixed_windows(datetime.combine(day, time(), UTC)))


def hygiene(now, events):
    for title, start, end in daily_windows(now.date()):
        if start <= now < end:
            return title
    london = _market_time(now, LONDON)
    new_york = _market_time(now, NEW_YORK)
    if london.weekday() >= 5 or london.time() < time(7) or new_york.time() >= time(16):
        return "HORS_SESSION_ACTIVE"
    if any(news.is_immediate(now, event) for event in events):
        return "NEWS_TIER_1"
    return None


def valid_ohlcv(bar):
    return (bar.get("high") is not None and bar.get("low") is not None
            and bar["high"] >= bar["low"] and (bar.get("tick_volume") or 0) > 0)


def sir(bar):
    return (bar["high"] - bar["low"]) / sqrt(bar["tick_volume"]) if valid_ohlcv(bar) else None


def regime(volz, sir_rel):
    if volz is None or sir_rel is None:
        return None
    if sir_rel > 1.55 and volz <= 0.5:
        return "VIDE_DE_CARNET"
    if volz >= 1.2 and sir_rel <= 0.70:
        return "ABSORPTION_FORTE" if sir_rel <= 0.55 else "ABSORPTION"
    if volz >= 1.5 and sir_rel >= 1.25:
        return "REJET_FORT"
    if volz >= 1.0 and sir_rel >= 0.85:
        return "IMPULSION_REJET"
    return None


def effort(bars):
    """Compare la dernière barre aux clôtures antérieures hors rollover."""
    if not bars or in_rollover(utc(bars[-1]["ts_utc"])):
        return {"volz": None, "sir_rel": None, "regime": None}
    current = bars[-1]
    history = [(opened.hour, bar) for bar in bars[:-1]
               if not in_rollover(opened := utc(bar["ts_utc"]))]
    recent = [bar for _, bar in history[-20:]]
    volumes = [bar.get("tick_volume") for bar in recent]
    current_volume = current.get("tick_volume")
    volz = None
    if current_volume is not None and len(volumes) == 20 and all(vol is not None for vol in volumes):
        spread = pstdev(volumes)
        if spread:
            volz = (current_volume - mean(volumes)) / spread
    hour = utc(current["ts_utc"]).hour
    baseline = [value for opened_hour, bar in history if opened_hour == hour
                if (value := sir(bar)) is not None]
    if len(baseline) < 5:
        baseline = [value for bar in recent if (value := sir(bar)) is not None]
    reference = median(baseline) if baseline else None
    value = sir(current)
    ratio = value / reference if reference and value is not None else None
    return {"volz": volz, "sir_rel": ratio, "regime": regime(volz, ratio)}


def poc_m1(bars, now):
    now = now.astimezone(UTC)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    bins = Counter()
    samples = 0
    for bar in bars:
        if max(day, M1_VOLUME_START) <= bar["ts_utc"] and bar["bar_end_ts"] <= now.timestamp():
            if (bar.get("tick_volume") or 0) > 0 and bar.get("close"):
                samples += 1
                volume = bar["tick_volume"]
                bins[floor(round(bar["close"] / PIP, 10) + 0.5)] += volume
    if samples < 60:
        return None
    return max(bins, key=lambda bucket: (bins[bucket], -bucket)) * PIP


def consecutive(bars, tf, count):
    tail = bars[-count:]
    if len(tail) == count and all(
        newer["bar_end_ts"] - older["bar_end_ts"] == TF_SECONDS[tf]
        for older, newer in zip(tail, tail[1:])
    ):
        return tail
    return []


def derivatives(bars, tf, currencies):
    tail = consecutive(bars, tf, 7)
    return {currency: sg([bar["forces"][currency] for bar in tail]) for currency in currencies
            if tail and all(currency in bar["forces"] for bar in tail)}


def gap(bar):
    forces = bar.get("forces", {})
    if all(currency in forces for currency in DUO):
        return forces["gbp"] - forces["usd"]
    return None


def gap_slope(bars, tf):
    tail = consecutive(bars, tf, 2)
    if not tail:
        return None
    before, after = map(gap, tail)
    return sign(after - before) if before is not None and after is not None else None


def extreme(value, low, high):
    return 1 if value >= high else -1 if value <= low else 0


def force_logit(value):
    value = min(99.5, max(.5, value))
    return log(value / (100 - value))


def parallel_diagnostic(bars):
    tail = consecutive(bars, "m15", 4)
    if not tail or any(any(c not in bar["forces"] for c in DUO) for bar in tail):
        return None
    g, u = ([bar["forces"][c] for bar in tail] for c in DUO)
    dg, du = g[-1] - g[0], u[-1] - u[0]
    if not all(sign(b - a) == sign(dg) != 0 for a, b in zip(g, g[1:])):
        return None
    if not all(sign(b - a) == sign(du) == sign(dg) for a, b in zip(u, u[1:])):
        return None
    widening = abs(g[-1] - u[-1]) - abs(g[0] - u[0])
    if dg < 0 and du < 0 and widening >= 4:
        return "CHUTE_DIFF"
    if widening <= 2 and abs(dg - du) <= 4:
        return "CONGESTION_PARALLELE"
    return None


def staircase(bars, tf):
    tail = consecutive(bars, tf, 4)
    if not tail:
        return {}
    result = {}
    for currency in DUO:
        values = [bar["forces"].get(currency) for bar in tail]
        if None in values:
            continue
        step = sign(values[-1] - values[0])
        if step and all(sign(b - a) == step for a, b in zip(values, values[1:])):
            ranks = [sorted(bar["forces"], key=bar["forces"].get).index(currency) + 1
                     for bar in tail if len(bar["forces"]) == 8]
            if (extreme(values[0], 25, 75) and -extreme(values[0], 25, 75) == step
                    or len(ranks) == 4 and abs(ranks[-1] - ranks[0]) >= 3):
                result[currency.upper()] = values
    return result


def double_hump(bars):
    tail = consecutive(bars, "m5", 5)
    if not tail:
        return {}
    result = {}
    for currency in DUO:
        values = [bar["forces"].get(currency) for bar in tail]
        if None not in values and values[1] > 70 and values[3] > 70 and values[3] < values[1] \
                and values[0] < values[1] > values[2] < values[3] > values[4]:
            result[currency.upper()] = [values[1], values[3]]
    return result


def cycle_d1(bars):
    if not bars or not bars[-1].get("forces"):
        return []
    current = bars[-1]["forces"]
    tags = []
    if sum(40 <= value <= 60 for value in current.values()) >= 3:
        tags.append("TRANSITION_50")
    if current.get("usd") is not None and len(bars) >= 3 and all(
            abs(bar["forces"].get("usd", 0) - current["usd"]) <= 2 for bar in bars[-3:]):
        tags.append("STAGNATION_USD")
    if len(bars) >= 2 and gap(bars[-2]) is not None and sign(gap(bars[-2])) != sign(gap(bars[-1])):
        tags.append("CROISEMENT_D1")
    if any(extreme(value, 20, 80) for value in current.values()):
        tags.append("EXTREME_D1")
    return tags


def horizon_readings(cut):
    """Lecture causale, toujours dans le TF d'origine de chaque force."""
    readings = {}
    for tf in CONTEXT_TFS:
        series = cut[tf]
        if not series:
            readings[tf.upper()] = {}
            continue
        bar = series[-1]
        forces = bar.get("forces_observation", bar.get("forces", {}))
        valid = {key: value for key, value in forces.items() if isinstance(value, (int, float))}
        ordered = sorted(valid, key=valid.get, reverse=True)
        previous = series[-2] if len(series) >= 2 else None
        previous_forces = previous.get("forces_observation", previous.get("forces", {})) if previous else {}
        logit_gap = None
        if all(key in valid and key in previous_forces for key in DUO):
            logit_gap = (force_logit(valid["gbp"]) - force_logit(valid["usd"])
                         - force_logit(previous_forces["gbp"]) + force_logit(previous_forces["usd"]))
        item = {"gbp": valid.get("gbp"), "usd": valid.get("usd"), "eur": valid.get("eur"),
                "gap_gu": valid.get("gbp") - valid.get("usd") if all(key in valid for key in DUO) else None,
                "top2": [key.upper() for key in ordered[:2]],
                "bot2": [key.upper() for key in ordered[-2:]],
                "dlogit_gu": logit_gap}
        if tf == "w1":
            item["warmup"] = "W1_WARMUP_LT_600" if bar.get("warmup_ok_observation") == 0 else "W1_OBSERVATION"
            if previous:
                item["closed_price_trend"] = sign(bar["close"] - previous["close"])
        elif tf == "d1":
            item["cycle"] = cycle_d1(series)
        elif tf == "h4":
            item["escalier_htf"] = staircase(series, "h4")
            item["ciseau_panier"] = ([ordered[0].upper(), ordered[-1].upper()] if len(ordered) == 8 else [])
        elif tf == "h1":
            item["glu_h1"] = abs(item["gap_gu"]) <= 5 if item["gap_gu"] is not None else None
            item["bloc_eu"] = (("UNI" if sign(valid["eur"] - valid["usd"]) ==
                               sign(valid["gbp"] - valid["usd"]) else "FRACTURE")
                               if all(key in valid for key in ("eur", "gbp", "usd")) else None)
            item["isolement_pole"] = (ordered[0].upper() if len(ordered) == 8 and
                                     valid[ordered[0]] - valid[ordered[1]] >= 12 else
                                     ordered[-1].upper() if len(ordered) == 8 and
                                     valid[ordered[-2]] - valid[ordered[-1]] >= 12 else None)
        elif tf == "m30":
            h4 = cut["h4"][-1].get("forces", {}) if cut["h4"] else {}
            h4_gap = h4.get("gbp", 0) - h4.get("usd", 0) if all(key in h4 for key in DUO) else None
            if item["gap_gu"] is not None and h4_gap is not None:
                aligned = sign(item["gap_gu"]) == sign(h4_gap)
                item["cascade"] = ("AMORCE" if not aligned else
                                   "SATURATION" if abs(item["gap_gu"]) >= 25 else "RELAIS")
            item["extreme_m30"] = {key.upper(): value for key, value in valid.items()
                                   if extreme(value, 28, 72)}
        elif tf == "m15":
            item["parallel"] = parallel_diagnostic(series)
        elif tf == "m5":
            item["escalier_m5"] = staircase(series, "m5")
            item["double_bosse"] = double_hump(series)
        readings[tf.upper()] = item
    return readings


def curve_line(tf, series):
    """Trois clôtures du seul TF demandé ; aucune valeur panier sur M5/M1."""
    tf = tf.upper()
    if tf == "W1" and series and series[-1].get("warmup_ok_observation") == 0:
        return "W1  ⚠️ chauffe (<600) · hors lecture"
    points = [bar.get("forces_observation", bar.get("forces", {})) for bar in series[-3:]]
    points = [p for p in points if all(isinstance(p.get(c), (int, float)) for c in DUO)]
    if not points or (len(points) < 3 and tf != "D1"):
        return f"{tf}  — · 3 clôtures indisponibles"
    g = [p["gbp"] for p in points]
    u = [p["usd"] for p in points]
    gap_float = g[-1] - u[-1]
    gap = round(g[-1]) - round(u[-1])  # B#6: affichage arrondi pour cohérence ±1
    previous_float = g[-2] - u[-2] if len(g) >= 2 else gap_float
    previous = round(g[-2]) - round(u[-2]) if len(g) >= 2 else gap
    slope_g = sign(round(g[-1]) - round(g[-2])) if len(g) >= 2 else 0
    slope_u = sign(round(u[-1]) - round(u[-2])) if len(u) >= 2 else 0
    arrow = {1: "↗", -1: "↘", 0: "→"}
    def mark(value):
        return "⚡" if value > 70 or value < 30 else (
            "🔸" if 65 <= value <= 70 or 30 <= value <= 35 else "")
    if len(g) < 2:
        label = "1 clôture disponible"
    elif sign(previous_float) != sign(gap_float) and previous_float and gap_float:
        label = "croisé 0b"
    elif slope_g and slope_u and slope_g != slope_u and abs(gap_float) < abs(previous_float) - 2:
        label = "pincement"
    elif (g[-2] >= 70 and slope_g < 0) or (g[-2] <= 30 and slope_g > 0) or (
            u[-2] >= 70 and slope_u < 0) or (u[-2] <= 30 and slope_u > 0):
        label = "pliure"
    elif slope_g and slope_u and slope_g != slope_u:
        label = "ciseau"
    elif slope_g and slope_g == slope_u:
        label = "parallèle"
    else:
        label = "respire"
    badge = "🟢" if gap_float > 0 else "🔴" if gap_float < 0 else "⚪"
    def path(values):
        return "→".join(str(round(value)) for value in values)
    return (f"{tf} {badge} {gap:+.0f} · G {path(g)}{arrow[slope_g] if len(g) >= 2 else ''}{mark(g[-1])} · "
            f"U {path(u)}{arrow[slope_u] if len(u) >= 2 else ''}{mark(u[-1])} · {label}")


def cross_side(bars, tf, right):
    """Le dernier signe non nul traverse la ligne, égalité comprise."""
    current = bars[-1]
    left = current["forces"].get("gbp")
    other = current["forces"].get(right) if right != "jpy" else current.get("radar_jpy")
    if left is None or other is None or not (side := sign(left - other)):
        return 0
    expected = current["bar_end_ts"] - TF_SECONDS[tf]
    for previous in reversed(bars[:-1]):
        left = previous["forces"].get("gbp")
        other = previous["forces"].get(right) if right != "jpy" else previous.get("radar_jpy")
        if previous["bar_end_ts"] != expected or left is None or other is None:
            break
        if prior := sign(left - other):
            return side if prior != side else 0
        expected -= TF_SECONDS[tf]
    return 0


def repulsion(bars, tf, width, gain, channel, steps):
    """Écartement depuis un pincement, sur un couloir de signe constant."""
    for step in range(1, steps + 1):
        tail = consecutive(bars, tf, channel + step)
        values = [gap(bar) for bar in tail]
        if not values or None in values:
            continue
        narrow = values[-1 - step]
        if not (0 < abs(narrow) <= width and all(sign(value) == sign(narrow) for value in values)):
            continue
        if abs(values[-1]) - abs(narrow) >= gain and all(
            0 <= abs(value) - abs(narrow) < gain for value in values[-step:-1]
        ):
            return True
    return False


def incurvations(bars, deriv, previous_deriv):
    tail = consecutive(bars, "m15", 4)
    if not tail or any(not bar["forces"] for bar in tail):
        return []
    previous, current = (bar["forces"] for bar in tail[-2:])
    details = []
    for currency in DUO:
        if currency not in previous or currency not in current:
            continue
        edge = next((side for bar in reversed(tail[:-1]) if currency in bar["forces"]
                     if (side := extreme(bar["forces"][currency], 25, 75))), 0)
        if not edge:
            continue
        delta = current[currency] - previous[currency]
        v, a = deriv.get(currency, (0, 0))
        prior_v, _ = previous_deriv.get(currency, (0, 0))
        turns = edge * prior_v > 0 and edge * v <= 0 and edge * a < 0 and edge * delta < 0
        if -edge * delta < 2.5 and not turns:
            continue
        antagonist = (min if edge > 0 else max)(previous, key=previous.get)
        if antagonist != currency and antagonist in current and edge * (current[antagonist] - previous[antagonist]) >= 2.5:
            details.append({"currency": currency, "antagonist": antagonist,
                            "changes": {key: [previous[key], current[key]] for key in (currency, antagonist)}})
    return details


class Radar:
    """État de veille, avec une seule horloge UTC et une durée par timeframe."""

    observe_only = True

    def __init__(self, daily_cap=DEFAULT_DAILY_CAP):
        if daily_cap < 1:
            raise ValueError("Le plafond journalier doit être positif")
        self.daily_cap = daily_cap
        self.armed_until = None
        self.armed_at = None
        self.armed_side = None
        self.glu = None
        self.coalitions = {}
        self.last_type = {}
        self.last_m1 = None
        self.last_m15 = None
        self.counts = Counter()
        self.group_counts = Counter()
        self.m15_context = set()

    def disarm(self):
        self.armed_until = None
        self.armed_at = None
        self.armed_side = None

    def has_budget(self, tf, day, stamp=None):
        if self.counts[day] >= self.daily_cap:
            return False
        if stamp is not None and utc(stamp).hour < 12 and self.daily_cap >= NY_RESERVE:
            if self.group_counts[day, "before_ny"] >= self.daily_cap - NY_RESERVE:
                return False
        if stamp is not None and utc(stamp).hour < 14 and self.daily_cap >= NY_RESERVE:
            if self.group_counts[day, "before_late"] >= self.daily_cap - 3:
                return False
        group = DAILY_GROUPS.get(tf)
        if group is None:
            return True
        # Réserver la moitié du plafond journalier aux M15/M5.
        used = sum(self.group_counts[day, key] for key in DAILY_GROUP_CAPS)
        return (self.group_counts[day, group] < DAILY_GROUP_CAPS[group]
                and used < (self.daily_cap + 1) // 2)

    def remember(self, record):
        at = datetime.fromisoformat(record["at_utc"])
        tf = record["tf"].lower()
        types = record["types"]
        until = record["armed_until_utc"]
        wake = datetime.fromisoformat(until) if until is not None else None
        if (at.utcoffset() is None or (wake is not None and wake.utcoffset() is None)
                or tf not in COOLDOWNS or not isinstance(types, list) or not types
                or not all(isinstance(kind, str) and kind for kind in types)):
            raise ValueError("Balise Radar invalide")
        stamp = int(at.timestamp())
        armed_until = int(wake.timestamp()) if wake is not None else None
        day = utc(stamp).date()
        self.counts[day] += 1
        if at.hour < 12:
            self.group_counts[day, "before_ny"] += 1
        if at.hour < 14:
            self.group_counts[day, "before_late"] += 1
        if group := DAILY_GROUPS.get(tf):
            self.group_counts[day, group] += 1
        for kind in types:
            self.last_type[tf, kind] = stamp
        if tf == "m1":
            self.last_m1 = stamp
        if tf == "m15":
            self.last_m15 = stamp
        if armed_until is None:
            self.disarm()
        elif tf in {"m15", "m5"} and armed_until == stamp + 35 * 60:
            side = record.get("armed_side")
            if side not in (-1, 1):
                self.disarm()
            else:
                self.armed_at = stamp
                self.armed_side = side
                self.armed_until = armed_until

    def ambient(self, tf, bars, deriv):
        previous, current = bars[-2:]
        reasons = {}
        if tf == "h1":
            spread = abs(gap(current))
            if self.glu is None:
                self.glu = abs(gap(previous)) <= 5
            new = spread <= 5 or (self.glu and spread < 6.5)
            if new != self.glu:
                reasons["GLU_H1"] = {"active": new, "gap": spread}
            self.glu = new
            return reasons

        prior_sg = derivatives(bars[:-1], tf, DUO)
        for currency in DUO:
            before, after = previous["forces"][currency], current["forces"][currency]
            prior, edge = extreme(before, 28, 72), extreme(after, 28, 72)
            if prior != edge:
                reasons.setdefault("EXTREME_M30", {})[currency] = [prior, edge]
            v, a = deriv.get(currency, (0, 0))
            pv, pa = prior_sg.get(currency, (0, 0))
            active_edge = prior or edge
            if (active_edge * pv > 0 and active_edge * a < 0
                    and (active_edge * v <= 0 or (edge == active_edge and active_edge * pa >= 0))):
                reasons.setdefault("PLIURE_M30", {})[currency] = [before, after]
        return reasons

    def m15(self, bars, deriv):
        reasons = {}
        mirrors = incurvations(bars, deriv, derivatives(bars[:-1], "m15", DUO))
        if mirrors:
            reasons["INCURVATION"] = mirrors
        metrics = {}
        for block in BLOCKS:
            name = "/".join(block).upper()
            if any(currency not in deriv for currency in block):
                self.coalitions.pop(name, None)
                continue
            velocities = [deriv[currency][0] for currency in block]
            sci, sdr = cohesion(velocities)
            metrics[name] = (sci, sdr)
            side = sign(fsum(velocities))  # B#11: fsum pour hygiène flottants
            prior = self.coalitions.get(name, 0)
            if sci >= .75 and sdr >= 1.5 and side != prior:
                reasons.setdefault("COALITION", {})[name] = {"sci": sci, "sdr": sdr}
                self.coalitions[name] = side
            elif sci < .75 or sdr < 1.2 or side != prior:
                self.coalitions.pop(name, None)
        if repulsion(bars, "m15", 7, 5, 8, 1):
            reasons["PINCEMENT_REPULSION"] = {"gap": [gap(bar) for bar in bars[-2:]]}
        diagnostic = parallel_diagnostic(bars)
        self.m15_context = {diagnostic} if diagnostic else set()
        # La congestion est un contexte, jamais un déclencheur autonome.
        for currency in DUO:
            tail = consecutive(bars, "m15", 2)
            if len(tail) == 2:
                before, after = (bar["forces"].get(currency) for bar in tail)
                if before is not None and after is not None and (before > 80 or before < 20):
                    delta = force_logit(after) - force_logit(before)
                    tag = "WALL_WALK" if sign(delta) == sign(before - 50) else "ESSOUFFLEMENT"
                    self.m15_context.add(tag)
        return reasons, metrics

    def m5(self, bars, metrics):
        if self.glu is True:
            return {}
        reasons = {}
        steps = staircase(bars, "m5")
        if peaks := double_hump(bars):
            reasons["DOUBLE_BOSSE_DEGRESSIVE"] = peaks
        if side := cross_side(bars, "m5", "usd"):
            stamp = bars[-1]["bar_end_ts"]
            duration = TF_SECONDS["m5"]
            window = [bar for bar in bars[-6:] if stamp - bar["bar_end_ts"] < 6 * duration]
            pairs = [(before["forces"], after["forces"]) for before, after in zip(window, window[1:])
                     if after["bar_end_ts"] - before["bar_end_ts"] == duration]
            departures = [currency.upper() for currency in DUO
                          if any(currency in before and currency in after
                                 and extreme(before[currency], 25, 75)
                                 and not extreme(after[currency], 25, 75)
                                 for before, after in pairs)]
            grouped = cross_side(bars, "m5", "jpy") == side
            recent_m15 = self.last_m15 is not None and 0 <= stamp - self.last_m15 <= 45 * 60
            if grouped or departures or recent_m15:
                reasons["BASCULE_DUO"] = {"gap": [gap(bar) for bar in bars[-2:]],
                                          "gbp_usd_jpy": grouped, "sorties_extreme": departures}
                if steps:
                    reasons["BASCULE_DUO"]["escalier_m5"] = steps
        return reasons

    def m1(self, bars, metrics, deriv=None):
        reasons = {}
        if cross_side(bars, "m1", "usd"):
            reasons["CROISEMENT"] = {"gap": [gap(bar) for bar in bars[-2:]]}
        if repulsion(bars, "m1", 2, 4, 1, 2):
            reasons["REPULSION"] = {"gap": [gap(bar) for bar in bars[-3:]]}
        previous, current = (bar["forces"] for bar in bars[-2:])
        changes = {key: current[key] - previous[key] for key in DUO}
        if deriv is None:
            deriv = derivatives(bars, "m1", DUO)
        ldr = dominance(deriv["gbp"][0], deriv["usd"][0]) if all(key in deriv for key in DUO) else 0
        if max(map(abs, changes.values())) >= (7 if reasons else 9) and (
            abs(changes["gbp"] - changes["usd"]) >= 8 or abs(ldr) >= .50
        ):
            reasons["VELOCITE"] = changes
        return reasons

    def scan(self, bars, start, end, events=(), *, emit_after=None):
        """Traite [start, end] par clôture. Les barres antérieures servent de contexte."""
        events = tuple(events)
        series = {tf: bars.get(tf, []) for tf in CONTEXT_TFS}
        ends = {tf: [bar["bar_end_ts"] for bar in records] for tf, records in series.items()}
        market = None
        market_stamp = None
        for stamp in range(start, end + 1, 60):
            now = utc(stamp)
            veto = hygiene(now, events)
            if veto or (self.armed_until is not None and stamp >= self.armed_until):
                self.disarm()
            indices = {tf: bisect_right(ends[tf], stamp) for tf in CONTEXT_TFS}
            fresh = {tf for tf, i in indices.items() if i and ends[tf][i - 1] == stamp}
            if not fresh.intersection(COOLDOWNS):
                continue
            cut = {tf: series[tf][:i] for tf, i in indices.items()}
            m5_invalidates = ("m5" in fresh and self.armed_until is not None
                              and gap_slope(cut["m5"], "m5") != self.armed_side)
            if m5_invalidates:
                self.disarm()
            latest = ends["m5"][indices["m5"] - 1] if indices["m5"] else None
            if latest is not None and stamp - latest >= TF_SECONDS["m5"]:
                latest = None
            if market is None or market_stamp != latest:
                market_stamp = latest
                m5_at = utc(latest) if latest is not None else now
                m5 = cut["m5"] if latest is not None else []
                market = {**anchored_vwaps(m5, m5_at), **effort(m5),
                          "poc_m1": poc_m1(cut["m1"], m5_at) if m5 else None}
            # À clôture simultanée, la lecture M15 prime sur l'ambiance M30.
            for tf in ("h1", "m15", "m5", "m30", "m1"):
                tail = consecutive(cut[tf], tf, 2) if tf in fresh else []
                if not tail or (tf != "m5" and any(gap(bar) is None for bar in tail)):
                    if tf in fresh and tf == "h1":
                        self.glu = None
                    if tf in fresh and tf == "m15":
                        self.coalitions.clear()
                    continue
                if tf == "m1" and (not self.armed_until or veto
                                   or (self.armed_at is not None and stamp <= self.armed_at)):
                    continue
                currencies = tuple(tail[-1]["forces"]) if tf == "m15" else DUO
                deriv = derivatives(cut[tf], tf, currencies)
                blocks = {}
                if tf in {"h1", "m30"}:
                    reasons = self.ambient(tf, cut[tf], deriv)
                elif tf == "m15":
                    reasons, blocks = self.m15(cut[tf], deriv)
                elif tf == "m5":
                    reasons = self.m5(cut[tf], market)
                    # B#3 CRITIQUE — Verrou M5 OPEN_LDN / NY_POSTFIX
                    if not m5_alert_eligible(m5_session(stamp)):
                        reasons.clear()
                else:
                    reasons = self.m1(cut[tf], market, deriv)
                if veto or (emit_after is not None and stamp < emit_after):
                    continue
                last_signal = {"m1": self.last_m1, "m15": self.last_m15}.get(tf)
                cooldown = 60 * COOLDOWNS[tf]
                if last_signal is not None and stamp - last_signal < cooldown:
                    continue
                reasons = {kind: details for kind, details in reasons.items()
                           if (tf, kind) not in self.last_type or stamp - self.last_type[tf, kind] >= cooldown}
                if list(reasons) == ["VELOCITE"] and max(map(abs, reasons["VELOCITE"].values())) < 9:
                    reasons.clear()
                if not reasons or not self.has_budget(tf, now.date(), stamp):
                    continue
                side = gap_slope(cut[tf], tf) if tf in {"m15", "m5"} else None
                if tf == "m15" and reasons.get("INCURVATION"):
                    for turn in reasons["INCURVATION"]:
                        changes = turn["changes"]
                        currency = turn["currency"]
                        if currency == "gbp" and "gbp" in changes:
                            side = sign(changes["gbp"][1] - changes["gbp"][0])
                            break
                        if currency == "usd" and "usd" in changes:
                            side = -sign(changes["usd"][1] - changes["usd"][0])
                            break
                if tf in {"m15", "m5"} and side:
                    self.armed_until = stamp + 35 * 60
                    self.armed_side = side
                record = self.record(tf, now, tail[-1], cut, deriv, blocks, market, reasons, events)
                self.remember(record)
                yield record

    def record(self, tf, now, bar, cut, deriv, blocks, market, reasons, events=()):
        v = {key: pair[0] for key, pair in deriv.items()}
        a = {key: pair[1] for key, pair in deriv.items()}
        context = {key.upper(): gap(cut[key][-1]) if cut[key] else None for key in ("h4", "h1", "m30")}
        hygiene = news.hygiene_tags(now, events)
        forces_by_tf = {key.upper(): cut[key][-1].get("forces_observation", cut[key][-1].get("forces", {})) if cut[key] else {}
                        for key in CONTEXT_TFS}
        context_tags = {"M15": sorted(self.m15_context), "D1": cycle_d1(cut["d1"])}
        if staircase(cut["h4"], "h4"):
            context_tags["H4"] = ["ESCALIER_HTF"]
        if cut["h1"] and len(cut["h1"][-1].get("forces", {})) == 8:
            ordered = sorted(cut["h1"][-1]["forces"].values())
            if ordered[1] - ordered[0] >= 12 or ordered[-1] - ordered[-2] >= 12:
                context_tags["H1"] = ["ISOLEMENT_POLE_H1"]
        relation = None
        if tf == "m1" and self.armed_side:
            intrinsic = sign(gap(bar) - gap(cut[tf][-2])) if len(cut[tf]) >= 2 else 0
            relation = "ALIGNE" if intrinsic == self.armed_side else "REPLI_CONTRE"
        return {
            "at_utc": now.isoformat(),
            "bar_open_utc": utc(bar["ts_utc"]).isoformat(),
            "tf": tf.upper(),
            "types": list(reasons),
            "details": reasons,
            "mode": "OBSERVATION_ONLY",
            "observe_only": self.observe_only,
            "sg_v0": v,
            "sg_a0": a,
            "sci": {key: pair[0] for key, pair in blocks.items()},
            "sdr": {key: pair[1] for key, pair in blocks.items()},
            "ldr": dominance(v["gbp"], v["usd"]) if tf in {"m5", "m1"} and all(key in v for key in DUO) else None,
            **market,
            "price": bar["close"],
            "context_gaps": context,
            "forces_by_tf": forces_by_tf,
            "rotation": compact_rotation(cut) if any(
                len(cut[key][-1].get("forces", {})) == 8 for key in ("h1", "m15", "m5") if cut[key]) else None,
            "curves_by_tf": {key.upper(): [item.get("forces_observation", item.get("forces", {}))
                                         for item in cut[key][-3:]] for key in CONTEXT_TFS},
            "horizon_readings": horizon_readings(cut),
            "context_tags": context_tags,
            "w1_warmup": "W1_WARMUP_LT_600" if cut["w1"] and cut["w1"][-1].get("warmup_ok_observation") == 0 else None,
            "m1_relation": relation,
            "warning_tags": ["M15_CONGESTION_PARALLELE"] if tf == "m5" and "CONGESTION_PARALLELE" in self.m15_context else [],
            "armed_until_utc": utc(self.armed_until).isoformat() if self.armed_until is not None else None,
            "armed_side": self.armed_side,
            "sum8_warn": bar.get("sum8_warn", False),
            "hygiene_tags": list(hygiene),
            "echo_tier1_age_minutes": hygiene.get("ECHO_TIER1", []),
        }


def telegram(record):
    labels = {"GLU_H1": "GLU H1", "EXTREME_M30": "EXTRÊME M30",
              "PLIURE_M30": "PLIURE M30", "INCURVATION": "INCURVATION",
              "COALITION": "COALITION", "PINCEMENT_REPULSION": "PINCEMENT/RÉPULSION",
              "BASCULE_DUO": "BASCULE DUO", "CROISEMENT": "CROISEMENT",
              "REPULSION": "RÉPULSION", "VELOCITE": "VÉLOCITÉ"}
    at = datetime.fromisoformat(record["at_utc"])
    local = news.paris_time(at)
    tf = record["tf"]
    details = record["details"]
    title = " + ".join(labels.get(kind, kind) for kind in record["types"])
    rotation_line = record.get("rotation")
    if "GLU_H1" in details and not details["GLU_H1"].get("active"):
        title = title.replace("GLU H1", "SORTIE GLU H1")
    if details.get("INCURVATION"):
        turn = details["INCURVATION"][0]
        title += " (" + " vs ".join(
            f"{key.upper()} {pair[0]:.0f}→{pair[1]:.0f}"
            for key, pair in turn["changes"].items()) + ")"
    if details.get("GLU_H1", {}).get("active"):
        return (f"⛔ VETO · GBP/USD · {local:%H:%M} Paris ({at:%H:%M}U)\n"
                "Raison : entrée GLU H1 · duo comprimé\n"
                "Fin : sortie GLU H1 · prochaine observation propre")
    curves = record.get("curves_by_tf", {})
    def curve(name):
        values = curves.get(name, [])
        if not values:
            return f"{name} — · 3 clôtures indisponibles"
        return curve_line(name, [{"forces": valueset} for valueset in values])
    nearby = next(((key.upper(), record[key]) for key in ("vwap_ny", "vwap_ldn", "poc_m1", "poc")
                   if record.get(key) is not None), None)  # B#12: poc_m1 prioritaire, repli poc
    where = f"🧱 Prix {record['price']:.5f}"
    if nearby:
        where += f" · {nearby[0]} {nearby[1]:.5f} ({(nearby[1] - record['price']) / 0.0001:+.1f}p)"
    until = record.get("armed_until_utc")
    wake = news.paris_time(datetime.fromisoformat(until)) if until else None
    hygiene = {tag: record.get("echo_tier1_age_minutes", []) if tag == "ECHO_TIER1" else True
               for tag in record.get("hygiene_tags", [])}
    tags = " · ".join(news.format_hygiene_tags(hygiene))
    context_gaps = record.get("context_gaps") or {}
    def side(value):
        return sign(value) if isinstance(value, (int, float)) else 0
    def badge(value):
        return {1: "🟢", -1: "🔴", 0: "⚪"}[side(value)]
    armed_side = record.get("armed_side")
    if tf in {"M5", "M1"}:
        own = curves.get(tf, [])
        pair = [p for p in own[-3:] if all(key in p for key in DUO)]
        def slope(currency):
            if len(pair) < 2:
                return "→"
            return {1: "↗", -1: "↘", 0: "→"}[
                sign(round(pair[-1][currency]) - round(pair[-2][currency]))]
        path = ("G " + "→".join(f"{p['gbp']:.0f}" for p in pair) + slope("gbp") + " · U " +
                "→".join(f"{p['usd']:.0f}" for p in pair) + slope("usd")) if pair else "G/U indisponibles"
        gaps = [round(p["gbp"]) - round(p["usd"]) for p in pair]
        spread = f"{gaps[-2]:+.0f}→{gaps[-1]:+.0f}" if len(gaps) >= 2 else "—"
        event_side = side(gaps[-1]) if gaps else side(armed_side)
        if event_side:
            feminine = record["types"][0] in {"BASCULE_DUO", "VELOCITE"}
            title += " " + ("HAUSSIÈRE" if feminine else "HAUSSIER") if event_side > 0 else (
                " VENDEUSE" if feminine else " VENDEUR")
        if tf == "M1" and record.get("m1_relation"):
            relation = "M1 " + record["m1_relation"]
        else:
            m15 = (record.get("forces_by_tf") or {}).get("M15", {})
            m15_gap = m15.get("gbp", 0) - m15.get("usd", 0) if all(k in m15 for k in DUO) else None
            h4_side, m15_side = side(context_gaps.get("H4")), side(m15_gap)
            relation = ("alignée H4/M15" if event_side and h4_side == m15_side == event_side else
                        "H4/M15 divergents" if h4_side and m15_side and h4_side != m15_side else
                        "contre H4/M15" if event_side and h4_side == m15_side == -event_side else
                        "H4/M15 à confirmer")
        lines = [f"⚡ FLASH {tf} · GBP/USD · {local:%H:%M} Paris ({at:%H:%M}U)",
                 f"🔔 {title} · {relation}",
                 f"📈 {tf} : {path} | G-U {spread} | vél. G/U "
                 f"{record.get('sg_v0', {}).get('gbp', 0):+.1f}/{record.get('sg_v0', {}).get('usd', 0):+.1f}",
                 where]
        # B#10: ligne Rotation dédiée (pas concaténée sur Prix)
        if rotation_line:
            lines.append(f"🔄 {rotation_line}")
        lines.append(
            f"📊 Effort : {record.get('regime') or '—'} · VolZ "
            f"{record['volz']:+.1f}σ · SIR {record['sir_rel']:.2f}" if record.get("volz") is not None and record.get("sir_rel") is not None
            else f"📊 Effort : {record.get('regime') or '—'} · VolZ — · SIR —")
        if wake:
            lines.append(f"👁️ Fenêtre ouverte jusqu'à {wake:%H:%M} Paris")
        return "\n".join(lines)
    tension = " vs ".join(
        f"{name} {badge(context_gaps.get(name))} {context_gaps[name]:+.0f}"
        for name in ("H4", "H1", "M30") if context_gaps.get(name) is not None)
    if not tension:
        tension = "Contexte H4/H1/M30 indisponible"
    armed = ("surveillance haussière" if armed_side == 1 else
             "surveillance vendeuse" if armed_side == -1 else "surveillance neutre")
    lines = [f"🎯 ALERTE RADAR · GBP/USD · {local:%H:%M} Paris ({at:%H:%M}U) · {tf}",
             f"🔔 DÉCLENCHEUR : {title}", *([rotation_line] if rotation_line else []), "🧭 CE QUI SE JOUE :",
             f"• {tension}",
             f"• {armed}" + (f" jusqu'à {wake:%H:%M} Paris" if wake else "")
             + " · guetter M5/M1",
             "📈 COURBES CLÉS (IDENTITÉ TF)"]
    for name in dict.fromkeys((tf, "H4", "M30") if details.get("INCURVATION") else (tf, "H4", "H1", "M30")):
        lines.append(curve(name))
    if details.get("INCURVATION"):
        antagonist = details["INCURVATION"][0].get("antagonist", "jpy")
        values = [point.get(antagonist) for point in curves.get(tf, [])[-3:]]
        if len(values) == 3 and all(isinstance(value, (int, float)) for value in values):
            direction = sign(values[-1] - values[-2])
            lines.append(f"{tf} {antagonist.upper()} " + "→".join(f"{value:.0f}" for value in values)
                         + {1: "↗", -1: "↘", 0: "→"}[direction])
        else:
            lines.append(f"{tf} {antagonist.upper()} —")
    lines.append(where)
    if tags:
        lines.append(tags)
    return "\n".join(lines)


def main(argv=None):
    import argparse
    import json
    import sqlite3
    from contextlib import closing
    from datetime import date
    from pathlib import Path

    from core.v10 import v10_db_lens as lens
    from scripts import v10_brief_flash as flash, v10_cockpit_pack as cockpit

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=date.fromisoformat, required=True, metavar="YYYY-MM-DD")
    parser.add_argument("--out-dir", type=Path, default=cockpit.EXPORT_DIR)
    parser.add_argument("--daily-cap", type=int, default=DEFAULT_DAILY_CAP)
    parser.add_argument("--mode", choices=("forces-pures",), default="forces-pures")
    args = parser.parse_args(argv)
    if args.daily_cap < 1:
        parser.error("--daily-cap doit être positif")
    start = int(datetime.combine(args.replay, time(), UTC).timestamp())
    end = start + 86400 - 60
    path = args.out_dir / f"radar_balises_{args.replay.isoformat()}.jsonl"
    try:
        with closing(lens.open_readonly(cockpit.COLD_DB)) as conn:
            bars = {tf: flash.load_bars(conn, tf, end, radar=True) for tf in CONTEXT_TFS}
        if not any(start <= bar["bar_end_ts"] <= end for series in bars.values() for bar in series):
            parser.exit(1, f"Aucune clôture le {args.replay} dans {cockpit.COLD_DB}\n")
        records = list(Radar(args.daily_cap).scan(bars, start, end, flash.radar_events()))
        with flash.radar_journal_lock(args.out_dir):
            flash.atomic_write(path, "".join(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"
                                             for record in records))
    except (OSError, sqlite3.Error, ValueError, KeyError) as exc:
        parser.exit(1, f"Replay Radar indisponible : {exc}\n")
    for record in records:
        stamp = int(datetime.fromisoformat(record["at_utc"]).timestamp())
        _, paris, broker = lens.clock_labels(stamp)
        print(f"{paris} Paris / {broker} MT4 · {record['tf']} · {', '.join(record['types'])}")
    print(f"{len(records)} balise(s) · {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
