#!/usr/bin/env python3
"""Fiche GBPUSD en observation seule, issue d'une copie fraîche de SQLite."""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
import time
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, median, pstdev
from tempfile import NamedTemporaryFile
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.v10 import v10_db_lens as lens
from core.v10.v10_htf_walls import CLEARANCE_PIPS, PIP, HTFWalls
from core.v10 import v10_radar_balises as radar_rules
from core.v10.v10_radar_balises import DEFAULT_DAILY_CAP
from scripts.v10_cockpit_pack import EXPORT_DIR
from scripts import v10_news_ledger as news
from scripts.v10_rotation_rangs import compact_rotation
from zoneinfo import ZoneInfo

UTC = timezone.utc
SOURCE_DB = lens.SOURCE_DB
TFS = ("d1", "h4", "h1", "m30", "m15", "m5", "m1")
BASKET_TFS = TFS[:5]
TELEGRAM_GAP_TFS = ("h4", "h1", "m30", "m15")
LATEST_NAME = "brief_flash_latest.txt"
UNAVAILABLE = "—"
WATCH_NOTICES = {(16, 35): "Pré-alerte WMR Fix", (17, 6): "Levée WMR Fix"}


def load_bars(conn, tf, end, *, radar=False):
    # B#1: lens.load_bars n'accepte pas 'radar' ; on transmet full_basket=True en mode radar
    result = lens.load_bars(conn, tf, end - lens.HISTORY_DAYS[tf] * 86400, end, full_basket=radar)
    if tf == "w1":
        # W1 en chauffe : lecture brute seulement, jamais validée comme signal SDI.
        columns = {row[1] for row in conn.execute('PRAGMA table_info("closed_w1")')}
        if {"warmup_ok", *(f"f_{c}" for c in lens.CURRENCIES)} <= columns:
            observed = {}
            for row in conn.execute("SELECT * FROM closed_w1 WHERE symbol='GBPUSD'"):
                raw = dict(row)
                normalized = lens.make_bar(raw, "w1")
                if normalized:
                    observed[normalized["ts_utc"]] = raw
            for bar in result:
                if raw := observed.get(bar["ts_utc"]):
                    bar["forces_observation"] = {c: raw.get(f"f_{c}") for c in lens.CURRENCIES}
                    bar["warmup_ok_observation"] = raw["warmup_ok"]
    return result


def last(bars):
    return bars[-1] if bars else {}


def diff(forces, lhs, rhs):
    return forces[lhs] - forces[rhs] if lhs in forces and rhs in forces else None


def contiguous(older, newer, tf):
    return newer["ts_utc"] - older["ts_utc"] == lens.TF_SECONDS[tf]


def logit(value):
    value = min(99.5, max(0.5, value))
    return math.log(value / (100 - value))


def logit_change(bars, tf):
    if len(bars) < 2 or not contiguous(*bars[-2:], tf):
        return {}
    old, new = (bar["forces"] for bar in bars[-2:])
    return {c: logit(new[c]) - logit(old[c]) for c in new if c in old}


def basket_pole(change):
    if len(change) != len(lens.CURRENCIES):
        return None
    center = math.fsum(change.values()) / len(change)
    energy = {c: (value - center) ** 2 for c, value in change.items()}
    total = math.fsum(energy.values())
    if not total:
        return None
    pole = max(energy, key=energy.get)
    percent = 100 * energy[pole] / total
    ghost = pole not in {"gbp", "usd"} and percent >= 65
    others = [value for c, value in change.items() if c not in {"gbp", pole}]
    return pole, percent, change["gbp"] - math.fsum(others) / len(others) if ghost else None


def sign(value):
    return (value > 0) - (value < 0)


def extreme(forces):
    gap = diff(forces, "gbp", "usd")
    if gap is None:
        return None
    g, u = forces["gbp"], forces["usd"]
    if g >= 70 or g <= 30 or ((u >= 70 or u <= 30) and abs(gap) >= 25) or abs(gap) >= 35:
        return sign(gap)
    return None


def extreme_age(bars, tf):
    direction = extreme(last(bars).get("forces", {}))
    if direction is None:
        return 0
    age = 1
    for index in range(len(bars) - 2, -1, -1):
        if not contiguous(bars[index], bars[index + 1], tf) or extreme(bars[index]["forces"]) != direction:
            break
        age += 1
    return age


def crossing_age(bars, tf):
    """Âge du dernier croisement GBP/USD, compté sur le TF propre."""
    for index in range(len(bars) - 1, 0, -1):
        if not contiguous(bars[index - 1], bars[index], tf):
            break
        before = diff(bars[index - 1].get("forces", {}), "gbp", "usd")
        after = diff(bars[index].get("forces", {}), "gbp", "usd")
        if before is not None and after is not None and sign(before) != sign(after):
            return len(bars) - 1 - index
    return None


def cascade_status(m30, h4):
    m30_gap = diff(m30, "gbp", "usd")
    h4_gap = diff(h4, "gbp", "usd")
    if m30_gap is None or h4_gap is None:
        return "indisponible"
    if abs(h4_gap) <= 10 or m30_gap == 0:
        return "NEUTRE"
    aligned = sign(m30_gap) == sign(h4_gap)
    if extreme(m30) is not None:
        return "SATURATION (M30 aligné H4)" if aligned else "AMORCE (M30 contre H4)"
    if aligned:
        return "RELAIS"
    return "CONTRE H4 (hors extrême)" if abs(m30_gap) >= 10 else "NEUTRE"


def coalition(forces):
    eur = diff(forces, "eur", "usd")
    gbp = diff(forces, "gbp", "usd")
    if eur is None or gbp is None:
        return "indisponible"
    if not eur or not gbp:
        return "Neutre"
    return "Bloc uni" if sign(eur) == sign(gbp) else "Fracture"


def range_pips(bar):
    high, low = bar.get("high"), bar.get("low")
    return round((high - low) / PIP, 8) if high is not None and low is not None and high >= low else None


def rollover(stamp):
    return radar_rules.in_rollover(datetime.fromtimestamp(stamp, UTC))


class VolumeWeight(NamedTuple):
    vwap: float | None
    sigma: float | None
    poc: float | None
    vol_z: float | None


def volume_weight(bars, now):
    end = int(now.timestamp())
    day_start = end // 86400 * 86400

    def closed_today(tf):
        return [bar for bar in bars[tf] if day_start <= bar["ts_utc"]
                and bar["bar_end_ts"] <= end and not rollover(bar["ts_utc"])]

    m5 = closed_today("m5")
    weighted_prices = [
        ((bar["high"] + bar["low"] + bar["close"]) / 3, bar["tick_volume"])
        for bar in m5 if bar.get("tick_volume") and range_pips(bar) is not None
    ]
    total_volume = math.fsum(volume for _, volume in weighted_prices)
    vwap = sigma = None
    if total_volume:
        vwap = math.fsum(price * volume for price, volume in weighted_prices) / total_volume
        sigma = math.sqrt(math.fsum(volume * (price - vwap) ** 2 for price, volume in weighted_prices)
                          / total_volume)

    bins = Counter()
    for bar in closed_today("m1"):
        if bar.get("tick_volume"):
            # Le close représente la bougie, arrondi au pip le plus proche.
            pip_bin = math.floor(round(bar["close"] / PIP, 10) + 0.5)
            bins[pip_bin] += bar["tick_volume"]
    poc_bin = max(bins, key=lambda bucket: (bins[bucket], -bucket), default=None)
    poc = poc_bin * PIP if poc_bin is not None else None

    # Les 20 clôtures précédentes définissent le référentiel de la dernière M5.
    volumes = [bar.get("tick_volume") for bar in m5[-21:]]
    vol_z = None
    if len(volumes) == 21 and None not in volumes:
        baseline, current = volumes[:-1], volumes[-1]
        spread = pstdev(baseline)
        if spread:
            vol_z = (current - mean(baseline)) / spread
    return VolumeWeight(vwap, sigma, poc, vol_z)


