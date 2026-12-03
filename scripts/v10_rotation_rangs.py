#!/usr/bin/env python3
"""Rotation des rangs GBP/USD V2.1, en observation seule."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
import sys
from bisect import bisect_right
from datetime import date, datetime, time, timedelta, timezone
from html import escape
from itertools import combinations
from pathlib import Path
from statistics import median
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.v10.v10_cortex_observer import MacroTagCache, observer_ledger_path
from core.v10.v10_db_lens import (
    CURRENCIES, TF_SECONDS, cold_connection, default_source_db, in_data_dir,
    load_bars, paris_time, replace_with_retry,
)

UTC = timezone.utc
EXPORT_DIR = Path("D:/Backup_V10/export_froid")
TARGET_TFS = TF_ORDER = ("d1", "h4", "h1", "m30", "m15", "m5")
TF_LABELS = {tf: tf.upper() for tf in TF_ORDER}
BLOCKS = {
    "COM": ("aud", "nzd", "cad"),
    "HAV": ("jpy", "chf"),
    "EUR": ("eur", "gbp"),
    "NA": ("usd", "cad"),
}
MT4_COLORS = {
    "jpy": "#c084fc", "usd": "#00e5ff", "cad": "#facc15", "gbp": "#ff7b00",
    "chf": "#94a3b8", "nzd": "#3b82f6", "aud": "#ef4444", "eur": "#22c55e",
}
LOGIT_CLAMP_MIN = 2.0
LOGIT_CLAMP_MAX = 98.0
WINDOW = 20
EPSILON = 1e-9
TIER1_WINDOWS_UTC = (
    (datetime(2026, 12, 4, 13, 15, tzinfo=UTC), datetime(2026, 12, 4, 14, 30, tzinfo=UTC)),
)
LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")


def m5_session(stamp: int) -> str:
    """Souveraineté M5 sur les horloges civiles réelles, fix et rollover prioritaires."""
    end = datetime.fromtimestamp(stamp, UTC)
    london = end.astimezone(LONDON).time()
    new_york = end.astimezone(NEW_YORK).time()
    if time(15, 45) <= london < time(16, 5):
        return "WMR_FIX"
    if time(16) <= new_york < time(18):
        return "ROLLOVER"
    if time(8) <= london < time(10):
        return "PRUDENCE_OPEN_LDN"
    if time(10) <= london < time(12):
        return "MI_LDN · SOUVERAIN"
    if time(7) <= london < time(8):
        return "PRE_LDN · CONDITIONNEL"
    if time(12) <= london < time(15, 45):
        return "OVERLAP · CONDITIONNEL"
    if london >= time(16, 5) and new_york < time(16):
        return "NY_POSTFIX · MICROSCOPE"
    return "ASIE · HORS_ACTIF"


def m5_alert_eligible(session: str) -> bool:
    return "SOUVERAIN" in session or "CONDITIONNEL" in session


def _basket_view(bar: dict) -> tuple[dict, str | None, bool]:
    """Return (forces, quality, sum8_warn) from 8-currency basket if available, else 2-currency."""
    if "forces_8" in bar:
        return bar["forces_8"], bar["sdi_quality_8"], bar["sum8_warn_8"]
    return bar.get("forces", {}), bar.get("sdi_quality"), bar.get("sum8_warn", False)


SUMMARY_COLUMNS = (
    "date", "tf", "bars", "close", "gbp_rank", "usd_rank", "eur_rank",
    "flux", "events_count", "bar_end_ts", "is_rollover",
)


def logit(value: float) -> float:
    p = max(LOGIT_CLAMP_MIN, min(LOGIT_CLAMP_MAX, value))
    return math.log(p / (100 - p))


def centered_logit(forces: dict[str, float]) -> dict[str, float]:
    logits = {c: logit(forces[c]) for c in CURRENCIES}
    mean = math.fsum(logits.values()) / len(logits)
    # A binary grid preserves an exact zero sum within float precision.
    quantum = 2.0 ** -49
    centered = {c: round((logits[c] - mean) / quantum) * quantum for c in CURRENCIES[:-1]}
    centered[CURRENCIES[-1]] = -math.fsum(centered.values())
    return centered


def get_cold_conn():
    return cold_connection(default_source_db())


def utc_midnight(day: datetime) -> datetime:
    day = day.replace(tzinfo=UTC) if day.tzinfo is None else day.astimezone(UTC)
    return day.replace(hour=0, minute=0, second=0, microsecond=0)


def load_tf_bars(conn: sqlite3.Connection, tf: str, target_date: datetime, *,
                 now_utc: datetime | None = None) -> list[dict]:
    start_day = utc_midnight(target_date).timestamp()
    end_ts = now_utc.timestamp() if now_utc is not None else start_day + 86400
    duration = TF_SECONDS[tf]
    start_ts = end_ts - 30 * duration
    if now_utc is None:
        # Keep the entire replay day, including the warm-up before its first close.
        start_ts = min(start_ts, start_day - 30 * duration)
    bars = load_bars(conn, tf, start_ts, end_ts, full_basket=True)
    filtered = []
    for bar in bars:
        forces, quality, warn = _basket_view(bar)
        if quality in ("ok", "sum8_warn") and len(forces) == len(CURRENCIES):
            # Create a lightweight copy with 8-currency forces for downstream pipeline
            if "forces_8" in bar:
                bar = dict(bar, forces=dict(forces), sdi_quality=quality, sum8_warn=warn)
            filtered.append(bar)
    return filtered


def scaled_mad(values: list[float]) -> float:
    if not values:
        return 0.0
    center = median(values)
    return 1.4826 * median(abs(value - center) for value in values)


def compute_ranks(forces: dict[str, float]) -> dict[str, int]:
    return {c: rank for rank, c in enumerate(sorted(forces, key=forces.get, reverse=True), 1)}


def update_hysteresis_ranks(prev_order: list[str], lc: dict[str, float], delta_h: float) -> list[str]:
    order = prev_order.copy()
    for _ in range(len(order) - 1):
        swapped = False
        for i in range(len(order) - 1):
            hi, lo = order[i:i + 2]
            if lc[lo] - lc[hi] > delta_h:
                order[i:i + 2] = [lo, hi]
                swapped = True
        if not swapped:
            break
    return order


def detect_gbpusd_flux(velocity: dict[str, float], previous_energy: list[float]) -> dict:
    dominant, second, *_ = sorted(CURRENCIES, key=lambda c: abs(velocity[c]), reverse=True)
    energy = math.fsum(v * v for v in velocity.values())
    rms = math.sqrt(energy)
    threshold = (median(previous_energy) + 1.5 * scaled_mad(previous_energy)
                 if len(previous_energy) == WINDOW else None)
    energy_ok = threshold is not None and rms >= threshold
    total = energy + EPSILON
    max_share = velocity[dominant] ** 2 / total
    ratio = abs(velocity[dominant]) / (abs(velocity[second]) + EPSILON)
    concentration = math.fsum((v * v / total) ** 2 for v in velocity.values())
    gbp, usd = velocity["gbp"], velocity["usd"]
    pair_energy = gbp * gbp + usd * usd
    balance = -2 * gbp * usd / (pair_energy + EPSILON)
    share = pair_energy / total
    domestic = dominant in ("gbp", "usd")
    solo = energy_ok and ((max_share >= 0.58 and ratio >= 2.0) or max_share >= 0.68)
    if solo:
        regime = "SOLO_ENDOGENE" if domestic else "SOLO_EXOGENE"
    elif balance >= 0.50 and share >= 0.45:
        regime = "DUEL_PUR_GU"
    elif balance <= -0.25 and not domestic:
        regime = "DERIVE_PARALLELE"
    else:
        regime = "ROTATION_COALITION"
    return dict(regime=regime, dom=dominant, E_rms=rms, E_threshold=threshold,
                E_rms_ok=energy_ok, E_tot=total, E_max=max_share, R12=ratio,
                N_eff=1 / concentration if concentration else 0.0,
                B_GU=balance, S_GU=share, is_solo=solo, flux_GU=gbp - usd)


def rank_concordance(left: dict[str, int], right: dict[str, int]) -> tuple[float, float]:
    n = len(CURRENCIES)
    squared = sum((left[c] - right[c]) ** 2 for c in CURRENCIES)
    rho = 1 - 6 * squared / (n * (n * n - 1))
    pairs = list(combinations(CURRENCIES, 2))
    discordant = sum((left[a] - left[b]) * (right[a] - right[b]) < 0 for a, b in pairs)
    return rho, 1 - 2 * discordant / len(pairs)


def session_calendar() -> MacroTagCache | None:
    path = observer_ledger_path()
    # Read a single ledger snapshot for the whole replay or live invocation.
    return MacroTagCache(path, poll_sec=math.inf) if Path(path).is_file() else None


def classify_compartment(bar_end_ts: int, calendar: MacroTagCache | None = None) -> str:
    end = datetime.fromtimestamp(bar_end_ts, UTC).astimezone(LONDON)
    if (time(15, 30) <= end.time() < time(16, 30)
            or any(start <= end < stop for start, stop in TIER1_WINDOWS_UTC)
            or (calendar is not None and calendar.get_macro_tag(bar_end_ts) == "TIER1")):
        return "C"
    if end.date() == date(2026, 11, 27) or not time(7) <= end.time() < time(17):
        return "B"
    return "A"


def block_metrics(lc: dict, velocity: dict, history: list[dict], balance: float) -> dict:
    result = {}
    for block, members in BLOCKS.items():
        level = math.fsum(lc[c] for c in members) / len(members)
        acc = brake = relay = None
        if len(history) >= 2:
            previous = history[-1]["blocks"][block]["lvl_B"]
            earlier = history[-2]["blocks"][block]["lvl_B"]
            acc = (level - previous) - (previous - earlier)
            brake = max(0.0, -previous * acc) * (abs(previous) >= 0.85)
            relay = brake * abs(velocity["gbp"] - velocity["usd"]) * max(0.0, balance)
        result[block] = dict(lvl_B=level, acc_B=acc, brake_B=brake, Relay=relay)
    return result


def compute_variations(bars: list[dict], tf: str, *, calendar: MacroTagCache | None = None) -> list[dict]:
    """Calcule l'état causal de chaque clôture dans son propre TF."""
    history = []
    order = []
    for bar in bars:
        forces = bar["forces"]
        lc = centered_logit(forces)
        offsets = {}
        for lag in (1, 3):
            previous = history[-lag] if len(history) >= lag else None
            offsets[f"dLc_{lag}b"] = (
                {c: lc[c] - previous["Lc"][c] for c in CURRENCIES} if previous else None
            )
            offsets[f"var_{lag}b_raw"] = (
                {c: forces[c] - previous["forces"][c] for c in CURRENCIES} if previous else None
            )
        velocity = offsets["dLc_1b"]
        trailing = [row for row in history[-WINDOW:] if row["dLc_1b"] is not None]
        flux = detect_gbpusd_flux(velocity or dict.fromkeys(CURRENCIES, 0.0),
                                  [row["E_rms"] for row in trailing])
        vectors = [row["dLc_1b"] for row in trailing]
        if velocity is not None:
            vectors = (vectors + [velocity])[-WINDOW:]
        sigma = scaled_mad([v for vector in vectors for v in vector.values()])
        delta_h = max(0.16, 1.5 * sigma)
        order = update_hysteresis_ranks(order, lc, delta_h) if order else list(compute_ranks(lc))
        ranks = {c: rank for rank, c in enumerate(order, 1)}
        concordance = {}
        for lag in (1, 3):
            rho, tau = rank_concordance(ranks, history[-lag]["ranks"]) if len(history) >= lag else (None, None)
            concordance.update({f"rho_S_{lag}b": rho, f"tau_K_{lag}b": tau,
                                f"jump_flag_{lag}b": tau - rho if tau is not None else None})
        stamp = bar["bar_end_ts"]
        blocks = block_metrics(lc, velocity, history, flux["B_GU"])
        history.append(dict(
            tf=tf.upper(), bar_end_ts=stamp, close=bar["close"], forces=forces, ranks=ranks, Lc=lc,
            spread_points=bar.get("spread_points"), is_rollover=bool(bar.get("is_rollover")),
            ts_paris=paris_time(datetime.fromtimestamp(stamp, UTC)).strftime("%Y-%m-%d %H:%M %Z"),
            compartment=classify_compartment(stamp, calendar), sigma_dL=sigma, delta_h=delta_h, blocks=blocks,
            decouplage_GE=velocity["gbp"] - velocity["eur"] if velocity is not None else None,
            rho_S_D1_H4=None, rho_S_H4_H1=None, tau_K_D1_H4=None, tau_K_H4_H1=None,
            observe_only=True, **offsets, **flux, **concordance,
        ))
        history[-1]["sum8_warn"] = not 350 <= math.fsum(forces.values()) <= 450
        if tf.lower() == "m5":
            history[-1]["session_m5"] = m5_session(stamp)
    return history


