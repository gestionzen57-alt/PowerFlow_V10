#!/usr/bin/env python3
"""Fiche GBPUSD en observation seule, issue d'une copie fraîche de SQLite."""
from __future__ import annotations

import argparse
import math
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.v10 import v10_db_lens as lens
from core.v10.v10_htf_walls import CLEARANCE_PIPS, PIP, HTFWalls
from scripts.v10_cockpit_pack import EXPORT_DIR, deduplicate_bars
from scripts import v10_news_ledger as news

UTC = timezone.utc
SOURCE_DB = lens.SOURCE_DB
TFS = ("d1", "h4", "h1", "m30", "m15", "m5", "m1")
BASKET_TFS = TFS[:5]
TELEGRAM_GAP_TFS = ("h4", "h1", "m30", "m15", "m5")
LATEST_NAME = "brief_flash_latest.txt"
UNAVAILABLE = "—"
SESSIONS = (
    (420, 600, "LONDRES (Fiable)"),
    (600, 720, "MI-LONDRES (TickVol prudent)"),
    (720, 945, "OVERLAP NY (Créneau roi)"),
    (945, 965, "VETO WMR FIX"),
    (965, 1260, "FIN NY (Liquidité décroissante)"),
    (1260, 1380, "VETO ROLLOVER"),
)


def load_bars(conn, tf, end):
    """Applique l'horloge du cockpit et conserve les prix si le SDI est invalide."""
    query = lens._closed_projection(conn, tf)
    if query is None:
        return []
    start = end - lens.HISTORY_DAYS[tf] * 86400
    records = conn.execute(query + " AND bar_time BETWEEN ? AND ?", (lens.SYMBOL, start, end + 7200))
    duration = lens.TF_SECONDS[tf]
    candidates = []
    for record in records:
        row = dict(record)
        raw = lens.epoch(row["bar_time"])
        if raw is None or raw <= 0:
            continue
        created = lens.epoch(row.get("created_at"))
        shifted = row.get("bar_time_utc") is not None or (
            created is not None and raw + duration > created + 120
        )
        stamp = int(raw) - 7200 * shifted
        if start <= stamp and stamp + duration <= end:
            candidates.append(dict(row, _tf=tf, ts_utc=stamp, is_gmt2=int(shifted)))

    bars = []
    for row in deduplicate_bars(candidates):
        forces = {} if tf == "w1" else {c: row.get(f"f_{c}") for c in lens.CURRENCIES}
        bar = lens.make_bar(dict(row, bar_time_utc=row["ts_utc"], forces=forces), tf, live=True)
        if bar is not None:
            bar["is_gmt2"] = row["is_gmt2"]
            bars.append(bar)
    return bars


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
    center = sum(change.values()) / len(change)
    energy = {c: (value - center) ** 2 for c, value in change.items()}
    total = sum(energy.values())
    if not total:
        return None
    pole = max(energy, key=energy.get)
    percent = 100 * energy[pole] / total
    ghost = pole not in {"gbp", "usd"} and percent >= 65
    others = [value for c, value in change.items() if c not in {"gbp", pole}]
    return pole, percent, change["gbp"] - sum(others) / len(others) if ghost else None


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
    return 21 * 3600 <= stamp % 86400 < 23 * 3600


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
    travel = sum(abs(b - a) for a, b in zip(closes, closes[1:]))
    return abs(closes[-1] - closes[0]) / travel if travel else 0.0


def microscope(bars):
    eligible = [bar for bar in bars if not rollover(bar["ts_utc"])]
    if not eligible:
        return "M5 hors rollover · données indisponibles", "Effort/Résultat indisponible"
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
    close_time = datetime.fromtimestamp(current["bar_end_ts"], UTC)
    return (
        f"M5 hors rollover · clôture {close_time:%d/%m %H:%M} UTC · "
        f"SIR {fmt(current_sir)} / médiane 20 {fmt(ref_sir)} · sir_rel {fmt(sir_rel)}",
        f"Effort/Résultat {regime} · vol_rel {fmt(vol_rel)} · rng_rel {fmt(rng_rel)} · KER(3) {fmt(efficiency(eligible))}",
    )