def volume_lines(weight):
    vwap, sigma, poc, vol_z = weight
    band = UNAVAILABLE if sigma is None else f"{vwap - sigma:.5f}–{vwap + sigma:.5f}"
    z = UNAVAILABLE if vol_z is None else f"{vol_z:+.1f}σ"
    report = (f"Volume UTC · VWAP jour M5 hors rollover {fmt(vwap, '.5f')} (±1σ {band})"
              f" · POC M1 {fmt(poc, '.5f')} · VolZ M5 {z}")
    compact_vwap = UNAVAILABLE if vwap is None else f"{vwap:.5f} (±{sigma / PIP:.1f}p)"
    telegram = f"📊 VWAP {compact_vwap} · POC {fmt(poc, '.5f')} · VolZ {z}"
    return report, telegram


def database_freshness(m1, now):
    if not m1:
        return "Fraîcheur DB · clôture M1 indisponible", None
    age = (now.timestamp() - m1["bar_end_ts"]) / 60
    if age > 5 and now.weekday() < 5 and not rollover(now.timestamp()):
        alert = f"ALERTE DB FIGÉE (retard {age:.2f} min)"
        return alert, alert
    return f"Fraîcheur DB · retard M1 {age:.2f} min", None


def sir(bar):
    spread, volume = range_pips(bar), bar.get("tick_volume")
    return spread / math.sqrt(max(volume, 1)) if spread is not None and volume is not None else None


def efficiency(bars):
    window = bars[-4:]
    if len(window) < 4 or any(not contiguous(a, b, "m5") for a, b in zip(window, window[1:])):
        return None
    closes = [bar["close"] for bar in window]
    travel = math.fsum(abs(b - a) for a, b in zip(closes, closes[1:]))  # B#11: fsum pour hygiène flottants
    return abs(closes[-1] - closes[0]) / travel if travel else 0.0


class M5Effort(NamedTuple):
    bar: dict
    sir: float | None
    median_sir: float | None
    relative_sir: float | None
    relative_volume: float | None
    relative_range: float | None
    regime: str
    efficiency: float | None


def m5_effort(bars):
    eligible = [bar for bar in bars if not rollover(bar["ts_utc"])]
    if not eligible:
        return None
    current = eligible[-1]
    baseline = [bar for bar in eligible[:-1] if sir(bar) is not None][-20:]
    current_sir = sir(current)
    ref_sir = sir_rel = vol_rel = rng_rel = None
    if len(baseline) == 20:
        ref_sir = median(sir(bar) for bar in baseline)
        ref_vol = median(bar["tick_volume"] for bar in baseline)
        ref_rng = median(range_pips(bar) for bar in baseline)
        if current_sir is not None:
            sir_rel = current_sir / ref_sir if ref_sir else None
            vol_rel = current["tick_volume"] / ref_vol if ref_vol else None
            rng_rel = range_pips(current) / ref_rng if ref_rng else None
    regime = "indisponible"
    if vol_rel is not None and rng_rel is not None:
        if vol_rel >= 1.25 and rng_rel >= 1.25:
            regime = "EXPANSION"
        elif vol_rel >= 1.25 and (rng_rel <= 0.80 or (sir_rel is not None and sir_rel <= 0.80)):
            regime = "ABSORPTION"
        elif rng_rel >= 1.25 and vol_rel < 1.00 and sir_rel is not None and sir_rel >= 1.25:
            regime = "VIDE DE LIQUIDITÉ"
        elif vol_rel <= 0.80 and rng_rel <= 0.80:
            regime = "COMPRESSION"
        else:
            regime = "NORMAL"
    return M5Effort(current, current_sir, ref_sir, sir_rel, vol_rel, rng_rel, regime, efficiency(eligible))


def microscope(bars, *, effort=None):
    if effort is None:
        effort = m5_effort(bars)
    if effort is None:
        return "M5 hors rollover · données indisponibles", "Effort/Résultat indisponible"
    current, current_sir, ref_sir, sir_rel, vol_rel, rng_rel, regime, ker = effort
    close_time = datetime.fromtimestamp(current["bar_end_ts"], UTC)
    return (
        f"M5 hors rollover · clôture {close_time:%d/%m %H:%M} UTC · "
        f"SIR {fmt(current_sir)} / médiane 20 {fmt(ref_sir)} · sir_rel {fmt(sir_rel)}",
        f"Effort/Résultat {regime} · vol_rel {fmt(vol_rel)} · rng_rel {fmt(rng_rel)} · KER(3) {fmt(ker)}",
    )


def fmt(value, spec=".2f"):
    return UNAVAILABLE if value is None else format(value, spec)


def anchored_vwap_label(vwaps, key, now):
    value = vwaps.get(key)
    if value is not None:
        return f"{value:.5f}"
    anchor = vwaps.get(key + "_anchor_utc")
    if anchor:
        opened = datetime.fromisoformat(anchor)
        if now < opened:
            return f"— (open {news.paris_time(opened):%H:%M})"
    return "— (chauffe)"


def price_levels(bars, now, tf):
    ref = last(bars[tf])
    if not ref:
        return {}, {}
    day_start = int(now.timestamp()) // 86400 * 86400
    day_bars = [bar for bar in bars[tf] if bar["ts_utc"] >= day_start]
    walls = HTFWalls({"w1": bars["w1"], "d1": bars["d1"], tf: day_bars})
    return ref, walls.at(ref["bar_end_ts"], ref["close"])


def wall_lines(bars, now):
    low_tf = max(("m1", "m5"), key=lambda tf: last(bars[tf]).get("bar_end_ts", 0))
    ref, levels = price_levels(bars, now, low_tf)
    if not ref:
        return ["Murs HTF · clôture M1/M5 indisponible"]
    stamp, price = ref["bar_end_ts"], ref["close"]
    close_time = datetime.fromtimestamp(stamp, UTC)
    lines = [f"Murs HTF · clôture {low_tf.upper()} {close_time:%d/%m %H:%M} UTC à {price:.5f}"]
    distances = []
    for key, label in (("prev_w1", "Prev W1 H/L"), ("prev_d1", "Prev D1 H/L"), ("session", "Jour H/L")):
        values = []
        for side in ("high", "low"):
            level = levels.get(f"{key}_{side}")
            if level is not None:
                distance = round((level - price) / PIP, 8)
                if key != "session":
                    distances.append(abs(distance))
                values.append(f"{level:.5f} ({distance:+.1f}p)")
            else:
                values.append(UNAVAILABLE)
        lines.append(f"{label} · {' / '.join(values)}")
    if distances:
        nearest = min(distances)
        badge = "< 10p" if nearest < CLEARANCE_PIPS else "Espace libre (>= 10p)"
        lines[0] += f" · plus proche HTF {nearest:.1f}p · {badge}"
    return lines