def align_concordance(histories: dict[str, list[dict]]) -> None:
    for higher, lower in (("d1", "h4"), ("h4", "h1")):
        upper = histories.get(higher, [])
        times = [bar["bar_end_ts"] for bar in upper]
        suffix = f"{higher.upper()}_{lower.upper()}"
        for bar in histories.get(lower, []):
            i = bisect_right(times, bar["bar_end_ts"]) - 1
            if i >= 0:
                rho, tau = rank_concordance(bar["ranks"], upper[i]["ranks"])
                bar[f"rho_S_{suffix}"] = rho
                bar[f"tau_K_{suffix}"] = tau


def birth_cluster(forces: dict[str, float]) -> list[tuple[str, float]]:
    candidates = sorted(((c, v) for c, v in forces.items() if 35 <= v <= 65),
                        key=lambda item: item[1])
    start = 0
    best = []
    for end, (_, value) in enumerate(candidates):
        while value - candidates[start][1] > 4.0:
            start += 1
        if end - start + 1 > len(best):
            best = candidates[start:end + 1]
    return best if len(best) >= 3 else []


def detect_ordinal_events(history: list[dict], tf: str) -> list[dict]:
    events = []
    for i, bar in enumerate(history):
        ranks = bar["ranks"]
        details = []
        if i >= 1:
            previous = history[i - 1]["ranks"]
            for c in CURRENCIES:
                if ranks[c] < previous[c]:
                    details.append(dict(type="DEPASSEMENT_RANG", key=c, currency=c.upper(),
                                        rank_before=previous[c], rank_after=ranks[c],
                                        force_diff=bar["var_1b_raw"][c]))
        if i >= 6:
            earlier = history[i - 6]["ranks"]
            for c in CURRENCIES:
                change = earlier[c] - ranks[c]
                if abs(change) >= 3:
                    details.append(dict(type="ESCALIER_RANG", key=c, currency=c.upper(),
                                        direction="HAUSSE" if change > 0 else "BAISSE",
                                        places=abs(change), window_bars=6, rank_start=earlier[c],
                                        rank_end=ranks[c]))
        cluster = birth_cluster(bar["forces"])
        if cluster:
            currencies = sorted(c.upper() for c, _ in cluster)
            details.append(dict(type="NOEUD_NAISSANCE", key="/".join(currencies),
                                passive_only=True,
                                currencies=currencies, cluster_forces=dict(cluster),
                                spread_pts=cluster[-1][1] - cluster[0][1]))
        if i >= 3:
            earlier = history[i - 3]
            price_move = bar["close"] - earlier["close"]
            rank_move = earlier["ranks"]["gbp"] - ranks["gbp"]
            if abs(rank_move) >= 2 and price_move * rank_move < 0:
                direction = "PRIX_HAUSSE_RANG_BAISSE" if price_move > 0 else "PRIX_BAISSE_RANG_HAUSSE"
                details.append(dict(type="DIVERGENCE_PRIX_RANG_GBP", key="gbp",
                                    direction=direction, price_change_pips=price_move * 10000,
                                    rank_change=rank_move, price_before=earlier["close"],
                                    rank_gbp_now=ranks["gbp"], rank_gbp_before=earlier["ranks"]["gbp"]))
        if i >= 1 and bar["regime"] != history[i - 1]["regime"]:
            details.append(dict(type="BASCULE_REGIME", key=bar["regime"],
                                regime_before=history[i - 1]["regime"]))
        events.extend({**bar, **event} for event in details)
    return events