def fmt(value, spec=".2f"):
    return UNAVAILABLE if value is None else format(value, spec)


def wall_lines(bars, now):
    low_tf = max(("m1", "m5"), key=lambda tf: last(bars[tf]).get("bar_end_ts", 0))
    ref = last(bars[low_tf])
    if not ref:
        return ["Murs HTF · clôture M1/M5 indisponible"]
    stamp, price = ref["bar_end_ts"], ref["close"]
    day_start = int(now.timestamp()) // 86400 * 86400
    day_bars = [bar for bar in bars[low_tf] if bar["ts_utc"] >= day_start]
    walls = HTFWalls({"w1": bars["w1"], "d1": bars["d1"], low_tf: day_bars})
    levels = walls.at(stamp, price)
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


def macro_lines(now):
    ledger = news.load_ledger()
    events = []
    alerts = []
    for event in ledger:
        if event.get("source") == "fixed_window":
            continue
        currency, impact = event.get("currency"), event.get("impact")
        if not isinstance(currency, str) or not isinstance(impact, str) or not news.is_tier1_event(event):
            continue
        stamp = news.parse_event_time(event["event_utc"])
        scope = "CORE" if news.resolve_scope(event) == "core_pair" else "BASKET"
        title = " ".join(str(event["title"]).split())
        text = f"{stamp:%H:%M} [{scope}] {currency.upper()} {title}"
        if stamp.date() == now.date():
            events.append((stamp, text))
        if abs(now - stamp) <= timedelta(minutes=5):
            alerts.append((stamp, text))
    day = " · ".join(text for _, text in sorted(events)) or (
        "aucun événement Tier-1 inscrit" if ledger else "registre indisponible ou vide"
    )
    alert = ("ALERTE Tier-1 ±5 min · " + " · ".join(text for _, text in sorted(alerts))
             if alerts else "Aucune alerte Tier-1 ±5 min" if ledger else "Alerte Tier-1 indisponible")
    windows = news.inject_fixed_windows(now) + news.inject_fixed_windows(now + timedelta(days=1))
    active = next((w for w in windows if news.parse_event_time(w["event_utc"]) <= now
                   < news.parse_event_time(w["window_end_utc"])), None)
    upcoming = next(w for w in windows if news.parse_event_time(w["event_utc"]) > now)
    begin = news.parse_event_time(upcoming["event_utc"])
    end = news.parse_event_time(upcoming["window_end_utc"])
    veto = f"Prochain veto fixe · {upcoming['title']} {begin:%d/%m %H:%M}–{end:%H:%M} UTC"
    if active:
        veto = f"Veto en cours · {active['title']} | {veto}"
    return f"Macro du jour (UTC) · {day}", alert, veto