def macro_context(now):
    ledger = news.load_ledger()
    events = []
    for event in ledger:
        if event.get("source") == "fixed_window":
            continue
        currency, impact = event.get("currency"), event.get("impact")
        if not isinstance(currency, str) or not isinstance(impact, str) or not news.is_tier1_event(event):
            continue
        stamp = news.parse_event_time(event["event_utc"])
        scope = "CORE" if news.resolve_scope(event) == "core_pair" else "BASKET"
        title = " ".join(str(event["title"]).split())
        events.append((stamp, scope, currency.upper(), title))
    alerts = sorted((event for event in events if news.is_immediate(now, event[0])),
                    key=lambda event: abs(now - event[0]))
    windows = news.inject_fixed_windows(now) + news.inject_fixed_windows(now + timedelta(days=1))
    active = next((w for w in windows if news.parse_event_time(w["event_utc"]) <= now
                   < news.parse_event_time(w["window_end_utc"])), None)
    upcoming = next(w for w in windows if news.parse_event_time(w["event_utc"]) > now)
    return bool(ledger), events, alerts, active, upcoming


def macro_lines(now, context=None):
    ledger_available, events, alerts, active, upcoming = macro_context(now) if context is None else context

    # La fiche classe par instant UTC puis par libellé, y compris à la même minute.
    def ordered_labels(entries):
        labels_by_time = [(stamp, f"{stamp:%H:%M} [{scope}] {currency} {title}")
                          for stamp, scope, currency, title in entries]
        return " · ".join(text for _, text in sorted(labels_by_time))

    day = ordered_labels(event for event in events if event[0].date() == now.date()) or (
        "aucun événement Tier-1 inscrit" if ledger_available else "registre indisponible ou vide"
    )
    alert = ("ALERTE Tier-1 ±5 min · " + ordered_labels(alerts)
             if alerts else "Aucune alerte Tier-1 ±5 min" if ledger_available else "Alerte Tier-1 indisponible")
    begin = news.parse_event_time(upcoming["event_utc"])
    end = news.parse_event_time(upcoming["window_end_utc"])
    veto = f"Prochain veto fixe · {upcoming['title']} {begin:%d/%m %H:%M}–{end:%H:%M} UTC"
    if active:
        veto = f"Veto en cours · {active['title']} | {veto}"
    return f"Macro du jour (UTC) · {day}", alert, veto