def prices_by_close(conn, start_ts, end_ts):
    result = {}
    for tf in ("m1", "m5"):
        bars = [bar for bar in load_bars(conn, tf, start_ts, end_ts)
                if bar["high"] is not None and bar["low"] is not None]
        result[tf] = ([bar["bar_end_ts"] for bar in bars], bars)
    return result


def compute_mfe_mae_gbpusd(event: dict, price_bars: dict, horizon: int, *,
                           fallback_spread_points: float = 0.0) -> tuple[float | None, float | None]:
    flux = event["flux_GU"]
    if flux == 0:
        return None, None
    start = event["bar_end_ts"]
    for tf in ("m1", "m5"):
        timestamps, bars = price_bars[tf]
        forward = bars[bisect_right(timestamps, start):bisect_right(timestamps, start + horizon)]
        if forward:
            high = max(bar["high"] for bar in forward)
            low = min(bar["low"] for bar in forward)
            price = event["close"]
            up, down = (high - price) * 10000, (price - low) * 10000
            favorable, adverse = (up, down) if flux > 0 else (down, up)
            spread_points = event.get("spread_points")
            half_spread = 0.05 * (fallback_spread_points if spread_points is None else spread_points)
            return max(0.0, favorable - half_spread), max(0.0, adverse - half_spread)
    return None, None