def build_report(bars, now):
    minute = now.hour * 60 + now.minute
    session = next((label for start, stop, label in SESSIONS if start <= minute < stop), "ASIE (Hors actif)")
    paris = news.paris_time(now)
    header = f"Brief Flash V10 · GBPUSD · {now:%Y-%m-%d %H:%M} UTC | {paris:%Y-%m-%d %H:%M} Paris"
    freshness, db_alert = database_freshness(last(bars["m1"]), now)
    walls = wall_lines(bars, now)
    lines = [header, session, freshness, "", *walls, "", "Barres clôturées · heures UTC",
             "TF  | Clôture UTC | Close   | Range(p) | TickVol | G    | U    | E    | G-U   | E-G   | dLogit(G-U)"]
    basket = []
    ghosts = []
    basket_available = False
    for tf in TFS:
        bar = last(bars[tf])
        forces = bar.get("forces", {})
        change = logit_change(bars[tf], tf)
        stamp = datetime.fromtimestamp(bar["bar_end_ts"], UTC).strftime("%d/%m %H:%M") if bar else UNAVAILABLE
        values = (fmt(bar.get("close"), ".5f"), fmt(range_pips(bar), ".1f"),
                  fmt(bar.get("tick_volume"), ".0f"), fmt(forces.get("gbp"), ".1f"), fmt(forces.get("usd"), ".1f"),
                  fmt(forces.get("eur"), ".1f"), fmt(diff(forces, "gbp", "usd"), "+.1f"),
                  fmt(diff(forces, "eur", "gbp"), "+.1f"), fmt(diff(change, "gbp", "usd"), "+.3f"))
        widths = (7, 8, 7, 4, 4, 4, 5, 5, 11)
        columns = " | ".join(f"{value:>{width}}" for value, width in zip(values, widths))
        lines.append(f"{tf.upper():<3} | {stamp:>11} | {columns}")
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
                    ghosts.append(f"{tf.upper()} {currency.upper()} {percent:.1f}%")
                basket.append(label)
    latest = {tf: last(bars[tf]).get("forces", {}) for tf in TFS}
    h1_gap = diff(latest["h1"], "gbp", "usd")
    glue = "indisponible" if h1_gap is None else "ACTIF" if abs(h1_gap) <= 5 else "HORS GLU"
    ages = [extreme_age(bars[tf], tf) for tf in ("m30", "m15")]
    extreme_label = "OUI" if ages[0] else "NON"
    if not latest["m30"]:
        extreme_label = "indisponible"
    ages_label = " / ".join(
        f"{age} barre(s)" if latest[tf] else UNAVAILABLE for tf, age in zip(("m30", "m15"), ages)
    )
    cascade = cascade_status(latest["m30"], latest["h4"])
    glue_line = f"Glu H1 {glue} · Extrême M30 {extreme_label} · Âge M30/M15 {ages_label}"
    cascade_line = f"M30 vs H4 · {cascade}"
    coalition_line = f"EUR-GBP · H1 {coalition(latest['h1'])} · M30 {coalition(latest['m30'])}"
    micro, regime = microscope(bars["m5"])
    macro, alert, veto = macro_lines(now)
    lines.extend(["", "Cascade · OBSERVATION_ONLY", glue_line, cascade_line, "",
                  "Panier · E_max et pôle dominant", " · ".join(basket[:3]), " · ".join(basket[3:]),
                  coalition_line, "",
                  micro, regime, "", macro, alert, veto])
    gap_line = "G-U · " + " / ".join(
        f"{tf.upper()} {fmt(diff(latest[tf], 'gbp', 'usd'), '+.1f')}" for tf in TELEGRAM_GAP_TFS
    )
    telegram_basket = ("FORCE FANTÔME · " + " / ".join(ghosts) if ghosts
                       else "Panier sain" if basket_available else "Panier indisponible")
    telegram = [f"V10 GBPUSD · {now:%H:%M} UTC | {paris:%H:%M} Paris · {session}"]
    if db_alert:
        telegram.append(db_alert)
    telegram.extend([walls[0], gap_line, glue_line, cascade_line, telegram_basket, regime, alert, veto])
    return "\n".join(lines) + "\n", "\n".join(telegram)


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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=EXPORT_DIR)
    parser.add_argument("--drive-dir", type=Path)
    parser.add_argument("--send-telegram", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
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
    try:
        atomic_write(args.out_dir / f"brief_flash_{now:%Y-%m-%d_%H%M}.txt", report)
        atomic_write(args.out_dir / LATEST_NAME, report)
    except (OSError, ValueError):
        print("Écriture de la fiche impossible.", file=sys.stderr)
        return 1
    drive_env = os.environ.get("V10_DRIVE_EXPORTS_DIR")
    drive = args.drive_dir or (Path(drive_env) if drive_env else None)
    if drive is not None:
        try:
            if drive.is_dir() and drive.resolve() != args.out_dir.resolve():
                atomic_write(drive / LATEST_NAME, report)
        except (OSError, ValueError):
            print("Copie Drive indisponible.", file=sys.stderr)
    if args.send_telegram and not send_flash(telegram):
        print("Envoi Telegram indisponible.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