def build_report(bars, now):
    london = now.astimezone(ZoneInfo("Europe/London")).time()
    new_york = now.astimezone(ZoneInfo("America/New_York")).time()
    london_min = london.hour * 60 + london.minute
    ny_min = new_york.hour * 60 + new_york.minute
    weekday = now.weekday() < 5
    # B#5: Sessions DST réelles — WMR_FIX, ROLLOVER, NY_POSTFIX, créneaux Londres, reste ASIE
    if weekday and 945 <= london_min < 965:
        session, mobile_session = "VETO WMR FIX", "⛔ VETO WMR FIX"
    elif weekday and 960 <= ny_min < 1080:
        session, mobile_session = "VETO ROLLOVER", "⛔ VETO ROLLOVER"
    elif weekday and london_min >= 965 and ny_min < 960:
        session, mobile_session = "NY POSTFIX", "🌆 NY POSTFIX"
    elif datetime.min.time().replace(hour=7) <= london < datetime.min.time().replace(hour=8):
        session, mobile_session = "PRÉ-LONDRES", "🌅 PRÉ-LONDRES"
    elif datetime.min.time().replace(hour=8) <= london < datetime.min.time().replace(hour=10):
        session, mobile_session = "OPEN LONDRES", "🌅 OPEN LONDRES"
    elif datetime.min.time().replace(hour=10) <= london < datetime.min.time().replace(hour=12):
        session, mobile_session = "MI-LONDRES", "⏳ MI-LONDRES"
    elif datetime.min.time().replace(hour=12) <= london < datetime.min.time().replace(hour=15, minute=45):
        session, mobile_session = "OVERLAP NY", "🔥 OVERLAP NY"
    else:
        session, mobile_session = "ASIE", "🌙 ASIE"
    paris = news.paris_time(now)
    header = f"Brief Flash V10 · GBPUSD · {now:%Y-%m-%d %H:%M} UTC | {paris:%Y-%m-%d %H:%M} Paris"
    freshness, db_alert = database_freshness(last(bars["m1"]), now)
    walls = wall_lines(bars, now)
    lines = [header, session, freshness, "", *walls, "", "Barres clôturées · heures UTC",
             "TF  | Clôture UTC | Close   | Range(p) | TickVol | G    | U    | E    | G-U   | E-G   | dLogit(G-U)"]
    basket = []
    ghosts = []
    changes = {}
    basket_available = False
    for tf in TFS:
        bar = last(bars[tf])
        forces = bar.get("forces", {})
        change = changes[tf] = logit_change(bars[tf], tf)
        stamp = datetime.fromtimestamp(bar["bar_end_ts"], UTC).strftime("%d/%m %H:%M") if bar else UNAVAILABLE
        values = (fmt(bar.get("close"), ".5f"), fmt(range_pips(bar), ".1f"),
                  fmt(bar.get("tick_volume"), ".0f"), fmt(forces.get("gbp"), ".1f"), fmt(forces.get("usd"), ".1f"),
                  fmt(forces.get("eur"), ".1f"), fmt(diff(forces, "gbp", "usd"), "+.1f"),
                  fmt(diff(forces, "eur", "gbp"), "+.1f"), fmt(diff(change, "gbp", "usd"), "+.3f"))
        widths = (7, 8, 7, 4, 4, 4, 5, 5, 11)
        columns = " | ".join(f"{value:>{width}}" for value, width in zip(values, widths))
        quality = bar.get("sdi_quality")
        suffix = f" · {quality}" if quality and quality != "ok" else ""
        lines.append(f"{tf.upper():<3} | {stamp:>11} | {columns}{suffix}")
        if tf in BASKET_TFS:
            basket_available |= len(change) == len(lens.CURRENCIES)
            pole = basket_pole(change)
            if pole is None:
                basket.append(f"{tf.upper()} {UNAVAILABLE}")
            else:
                currency, percent, residual = pole
                label = f"{tf.upper()} {currency.upper()} {percent:.1f}%"
                if residual is not None:
                    label += f" FORCE FANTÔME (dLogit_GBP_ex_pole {residual:+.3f})"
                    ghosts.append(currency.upper())
                basket.append(label)
    latest = {tf: last(bars[tf]).get("forces", {}) for tf in TFS}
    h1_gap = diff(latest["h1"], "gbp", "usd")
    glue = "indisponible" if h1_gap is None else "ACTIF" if abs(h1_gap) <= 5 else "HORS GLU"
    crosses = [crossing_age(bars[tf], tf) for tf in ("m30", "m15")]
    extremes = [extreme_age(bars[tf], tf) for tf in ("m30", "m15")]
    extreme_label = "OUI" if extremes[0] else "NON"
    if not latest["m30"]:
        extreme_label = "indisponible"
    extremes_label = " / ".join(
        f"{age} barre(s)" if latest[tf] else UNAVAILABLE
        for tf, age in zip(("m30", "m15"), extremes)
    )
    crosses_label = " / ".join(
        f"{age} barre(s)" if age is not None and latest[tf] else UNAVAILABLE
        for tf, age in zip(("m30", "m15"), crosses)
    )
    cascade = cascade_status(latest["m30"], latest["h4"])
    glue_line = (
        f"Glu H1 {glue} · Extrême M30 {extreme_label} · "
        f"Âge M30/M15 {extremes_label} · Croisement M30/M15 {crosses_label}"
    )
    cascade_line = f"M30 vs H4 · {cascade}"
    coalition_line = f"EUR-GBP · H1 {coalition(latest['h1'])} · M30 {coalition(latest['m30'])}"
    effort = m5_effort(bars["m5"])
    micro, regime = microscope(bars["m5"], effort=effort)
    weight = volume_weight(bars, now)
    volume_line, mobile_volume = volume_lines(weight)
    calendar = macro_context(now)
    active = calendar[3]
    if active:
        fixed_label = active["title"].replace("_", " ")
        session = f"VETO {fixed_label}"
        mobile_session = f"⛔ {session}"
        lines[1] = session
    close_utc = datetime.fromtimestamp(last(bars["m1"])["bar_end_ts"], UTC) if bars["m1"] else now
    tags = news.hygiene_tags(close_utc, [item[0] for item in calendar[1]])
    tag_text = " · ".join(news.format_hygiene_tags(tags))
    m5 = last(bars["m5"])
    m5_at = datetime.fromtimestamp(m5["bar_end_ts"], UTC) if m5 else now
    if now - m5_at >= timedelta(minutes=5):
        m5, m5_at = {}, now
    # Les ancres restent lisibles sur la dernière séance même si la DB est figée.
    vwaps = radar_rules.anchored_vwaps(bars["m5"], now)
    anchors = " · ".join(f"{key.upper()} {anchored_vwap_label(vwaps, key, now)} (ancre {vwaps[key + '_anchor_utc'][11:16]} UTC)"
                         for key in ("vwap_ldn", "vwap_ny"))
    market = radar_rules.effort(bars["m5"] if m5 else [])
    if market["regime"] == "VIDE_DE_CARNET":
        regime += f" · VIDE_DE_CARNET (SIR_rel {market['sir_rel']:.2f} · VolZ {market['volz']:.2f})"
    macro, alert, veto = macro_lines(now, calendar)
    lines.extend(["", "Cascade · OBSERVATION_ONLY", glue_line, cascade_line, "",
                  "Panier · E_max et pôle dominant", " · ".join(basket[:3]), " · ".join(basket[3:]),
                  coalition_line, "",
                  micro, regime, volume_line, anchors, "", macro, alert, veto])
    context_tags = []
    if cycle := radar_rules.cycle_d1(bars["d1"]):
        context_tags.append("D1 " + "/".join(cycle))
    if diagnostic := radar_rules.parallel_diagnostic(bars["m15"]):
        context_tags.append("M15 " + diagnostic)
    if radar_rules.staircase(bars["h4"], "h4"):
        context_tags.append("H4 ESCALIER_HTF")
    if radar_rules.staircase(bars["m5"], "m5"):
        context_tags.append("M5 ESCALIER_M5")
    if radar_rules.double_hump(bars["m5"]):
        context_tags.append("M5 DOUBLE_BOSSE_DEGRESSIVE")
    lines.append("Forces Pures · " + (" · ".join(context_tags) or "aucun état nouveau"))
    w1 = last(bars["w1"])
    if w1:
        raw = w1.get("forces_observation", w1.get("forces", {}))
        marker = "W1_WARMUP_LT_600" if w1.get("warmup_ok_observation") == 0 else "W1_OBSERVATION"
        lines.append(marker + " · forces observées " +
                     " ".join(f"{key.upper()} {fmt(raw.get(key), '.1f')}" for key in ("gbp", "usd", "eur")))
    if tag_text:
        lines.append(tag_text)
    telegram = build_telegram(bars, now, mobile_session, db_alert, latest, changes,
                              cascade, extremes[0], basket_available, ghosts, effort, calendar,
                              weight.vwap, mobile_volume, weight=weight, vwaps=vwaps, market=market)
    lines.append(compact_rotation(bars))
    return "\n".join(lines) + "\n", telegram


def telegram_light(session, veto, alerts, h1_gap, ghosts, cascade, nearest, volume, opposed, nearest_htf_dir=None, htf_walls_exist=False):
    if veto:
        red = "Fix en cours" if veto["title"] == "WMR_FIX" else "Rollover en cours"
    elif alerts:
        red = f"Annonce majeure {alerts[0][2]} à ±5 min"
    elif h1_gap is not None and abs(h1_gap) <= 5:
        red = "Glu H1, GBP et USD au coude-à-coude"
    elif session == "🌙 ASIE":
        red = "Session Asie"
    elif ghosts:
        red = f"Force fantôme {', '.join(ghosts)}"
    else:
        red = None
    if red:
        return f"🔴 MAINS DANS LES POCHES — {red}"

    # B#2: utiliser nearest_htf_dir si dispo ; si None mais murs HTF existent -> voie libre (pas de repli sur nearest opposé)
    if nearest_htf_dir is not None:
        effective_nearest = nearest_htf_dir
    elif htf_walls_exist:
        effective_nearest = None  # voie libre : aucun mur HTF devant
    else:
        effective_nearest = nearest  # compat: pas de murs HTF du tout

    if effective_nearest is not None and effective_nearest < CLEARANCE_PIPS:
        reason = "Mur proche, guetter l'absorption M5/M1"
    elif cascade == "SATURATION":
        reason = "Saturation, guetter l'absorption M5/M1"
    elif cascade in {"AMORCE", "RELAIS"}:
        if opposed:
            reason = f"{cascade.capitalize()}, {opposed} à contre-sens"
        elif volume is not None and volume < 1:
            reason = f"{cascade.capitalize()}, volume M5 faible"
        elif h1_gap is None or (effective_nearest is None and not htf_walls_exist) or volume is None:
            reason = "Confirmation H1, niveaux ou volume manquants"
        elif session in {"🌅 OPEN LONDRES", "🔥 OVERLAP NY"}:
            return f"🟢 FENÊTRE OUVERTE — {cascade.capitalize()}, volume M5 présent et espace libre"
        else:
            reason = "Créneau prudent, surveiller la tenue du mouvement"
    else:
        reason = "Mouvement à confirmer"
    return f"🟡 PRÉPARE / SURVEILLE — {reason}"