def replay_event(event, prices, accepted, *, fallback_spread_points=0.0):
    result = event.copy()
    start = event["bar_end_ts"]
    for minutes in (30, 60):
        horizon = minutes * 60
        key = (event["tf"], event["type"], event["key"], horizon)
        last = accepted.get(key)
        mfe = mae = None
        if last is None or start - last >= horizon:
            mfe, mae = compute_mfe_mae_gbpusd(event, prices, horizon,
                                               fallback_spread_points=fallback_spread_points)
            if mfe is not None:
                accepted[key] = start
        result[f"mfe_{minutes}m_pips"] = mfe
        result[f"mae_{minutes}m_pips"] = mae
    return result


def collect_day(conn, target_date, *, now_utc=None, calendar=None):
    histories = {}
    for tf in TARGET_TFS:
        bars = (load_tf_bars(conn, tf, target_date) if now_utc is None
                else load_tf_bars(conn, tf, target_date, now_utc=now_utc))
        histories[tf] = compute_variations(bars, tf, calendar=calendar)

    align_concordance(histories)
    start = utc_midnight(target_date).timestamp()
    end = start + 86400
    results = {}
    for tf, history in histories.items():
        visible = [bar for bar in history if start <= bar["bar_end_ts"] < end]
        events = [event for event in detect_ordinal_events(history, tf)
                  if start <= event["bar_end_ts"] < end]
        results[tf] = {"history": visible, "events": events,
                       "latest": summary_bar(visible or (history if now_utc is not None else []))}
    return results