def structural_invalidation(bars, price, levels, direction, vwap):
    if price is None:
        return "❌ SI · invalidation structurelle indisponible"
    edge = "low" if direction > 0 else "high"
    candidates = [(level, key.split("_")[1].upper()) for key, level in levels.items()
                  if key.startswith("prev_")]
    candidates.extend((bar.get(edge), tf.upper()) for tf in ("m15", "h1") for bar in bars[tf][-4:])
    candidates.extend(((levels.get(f"session_{edge}"), "Jour"), (vwap, "VWAP jour")))
    # Le seuil affiché à cinq décimales doit lui aussi rester du bon côté.
    candidates = [(level, label) for level, label in candidates if level is not None
                  and (round(price, 5) - round(level, 5)) * direction > 0]
    if not candidates:
        return "❌ SI · invalidation structurelle indisponible"
    pivot, label = min(candidates, key=lambda item: abs(item[0] - price))
    
    # B#8: exclure rollover et discontinuités dans m5_ranges
    m5_bars = bars.get("m5", [])[-15:]
    m5_ranges = []
    for i, bar in enumerate(m5_bars):
        if i == 0:
            continue
        prev = m5_bars[i - 1]
        # Vérifier continuité (pas de gap > 5min) et pas de rollover
        if not all(bar.get(key) is not None for key in ("high", "low")):
            continue
        if prev.get("close") is None:
            continue
        if bar["ts_utc"] - prev["ts_utc"] != lens.TF_SECONDS["m5"]:
            continue
        if rollover(bar["ts_utc"]) or rollover(prev["ts_utc"]):
            continue
        rng = max(bar["high"] - bar["low"],
                  abs(bar["high"] - prev["close"]),
                  abs(bar["low"] - prev["close"])) / PIP
        m5_ranges.append(rng)
    
    buffer_pips = max(3.0, 0.5 * math.fsum(m5_ranges) / len(m5_ranges)) if m5_ranges else 3.0
    on_level = abs(price - pivot) / PIP < 3.0
    raw_pivot = pivot
    if on_level:
        pivot = pivot - direction * buffer_pips * PIP
    side = "dessous" if direction > 0 else "dessus"
    structure = "support" if direction > 0 else "résistance"
    
    # B#8: afficher niveau brut ET tampon
    if on_level:
        warning = f"⚠️ SUR NIVEAU · {raw_pivot:.5f} tampon {buffer_pips:.1f}p → {pivot:.5f} · "
    else:
        warning = ""
    return (f"{warning}❌ SI M5 clôture au-{side} de {pivot:.5f} ({structure} {label})"
            " ➡️ biais invalidé")


def telegram_conditions(bars, price, levels, direction, nearest_htf_dir, cascade, vwap):
    invalidation = structural_invalidation(bars, price, levels, direction, vwap) if direction else None
    if price is None:
        return ("✅ SI les clôtures M5 et M1 convergent ➡️ mouvement à confirmer",
                invalidation or "❌ SI elles divergent ➡️ sens indécis")
    # B#2: nearest_htf_dir est None quand aucun mur HTF n'est dans le sens du biais
    # -> ne pas traiter comme "mur proche", laisser passer vers la logique de range/jour
    htf_walls = [level for key, level in levels.items() if key.startswith("prev_") and level is not None]
    if htf_walls and nearest_htf_dir is not None and nearest_htf_dir < CLEARANCE_PIPS:
        pivot = min(htf_walls, key=lambda level: abs(level - price))
        side = "dessus" if pivot <= price else "dessous"
        inverse = "dessous" if side == "dessus" else "dessus"
        if direction and (pivot - price) * direction < 0 and abs(pivot - price) / PIP >= 3:
            bias = "haussier" if direction > 0 else "vendeur"
            invalidation = f"❌ SI M5 clôture au-{inverse} de {pivot:.5f} (mur HTF) ➡️ biais {bias} invalidé"
        return (f"✅ SI M5 rejette {pivot:.5f} et M1 tient au-{side} ➡️ rejet confirmé",
                invalidation or f"❌ SI M5 clôture au-{inverse} de {pivot:.5f} ➡️ mur franchi")
    if direction == 0:
        if not levels:
            return ("✅ SI les clôtures M5 et M1 convergent ➡️ mouvement à confirmer",
                    "❌ SI elles divergent ➡️ sens indécis")
        # B#8: couvrir branche neutre avec garde-fou < 3p — inversion corrigée
        day_high = levels.get("session_high")
        day_low = levels.get("session_low")
        if day_high is not None and day_low is not None and price is not None:
            # Vérifier si on est proche d'un bord (< 3p)
            dist_high = abs(day_high - price) / PIP
            dist_low = abs(day_low - price) / PIP
            if dist_high < 3.0 or dist_low < 3.0:
                edge = "haut" if dist_high < dist_low else "bas"
                level = day_high if edge == "haut" else day_low
                buffer_pips = 3.0
                raw_level = level
                # B#8 FIX: décaler le seuil VERS L'INTÉRIEUR du range
                # Si proche du haut -> seuil = day_high - tampon, "clôture au-dessous"
                # Si proche du bas -> seuil = day_low + tampon, "clôture au-dessus"
                if edge == "haut":
                    level = level - buffer_pips * PIP
                    warning = f"⚠️ SUR NIVEAU · {raw_level:.5f} tampon {buffer_pips:.1f}p → {level:.5f} · "
                    return (f"✅ SI M5 sort du range du jour et M1 tient ➡️ sortie confirmée",
                            f"{warning}❌ SI M5 clôture au-dessous de {level:.5f} (range jour) ➡️ retour à l’équilibre")
                else:
                    level = level + buffer_pips * PIP
                    warning = f"⚠️ SUR NIVEAU · {raw_level:.5f} tampon {buffer_pips:.1f}p → {level:.5f} · "
                    return (f"✅ SI M5 sort du range du jour et M1 tient ➡️ sortie confirmée",
                            f"{warning}❌ SI M5 clôture au-dessus de {level:.5f} (range jour) ➡️ retour à l’équilibre")
        return ("✅ SI M5 sort du range du jour et M1 tient ➡️ sortie confirmée",
                "❌ SI M5 réintègre le range ➡️ retour à l’équilibre")
    higher = direction > 0
    day_edge = levels.get("session_high" if higher else "session_low")
    candidates = [level for level in (*htf_walls, day_edge)
                  if level is not None and (level - price) * direction >= 0]
    pivot = min(candidates, key=lambda level: abs(level - price), default=price)
    if cascade == "SATURATION":
        return f"✅ SI M5 rejette {pivot:.5f} et M1 suit ➡️ extension freinée", invalidation
    trend = "hausse" if higher else "baisse"
    return f"✅ SI M5 franchit {pivot:.5f} et M1 tient ➡️ {trend} prolongée", invalidation


def telegram_when(now, calendar):
    ledger_available, events, alerts, _, upcoming = calendar
    paris = news.paris_time(now)
    today = sorted(event for event in events if news.paris_time(event[0]).date() == paris.date())
    relevant = alerts[0] if alerts else None
    if relevant is None and today:
        relevant = next((event for event in today if event[0] >= now), None)
    if relevant:
        stamp, _, currency, title = relevant
        title = title if len(title) <= 36 else title[:35].rstrip() + "…"
        label = "Annonce à ±5 min" if alerts else "Annonce du jour"
        timing = f"{label} {currency} {title} à {news.paris_time(stamp):%H:%M} Paris"
    else:
        timing = "Aucune annonce majeure inscrite" if ledger_available else "Calendrier indisponible"
    start = news.paris_time(news.parse_event_time(upcoming["event_utc"]))
    day = "" if start.date() == paris.date() else f"{start:%d/%m} "
    veto_name = upcoming["title"].replace("_", " ")
    return f"⏰ QUAND · {timing} · ⛔ Prochain veto : {veto_name} {day}{start:%H:%M} Paris"


def build_telegram(bars, now, session, db_alert, latest, changes,
                   cascade, age, basket_available, ghosts, effort, calendar, vwap, mobile_volume,
                   *, weight=None, vwaps=None, market=None):
    m1, levels = price_levels(bars, now, "m1")
    price = m1.get("close")
    nearest = levels.get("dist_mur_min_pips")
    volume = effort.relative_volume if effort else None
    regime = effort.regime if effort else "indisponible"
    m5_label = {
        "EXPANSION": "Expansion", "ABSORPTION": "Absorption",
        "VIDE DE LIQUIDITÉ": "Vide liq.", "COMPRESSION": "Compression",
        "NORMAL": "Respire",
    }.get(regime, "indisponible")
    gaps = {tf: diff(latest[tf], "gbp", "usd") for tf in TFS}
    direction = sign(gaps["m30"] or gaps["h4"] or gaps["h1"] or 0)
    opposed = "/".join(tf.upper() for tf in ("m5", "m1") if (gaps[tf] or 0) * direction < 0)
    cascade = cascade.split(" (", 1)[0]
    ghosts = tuple(dict.fromkeys(ghosts))
    _, _, alerts, veto, _ = calendar
    header = f"🗺️ POINT DE SITUATION · GBP/USD · {news.paris_time(now):%H:%M} Paris ({now:%H:%M}U) · {session}"
    if db_alert:
        age_m1 = (now.timestamp() - m1["bar_end_ts"]) / 60
        header += f" · ⚠️ DB FIGÉE (+{age_m1:.2f} min)"

    # B#2: nearest_htf_dir — strictement murs HTF (prev_w1_*, prev_d1_*), JAMAIS POC ni VWAP
    htf_wall_keys = ("prev_w1_high", "prev_w1_low", "prev_d1_high", "prev_d1_low")
    htf_walls = [levels[k] for k in htf_wall_keys if levels.get(k) is not None]
    nearest_htf = None
    if htf_walls and price is not None:
        # Ne garder que ceux du bon côté du biais
        if direction > 0:
            candidates = [w for w in htf_walls if w >= price]
        elif direction < 0:
            candidates = [w for w in htf_walls if w <= price]
        else:
            candidates = htf_walls
        if candidates:
            nearest_htf = min(candidates, key=lambda w: abs(w - price))
    nearest_htf_dir = abs(nearest_htf - price) / PIP if nearest_htf is not None and price is not None else None

    # B#2: construire below/above en évaluant TOUTES les clés de prix nommées non-None
    # par position relative au price (tout < price -> below, tout > price -> above)
    if price is not None:
        price_r = round(price, 5)
        below = None
        above = None
        # Toutes les clés de prix nommées à considérer
        all_price_keys = ("prev_w1_high", "prev_w1_low", "prev_d1_high", "prev_d1_low",
                          "session_high", "session_low")
        for key in all_price_keys:
            val = levels.get(key)
            if isinstance(val, (int, float)):
                val_r = round(val, 5)
                if val_r < price_r:
                    if below is None or val > below:
                        below = val
                elif val_r > price_r:
                    if above is None or val < above:
                        above = val
        # VWAP/POC comme niveaux additionnels
        if isinstance(vwap, (int, float)):
            val_r = round(vwap, 5)
            if val_r < price_r and (below is None or vwap > below):
                below = vwap
            elif val_r > price_r and (above is None or vwap < above):
                above = vwap
        if weight and isinstance(weight.poc, (int, float)):
            val_r = round(weight.poc, 5)
            if val_r < price_r and (below is None or weight.poc > below):
                below = weight.poc
            elif val_r > price_r and (above is None or weight.poc < above):
                above = weight.poc
    else:
        below = above = None

    # Pour clearance / nearest, on utilise nearest_htf_dir si dispo, sinon nearest (tous niveaux)
    # B#2: quand nearest_htf_dir is None (murs HTF existent mais PAS dans le sens du biais),
    # afficher "Espace libre (aucun mur HTF devant)" — JAMAIS retomber sur nearest (mur opposé)
    htf_walls_exist = len(htf_walls) > 0
    if nearest_htf_dir is not None:
        clearance = ("⚠️ Mur HTF" if nearest_htf_dir < CLEARANCE_PIPS else "Espace libre") + f" {nearest_htf_dir:.1f}p"
        nearest = nearest_htf_dir
    elif htf_walls_exist:
        clearance = "Espace libre (aucun mur HTF devant)"
        nearest = None
    elif nearest is not None:
        clearance = ("⚠️ Mur HTF" if nearest < CLEARANCE_PIPS else "Espace libre") + f" {nearest:.1f}p"
    else:
        clearance = "Espace inconnu"
    # Éviter le doublon "Mur ⚠️ Mur HTF" : clearance commence déjà par "⚠️" ou "Espace"
    # On ne préfixe PAS "Mur " devant clearance dans where

    def level_label(value):
        if value is None or price is None:
            return UNAVAILABLE
        distance = round((value - price) / PIP, 8)
        return f"{value:.5f} ({distance:+.1f}p)"

    lows = [levels[key] for key in ("prev_d1_low", "prev_w1_low") if key in levels and levels.get(key) is not None]
    low = min(lows, key=lambda value: abs(value - price), default=None) if price is not None else None

    # B#2: protéger price is None
    if price is None:
        where = "🧱 OÙ · Prix indisponible"
    else:
        where = (f"🧱 OÙ · Prix {fmt(price, '.5f')} · {clearance}"
                 f" · Bas {level_label(below)} · Haut {level_label(above)}\n"
                 f"D1 haut {level_label(levels.get('prev_d1_high'))} · Opp. {level_label(low)}\n"
                 f"Jour {fmt(levels.get('session_low'), '.5f')}–{fmt(levels.get('session_high'), '.5f')}")

    if veto:
        end = news.paris_time(news.parse_event_time(veto["window_end_utc"]))
        return (f"⛔ VETO · GBP/USD · {news.paris_time(now):%H:%M} Paris ({now:%H:%M}U)\n"
                f"Raison : {veto['title'].replace('_', ' ')}\n"
                f"Fin {end:%H:%M} Paris · prochaine observation propre\n"
                "Aucune balise directionnelle")
    echoes = news.hygiene_tags(now, [item[0] for item in calendar[1]]).get("ECHO_TIER1", [])
    if alerts or echoes:
        reason = (f"TIER1 {alerts[0][2]} {alerts[0][3]}" if alerts else
                  f"ECHO_TIER1 ({echoes[0]:.0f} min)")
        end = (alerts[0][0] if alerts else now - timedelta(minutes=echoes[0])) + timedelta(minutes=60)
        return (f"⛔ VETO · GBP/USD · {news.paris_time(now):%H:%M} Paris ({now:%H:%M}U)\n"
                f"Raison : {reason}\n"
                f"Fin {news.paris_time(end):%H:%M} Paris · prochaine observation propre\n"
                "Aucune balise directionnelle")

    # B#10: ligne Rotation dédiée (pas concaténée) — compact_rotation renvoie déjà "Rotation · ..."
    rot = compact_rotation(bars)
    if rot.startswith("Rotation"):
        rot_line = f"🔄 {rot}"
    else:
        rot_line = f"🔄 Rotation · {rot}"

    # Passer nearest_htf_dir à telegram_light
    light = telegram_light(session, veto, alerts, gaps["h1"], ghosts, cascade, nearest, volume, opposed, nearest_htf_dir, htf_walls_exist)
    eu = {"Bloc uni": "Bloc EU uni", "Fracture": "Fracture EUR-GBP",
          "Neutre": "Bloc EU neutre", "indisponible": "Bloc EU indisponible"}[coalition(latest["h1"])]
    basket = (f"⚠️ Force fantôme {', '.join(ghosts)}" if ghosts
              else "Panier sain" if basket_available else "Panier indisponible")
    bias = "fond haussier" if direction > 0 else "fond vendeur" if direction < 0 else "neutre"

    lines = [header, f"{light} · {bias}", "⚡ CE QUI SE JOUE :"]
    lines.append(rot_line)
    # B#2 cosmétique: éviter le doublon "Bloc EU · Bloc EU uni"
    eu_line = eu if eu.startswith("Bloc EU") else f"Bloc EU · {eu}"
    lines.append(f"{eu_line} · {basket}")

    if nearest is not None and nearest < CLEARANCE_PIPS:
        # B#2: utiliser nearest_htf_dir pour "Mur collé" (HTF only)
        if nearest_htf_dir is not None and nearest_htf_dir < CLEARANCE_PIPS:
            wall = nearest_htf
            lines.append(f"• Mur collé HTF : {level_label(wall)} → guetter absorption / rejet M5-M1")
        # B#2: si nearest_htf_dir is None (murs HTF existent mais pas dans le sens du biais),
        # NE PAS afficher de "Mur collé" sur un mur opposé
    crosses = []
    for tf in ("m30", "m15"):
        crossed = crossing_age(bars[tf], tf)
        crosses.append(f"{tf.upper()} {crossed}b ({'neuf' if crossed <= 2 else 'installé'})"
                       if crossed is not None else f"{tf.upper()} installé")
    lines.append(f"• Croisements : {' / '.join(crosses)} · {cascade}")
    zones = []
    for tf in ("m30", "m15"):
        force = latest[tf]
        values = (force.get('gbp', 50), force.get('usd', 50))
        if any(value > 70 or value < 30 for value in values):
            zones.append(f"⚡ {tf.upper()} extrême")
        elif any(65 <= value <= 70 or 30 <= value <= 35 for value in values):
            zones.append(f"🔸 {tf.upper()} approche")
        else:
            zones.append(f"{tf.upper()} marge")

    # B#6: gap M5 arrondi pour affichage — round(g) - round(u) pour cohérence curve_line
    m5_gap = gaps["m5"]
    m5_forces = latest["m5"] if "m5" in latest else {}
    g_val = m5_forces.get("gbp")
    u_val = m5_forces.get("usd")
    if g_val is not None and u_val is not None:
        m5_gap_rounded = round(g_val) - round(u_val)
    else:
        m5_gap_rounded = round(m5_gap) if m5_gap is not None else None

    # B#9: éradiquer "M5 Compression" — remplacer par "Vol/Range creux" / "Calme" / "étiré"
    if m5_label == "Compression":
        if m5_gap is not None and abs(m5_gap) >= 25:
            m5_label = f"étiré {m5_gap_rounded:+d}"
        elif m5_gap is not None and abs(m5_gap) < 15:
            m5_label = "Calme"
        else:
            m5_label = "Vol/Range creux"

    lines.append(f"• {' · '.join(zones)} · M5 {m5_label}")
    lines.append("📈 HISTOIRE DES COURBES (3 clôtures · IDENTITÉ TF)")
    lines.extend(radar_rules.curve_line(tf, bars[tf]) for tf in ("w1", *TFS))
    yes, no = telegram_conditions(bars, price, levels, direction, nearest_htf_dir, cascade, vwap)
    if direction:
        no = no.replace("biais invalidé", f"biais {'haussier' if direction > 0 else 'vendeur'} invalidé")
    lines.extend((where, yes, no))
    if weight is not None:
        vwaps = vwaps or {}
        z = UNAVAILABLE if weight.vol_z is None else f"{weight.vol_z:+.1f}σ"
        lines.append(f"📊 VWAP J {fmt(weight.vwap, '.5f')} | LDN {anchored_vwap_label(vwaps, 'vwap_ldn', now)} | NY {anchored_vwap_label(vwaps, 'vwap_ny', now)}\n"
                     f"POC {fmt(weight.poc, '.5f')} · VolZ {z}")
    else:
        lines.append(mobile_volume)
    lines.append(telegram_when(now, calendar))
    return "\n".join(lines)