def summary_bar(history):
    return next((row for row in reversed(history) if not row["is_rollover"]),
                history[-1] if history else None)


def compact_rotation(bars_by_tf: dict[str, list[dict]]) -> str:
    """Lecture courte, chaque rang Schmitt calculé uniquement dans son TF."""
    REGIME_SHORT = {
        "DUEL_PUR_GU": "DUEL",
        "ROTATION_COALITION": "COAL",
        "SOLO_ENDOGENE": "SOLO_INT",
        "SOLO_EXOGENE": "SOLO_EXT",
        "DERIVE_PARALLELE": "DERIVE",
    }
    parts = []
    for tf in ("h1", "m15", "m5"):
        eligible = []
        for bar in bars_by_tf.get(tf, []):
            forces, quality, warn = _basket_view(bar)
            if quality in ("ok", "sum8_warn", None) and len(forces) == len(CURRENCIES) and bar.get("bar_end_ts") is not None:
                # Create lightweight copy with full 8-currency forces to avoid KeyError in compute_variations
                eligible.append({**bar, "forces": dict(forces), "sdi_quality": quality, "sum8_warn": warn})
        if not eligible:
            last_bar = bars_by_tf.get(tf, [])[-1:]
            session = f" · {m5_session(last_bar[0]['bar_end_ts'])}" if tf == "m5" and last_bar else ""
            parts.append(f"{tf.upper()} —{session}")
            continue
        row = compute_variations(eligible[-30:], tf)[-1]
        leader = min(row["ranks"], key=row["ranks"].get).upper()
        regime_short = REGIME_SHORT.get(row['regime'], row['regime'])
        item = (f"{tf.upper()} {regime_short} · {leader}#1"
                f" G#{row['ranks']['gbp']} U#{row['ranks']['usd']}")
        if tf == "h1":
            item += f" · E#{row['ranks']['eur']}/G#{row['ranks']['gbp']}"
        if tf == "m5":
            item += f" · {row['session_m5']}"
        parts.append(item)
    return "Rotation · " + " | ".join(parts)


def format_live_txt(all_tf_results: dict, target_date: datetime, mode: str = "live") -> str:
    lines = [f"V10 ROTATION RANGS V2.1 — {target_date:%Y-%m-%d} UTC ({mode})"]
    for tf in TF_ORDER:
        result = all_tf_results.get(tf, {})
        latest = result.get("latest") or summary_bar(result.get("history", []))
        if latest is None:
            continue
        ranks = " ".join(f"{c.upper()}#{r}" for c, r in latest["ranks"].items())
        top = sorted(latest["forces"], key=latest["forces"].get, reverse=True)[:3]
        forces = " > ".join(f"{c.upper()}:{latest['forces'][c]:.1f}" for c in top)
        badge = " | ROLLOVER" if latest["is_rollover"] else ""
        if tf == "m5":
            badge += f" | {latest.get('session_m5', m5_session(latest['bar_end_ts']))}"
        if latest.get("sum8_warn"):
            badge += " | sum8_warn"
        lines.append(f"{tf.upper():<4} | {ranks} | {forces} | {latest['regime']} | {latest['ts_paris']}{badge}")
    if len(lines) == 1:
        lines.append("Aucune clôture admissible.")
    events = sorted((e for result in all_tf_results.values() for e in result["events"]
                     if not e.get("passive_only") and (e["tf"] != "M5" or
                     m5_alert_eligible(e.get("session_m5", "")))),
                    key=lambda e: e["bar_end_ts"], reverse=True)
    if events:
        lines.append("ÉVÉNEMENTS RÉCENTS")
        lines.extend(f"  {e['ts_paris']} {e['tf']} {e['type']} {e.get('currency', '')}".rstrip()
                     for e in events[:8])
    return "\n".join(lines) + "\n"


def generate_svg_bump_chart(tf_history: list[dict], tf: str) -> str:
    if not tf_history:
        return "<p>Aucune clôture admissible.</p>"
    width, height = 900, 400
    left, right, top, bottom = 80, 780, 40, 360
    n_bars = len(tf_history)
    origin = (left + right) / 2 if n_bars == 1 else left
    step_x = (right - left) / max(1, n_bars - 1)

    def y(rank):
        return top + (rank - 1) * (bottom - top) / 7

    parts = [f'<svg viewBox="0.0 0.0 {width:.1f} {height:.1f}" role="img" '
             f'aria-label="Rangs SDI {tf.upper()}">']
    for rank in range(1, 9):
        ordinate = y(rank)
        parts.append(f'<line class="grid" x1="{left:.1f}" x2="{right:.1f}" '
                     f'y1="{ordinate:.1f}" y2="{ordinate:.1f}"/>')
        parts.append(f'<text class="axis" x="{left - 10:.1f}" y="{ordinate + 4:.1f}" '
                     f'text-anchor="end">#{rank}</text>')
    n_ticks = min(6, n_bars)
    for k in range(n_ticks):
        idx = round(k * (n_bars - 1) / max(1, n_ticks - 1))
        x = origin + idx * step_x
        label = paris_time(datetime.fromtimestamp(tf_history[idx]["bar_end_ts"], UTC))
        parts.append(f'<line class="grid" x1="{x:.1f}" x2="{x:.1f}" y1="{top:.1f}" y2="{bottom:.1f}"/>')
        parts.append(f'<text class="axis" x="{x:.1f}" y="{bottom + 20:.1f}" '
                     f'text-anchor="middle">{label:%H:%M}</text>')
    for c, color in MT4_COLORS.items():
        points = [(origin + i * step_x, y(bar["ranks"][c])) for i, bar in enumerate(tf_history)]
        coords = " ".join(f"{x:.1f},{ordinate:.1f}" for x, ordinate in points)
        parts.append(f'<polyline class="line" stroke="{color}" points="{coords}"/>')
        if n_bars <= 30:
            parts.extend(f'<circle cx="{x:.1f}" cy="{ordinate:.1f}" r="3.0" fill="{color}"/>'
                         for x, ordinate in points)
        x, ordinate = points[-1]
        parts.append(f'<text x="{x + 8:.1f}" y="{ordinate + 4:.1f}" fill="{color}">{c.upper()}</text>')
    return "\n".join([*parts, "</svg>"])



EVENT_LABELS = {
    "DEPASSEMENT_RANG": "Dépassement de rang",
    "ESCALIER_RANG": "Escalier de rang",
    "NOEUD_NAISSANCE": "Nœud de naissance",
    "DIVERGENCE_PRIX_RANG_GBP": "Divergence prix/rang GBP",
    "BASCULE_REGIME": "Bascule de régime",
}