def atomic_write(path, content):
    path = path.resolve()
    if lens.in_data_dir(path):
        raise ValueError("Écriture interdite dans data/")
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        lens.replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def send_flash(message):
    # Le client existant peut journaliser le corps d'une réponse d'erreur.
    # Masquer ses traces pendant l'appel et n'afficher qu'un statut générique.
    try:
        from scripts import v10_telegram_notifier as notifier

        config_path = notifier.CONFIG_PATH
        logger_disabled = notifier.logger.disabled
        notifier.logger.disabled = True
        try:
            if not config_path.is_file():
                notifier.CONFIG_PATH = lens.PRODUCTION_ROOT / "config" / "telegram.json"
            return notifier.send_telegram(message, notifier.load_telegram_config(), timeout=3)
        finally:
            notifier.CONFIG_PATH = config_path
            notifier.logger.disabled = logger_disabled
    except (Exception, SystemExit):
        return False


def run_cycle(args, *, refresh=True, notify=False, notice=None):
    try:
        with lens.cold_connection(SOURCE_DB) as conn:
            now = datetime.now(UTC)
            end = int(now.timestamp())
            bars = {tf: load_bars(conn, tf, end) for tf in ("w1", *TFS)}
    except (OSError, sqlite3.Error):
        print("Copie froide SQLite indisponible.", file=sys.stderr)
        return 1
    report, telegram = build_report(bars, now)
    if args.dry_run:
        print(report, end="")
        print("\nAperçu Telegram")
        print(telegram)
        return 0
    if refresh:
        try:
            if not args.watch:
                atomic_write(args.out_dir / f"brief_flash_{now:%Y-%m-%d_%H%M}.txt", report)
            atomic_write(args.out_dir / LATEST_NAME, report)
        except (OSError, ValueError):
            print("Écriture de la fiche impossible.", file=sys.stderr)
            return 1
        drive_env = os.environ.get("V10_DRIVE_EXPORTS_DIR")
        drive = args.drive_dir or (Path(drive_env) if drive_env else None)
        if drive is not None:
            try:
                if (args.drive_dir is not None or drive.is_dir()) and drive.resolve() != args.out_dir.resolve():
                    atomic_write(drive / LATEST_NAME, report)
            except (OSError, ValueError):
                print("Copie Drive indisponible.", file=sys.stderr)
    if notice:
        header, rest = telegram.split("\n", 1)
        telegram = f"{header} · {notice}\n{rest}"
    if notify and not send_flash(telegram):
        print("Envoi Telegram indisponible.", file=sys.stderr)
    return 0