def generate_html(all_tf_results: dict, target_date: datetime, mode: str = "live") -> str:
    active_tf = next((tf for tf in TF_ORDER if all_tf_results.get(tf, {}).get("history")), TF_ORDER[0])
    buttons, panels = [], []
    for tf in TF_ORDER:
        result = all_tf_results.get(tf, {})
        history = result.get("history", [])
        selected = tf == active_tf
        buttons.append(f'<button role="tab" id="tab-{tf}" aria-controls="panel-{tf}" '
                       f'aria-selected="{str(selected).lower()}" data-tab="{tf}">{tf.upper()}</button>')
        parts = [f'<section id="panel-{tf}" role="tabpanel" aria-labelledby="tab-{tf}"'
                 f'{"" if selected else " hidden"}>']
        latest = result.get("latest") or summary_bar(history)
        if latest:
            badge = " · ROLLOVER" if latest["is_rollover"] else ""
            parts.append(f'<p><strong>{latest["regime"]}</strong> · {latest["ts_paris"]}{badge}</p>')
        parts.append(generate_svg_bump_chart(history, tf))
        events = result.get("events", [])
        if events:
            parts.append('<ul class="events">')
            for event in reversed(events):
                kind = event["type"]
                css = kind.lower().replace("_", "-")
                key = escape(event.get("currency") or "/".join(event.get("currencies", [])))
                parts.append(f'<li class="event-item {css}">{event["ts_paris"]} · '
                             f'{EVENT_LABELS[kind]} {key}')
                if event.get("passive_only"):
                    parts.append('<span class="badge">(log passif)</span>')
                if mode == "replay" and any(event.get(f"mfe_{m}m_pips") is not None for m in (30, 60)):
                    parts.append('<span class="badge">REPLAY A POSTERIORI</span>')
                    for m in (30, 60):
                        mfe, mae = event[f"mfe_{m}m_pips"], event[f"mae_{m}m_pips"]
                        if mfe is not None:
                            parts.append(f'<span> +{m} min · MFE {mfe:.1f} / MAE {mae:.1f} pips</span>')
                parts.append('</li>')
            parts.append('</ul>')
        panels.append("\n".join([*parts, '</section>']))

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rotation Rangs V10 · {target_date:%Y-%m-%d}</title>
<style>
body {{margin: 2rem auto; max-width: 1030px; padding: 0 1rem; background: #0d1117;
color: #e6edf3; font: 1rem Consolas, monospace}}
button {{padding: .5rem 1rem; background: #161b22; color: inherit; border: 1px solid #474f59; cursor: pointer}}
button[aria-selected="true"] {{border-bottom: 3px solid #00e5ff}}
section {{border: 1px solid #30363d; padding: 1rem}}
svg {{display: block; width: 100%; font-size: 13px}}
.grid {{stroke: #30363d}} .axis {{fill: #adb9c8}} .line {{fill: none; stroke-width: 2}}
.events {{padding: 0; list-style: none; max-height: 24rem; overflow: auto}}
.event-item {{padding: .5rem; border-inline-start: 3px solid; margin: .25rem 0; background: #161b22}}
.event-item.depassement-rang {{border-color: #22c55e}}
.event-item.escalier-rang {{border-color: #facc15}}
.event-item.noeud-naissance {{border-color: #3b82f6}}
.event-item.divergence-prix-rang-gbp {{border-color: #ef4444}}
.event-item.bascule-regime {{border-color: #c084fc}}
.badge {{display: inline-block; font-size: .75rem; color: #facc15; margin-inline: .5rem}}
footer {{margin-top: 1rem; color: #adb9c8}}
</style>
</head>
<body>
<h1>Rotation Rangs V10 · {target_date:%Y-%m-%d}</h1>
<p>{'Replay UTC' if mode == 'replay' else 'Observation live UTC'}</p>
<div role="tablist" aria-label="Timeframes">{''.join(buttons)}</div>
{''.join(panels)}
<footer>V2.1 · Lc [2,98] | Schmitt adaptatif W=20 | 5 régimes orthogonaux</footer>
<script>
document.querySelector('[role="tablist"]').addEventListener('click', event => {{
    const tab = event.target.closest('button[data-tab]');
    if (!tab) return;
    document.querySelectorAll('button[data-tab]').forEach(button => {{
        const active = button === tab;
        button.setAttribute('aria-selected', String(active));
        document.getElementById(button.getAttribute('aria-controls')).hidden = !active;
    }});
}});
</script>
</body>
</html>
"""


def write_atomic(path, write_content):
    path = path.resolve()
    if in_data_dir(path):
        raise ValueError(f"Destination interdite dans data/: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            write_content(stream)
            stream.close()
            replace_with_retry(tmp, path)
        finally:
            stream.close()
            tmp.unlink(missing_ok=True)


def atomic_write(path: Path, content: str) -> None:
    write_atomic(path, lambda stream: stream.write(content))


def atomic_write_csv(path: Path, rows, fieldnames) -> None:
    def write(stream):
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    write_atomic(path, write)


def write_jsonl(path, rows):
    def write(stream):
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")

    write_atomic(path, write)


def replay_rows(results, target_date, prices, accepted, fallback_spread_points):
    for tf in TF_ORDER:
        result = results[tf]
        result["events"] = [replay_event(event, prices, accepted, fallback_spread_points=fallback_spread_points)
                            for event in result["events"]]
        for kind, rows in (("bar", result["history"]), ("event", result["events"])):
            for row in rows:
                yield {**row, "row_type": kind, "replay_date": target_date.date().isoformat()}


def run_live(*, now_utc=None) -> tuple[Path, Path]:
    now_utc = now_utc or datetime.now(UTC)
    with get_cold_conn() as conn:
        results = collect_day(conn, now_utc, now_utc=now_utc, calendar=session_calendar())
    txt = EXPORT_DIR / "rotation_rangs_latest.txt"
    html = EXPORT_DIR / "rotation_rangs_latest.html"
    atomic_write(txt, format_live_txt(results, now_utc))
    atomic_write(html, generate_html(results, now_utc))
    return txt, html


def run_replay_date(target_date: datetime, *, fallback_spread_points=0.0) -> tuple[Path, Path, Path]:
    target_date = utc_midnight(target_date)
    begin = target_date.timestamp()
    with get_cold_conn() as conn:
        results = collect_day(conn, target_date, calendar=session_calendar())
        prices = prices_by_close(conn, begin, begin + 86400 + 3600)
    rows = list(replay_rows(results, target_date, prices, {}, fallback_spread_points))
    stem = EXPORT_DIR / f"rotation_rangs_{target_date:%Y-%m-%d}"
    txt, html, jsonl = (stem.with_suffix(f".{extension}") for extension in ("txt", "html", "jsonl"))
    atomic_write(txt, format_live_txt(results, target_date, "replay"))
    atomic_write(html, generate_html(results, target_date, "replay"))
    write_jsonl(jsonl, rows)
    return txt, html, jsonl


def run_replay_range(start_date: datetime, end_date: datetime, *,
                     fallback_spread_points=0.0) -> tuple[Path, Path]:
    start_date, end_date = utc_midnight(start_date), utc_midnight(end_date)
    if start_date > end_date:
        raise ValueError("La date de début doit précéder la date de fin.")
    current = start_date
    summary = []
    accepted = {}
    calendar = session_calendar()

    def rows(conn, prices):
        nonlocal current
        while current <= end_date:
            results = collect_day(conn, current, calendar=calendar)
            yield from replay_rows(results, current, prices, accepted, fallback_spread_points)
            for tf in TF_ORDER:
                result = results[tf]
                last = result["latest"]
                if last is None:
                    continue
                active_events = [e for e in result["events"] if not e.get("passive_only")]
                summary.append(dict(
                    date=current.date().isoformat(), tf=tf.upper(), bars=len(result["history"]),
                    close=last["close"], gbp_rank=last["ranks"].get("gbp"),
                    usd_rank=last["ranks"].get("usd"), eur_rank=last["ranks"].get("eur"),
                    flux=last["regime"], events_count=len(active_events),
                    bar_end_ts=last["bar_end_ts"], is_rollover=last["is_rollover"],
                ))
            current += timedelta(days=1)

    label = f"{start_date:%Y-%m-%d}_to_{end_date:%Y-%m-%d}"
    jsonl = EXPORT_DIR / f"rotation_rangs_{label}.jsonl"
    summary_path = EXPORT_DIR / f"rotation_rangs_summary_{label}.csv"
    with get_cold_conn() as conn:
        prices = prices_by_close(conn, start_date.timestamp(), end_date.timestamp() + 86400 + 3600)
        write_jsonl(jsonl, rows(conn, prices))
    atomic_write_csv(summary_path, summary, SUMMARY_COLUMNS)
    return jsonl, summary_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="V10 Rotation Rangs V2.1")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="TXT et HTML pour les dernières clôtures")
    mode.add_argument("--replay-date", type=date.fromisoformat, metavar="YYYY-MM-DD")
    mode.add_argument("--replay-range", type=date.fromisoformat, nargs=2, metavar=("START", "END"))
    parser.add_argument("--fallback-spread-points", type=float, default=0.0,
                        help="Spread de repli quand la barre ne fournit aucune valeur (points MT4)")
    args = parser.parse_args(argv)
    fallback = args.fallback_spread_points
    if not math.isfinite(fallback) or fallback < 0:
        parser.error("--fallback-spread-points exige une valeur finie positive ou nulle.")
    try:
        if args.live:
            paths = run_live()
        elif args.replay_date:
            paths = run_replay_date(datetime.combine(args.replay_date, time.min, UTC),
                                    fallback_spread_points=fallback)
        else:
            days = (datetime.combine(day, time.min, UTC) for day in args.replay_range)
            paths = run_replay_range(*days, fallback_spread_points=fallback)
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"[ERREUR] {error}", file=sys.stderr)
        return 1

    for path in paths:
        print(f"[OK] {path} ({path.stat().st_size:,} octets)")
    if paths[0].suffix == ".txt":
        print(paths[0].read_text(encoding="utf-8"), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