def watch_slot(paris, interval):
    if paris.weekday() >= 5:
        return False, False, None
    minute = int(paris.timestamp()) // 60
    refresh = (minute - 1) % interval == 0
    notice = WATCH_NOTICES.get((paris.hour, paris.minute))
    notify = notice is not None or (8 <= paris.hour <= 20 and paris.minute == 1)
    return refresh, notify, notice


@contextmanager
def radar_journal_lock(directory):
    """Un seul veilleur Radar peut faire évoluer le journal à la fois."""
    directory = directory.resolve()
    if lens.in_data_dir(directory):
        raise ValueError("Écriture interdite dans data/")
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "radar_balises.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def radar_events():
    return [stamp for event in news.load_ledger() if event.get("source") != "fixed_window"
            and isinstance(event.get("currency"), str) and isinstance(event.get("impact"), str)
            and news.is_tier1_event(event)
            and (stamp := news.parse_event_time(event.get("event_utc", ""))) is not None]


class RadarWatch:
    def __init__(self, daily_cap, directory):
        from core.v10 import v10_radar_balises as radar

        self.module = radar
        self.engine = radar.Radar(daily_cap)
        self.directory = directory
        self.cursor = None

    def journal(self, day):
        return self.directory / f"radar_balises_{day.isoformat()}.jsonl"

    def cycle(self, slot):
        # La minute précédente laisse au Bridge le temps de publier la clôture.
        close = slot - timedelta(minutes=1)
        end = int(close.timestamp())
        # Une clôture M5 manquée reste à traiter lors du rattrapage.
        if (self.cursor is not None and self.engine.armed_until is None and close.minute % 5 != 0
                and self.cursor // 300 == end // 300):
            self.cursor = end
            return 0
        try:
            with lens.cold_connection(SOURCE_DB) as conn:
                bars = {tf: load_bars(conn, tf, end, radar=True)
                        for tf in self.module.RADAR_TFS}
            events = radar_events()
            engine = deepcopy(self.engine)
            start = end if self.cursor is None else self.cursor + 60
            journal = self.journal(close.date())
            existing = journal.read_bytes() if journal.exists() else b""
            if self.cursor is None:
                list(engine.scan(bars, end - 3 * 3600, end - 60, events, emit_after=end))
                yesterday = self.journal(close.date() - timedelta(days=1))
                prior = yesterday.read_bytes() if yesterday.exists() else b""
                last = None
                valid_today = []
                for path, content in ((yesterday, prior), (journal, existing)):
                    for number, line in enumerate(content.split(b"\n"), 1):
                        if not line.strip():
                            continue
                        try:
                            decoded = line.decode("utf-8")
                            record = json.loads(decoded)
                            stamp = int(datetime.fromisoformat(record["at_utc"]).timestamp())
                            if last is not None and stamp < last:
                                raise ValueError("Ordre des balises invalide")
                            engine.remember(record)
                        except (AttributeError, KeyError, OSError, TypeError, ValueError, OverflowError):
                            print(f"Radar : ligne ignorée ({path.name}:{number}).", file=sys.stderr)
                            continue
                        last = stamp
                        if path == journal:
                            valid_today.append(line)
                existing = b"\n".join(valid_today)
                if last is not None:
                    start = min(end, last + 60) if last < end else last + 60
            # Rattraper l'état M5 sans republier les minutes antérieures au démarrage.
            blocked = self.module.hygiene(slot, events)
            emit_after = end + 60 if blocked else end if self.cursor is None else start
            emitted = list(engine.scan(bars, start, end, events, emit_after=emit_after))
            if blocked:
                engine.disarm()
            if emitted:
                lines = "".join(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"
                                for record in emitted)
                if existing and not existing.endswith(b"\n"):
                    existing += b"\n"
                atomic_write(journal, existing.decode("utf-8", errors="replace") + lines)
            self.engine = engine
            self.cursor = end
        except (OSError, sqlite3.Error, ValueError):
            print("Cycle Radar indisponible.", file=sys.stderr)
            return 1
        for record in emitted:
            if not send_flash(self.module.telegram(record)):
                print("Envoi Telegram Radar indisponible.", file=sys.stderr)
        return 0


def watch(args):
    if not getattr(args, "enable_balises", False):
        return watch_loop(args)
    try:
        with radar_journal_lock(args.out_dir):
            return watch_loop(args, RadarWatch(args.balises_daily_cap, args.out_dir))
    except (OSError, ValueError, KeyError):
        print("Veille Radar indisponible (journal ou fuseau horaire).", file=sys.stderr)
        return 1


def watch_loop(args, radar=None):
    last_slot = None
    try:
        while True:
            slot = datetime.now(UTC).replace(second=0, microsecond=0)
            paris = news.paris_time(slot)
            refresh, notify, notice = watch_slot(paris, args.interval_min)
            if args.once:
                if paris.weekday() >= 5:
                    return 0
                result = run_cycle(args, notify=notify, notice=notice)
                radar_result = radar.cycle(slot) if radar is not None else 0
                return result or radar_result
            radar_due = radar is not None and paris.weekday() < 5
            if (refresh or notify or radar_due) and (last_slot is None or slot > last_slot):
                last_slot = slot
                if refresh or notify:
                    run_cycle(args, refresh=refresh, notify=notify, notice=notice)
                if radar_due:
                    radar.cycle(slot)
            next_minute = slot + timedelta(minutes=1)
            time.sleep(max(0, (next_minute - datetime.now(UTC)).total_seconds()))
    except KeyboardInterrupt:
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=EXPORT_DIR)
    parser.add_argument("--drive-dir", type=Path)
    parser.add_argument("--send-telegram", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--watch", action="store_true", help="Actualise la fiche et publie aux créneaux Paris")
    parser.add_argument("--interval-min", type=int, default=15, help="Minutes entre deux actualisations en veille")
    parser.add_argument("--once", action="store_true", help="Exécute un seul cycle de veille en semaine")
    parser.add_argument("--enable-balises", action="store_true", help="Active les balises Radar en veille")
    parser.add_argument("--balises-daily-cap", type=int, default=DEFAULT_DAILY_CAP, help="Plafond Radar par jour UTC")
    args = parser.parse_args(argv)
    if args.interval_min < 1:
        parser.error("--interval-min doit être positif")
    if args.once and not args.watch:
        parser.error("--once nécessite --watch")
    if args.enable_balises and not args.watch:
        parser.error("--enable-balises nécessite --watch")
    if args.balises_daily_cap < 1:
        parser.error("--balises-daily-cap doit être positif")
    if args.watch and not args.dry_run:
        return watch(args)
    return run_cycle(args, notify=args.send_telegram)


if __name__ == "__main__":
    sys.exit(main())
