#!/usr/bin/env python3
"""Generate the standalone GBPUSD closed-bar cockpit."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
import webbrowser
from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path
from statistics import median
from tempfile import NamedTemporaryFile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.v10.v10_cortex_observer import EYE_GUIDE, EyeObserver
from core.v10.v10_db_lens import (
    HISTORY_DAYS, PRODUCTION_ROOT, REPO_ROOT, TF_SECONDS, clock_labels, cold_connection, default_source_db,
    in_data_dir, latest_close, load_bars, replace_with_retry, time_masks,
)
from core.v10.v10_htf_walls import HTFWalls, PIP

EXPORT_DIR = Path("D:/Backup_V10/export_froid")


def default_export_dir():
    configured = os.environ.get("V10_EXPORT_DIR")
    if configured:
        return Path(configured)
    for root in (REPO_ROOT, PRODUCTION_ROOT):
        local = root / "exports/export_froid"
        if local.is_dir():
            return local
    return EXPORT_DIR
UTC = timezone.utc
DAY = 86400
SERIES_TFS = ("h1", "m30", "m15", "m5", "m1")
COLORS = dict(gbp="#ffad6e", usd="#58d9ee", jpy="#e6bbff", chf="#9ddeaa",
              cad="#ffa0ae", eur="#f8de87", aud="#a0a9ce", nzd="#88a8ac")
PRICE_WALLS = ("prev_w1_high", "prev_w1_low", "prev_d1_high", "prev_d1_low",
               "h4_5d_high", "h4_5d_low", "fibo_618_down", "fibo_618_up")
WIDTH, HEIGHT = 900, 155
LEFT, RIGHT = 58, 884
TOP, BOTTOM = 12, 129


def _when(stamp):
    return datetime.fromtimestamp(stamp, UTC).strftime("%H:%M")


def _xy(stamp, start):
    return LEFT + (stamp - start) / DAY * (RIGHT - LEFT)


def _line(values, x, y, color, *, dashed=False, muted=False):
    sections = []
    previous = None
    periods = [b[0] - a[0] for a, b in zip(values, values[1:]) if b[0] > a[0]]
    gap_limit = median(periods) * 1.5 if periods else DAY
    for stamp, value in values:
        if value is None:
            previous = None
            continue
        command = "M" if previous is None or stamp - previous > gap_limit else "L"
        px, py = x(stamp), y(value)
        sections.append(f"{command}{px:.1f},{py:.1f}" if command == "L" else f"M{px:.1f},{py:.1f}h.1")
        previous = stamp
    if not sections:
        return ""
    dash = ' stroke-dasharray="4 4"' if dashed else ""
    opacity = ' opacity=".65"' if muted else ""
    return f'<path d="{" ".join(sections)}" fill="none" stroke="{color}" stroke-width="1.5"{dash}{opacity}/>'


def _scale(lo, hi):
    return lambda value: BOTTOM - (value - lo) / (hi - lo) * (BOTTOM - TOP)


def _chart(title, start, lo, hi, content, *, decimals=0):
    y = _scale(lo, hi)
    grid = []
    for value in (lo, (lo + hi) / 2, hi):
        pos = y(value)
        grid.append(f'<path class="grid" d="M{LEFT},{pos:.2f}H{RIGHT}"/>'
                    f'<text x="{LEFT - 6}" y="{pos + 4:.2f}" text-anchor="end">{value:.{decimals}f}</text>')
    for hour in range(0, 25, 3):
        px = _xy(start + hour * 3600, start)
        grid.append(f'<path class="grid" d="M{px:.2f},{TOP}V{BOTTOM}"/>'
                    f'<text x="{px:.2f}" y="150" text-anchor="middle">{hour:02d}:00</text>')
    return (f'<svg class="chart" viewBox="0 0 {WIDTH} {HEIGHT}" aria-label="{escape(title)}">'
            f'{"".join(grid)}{content}<path class="cursor" d="M0,{TOP}V{BOTTOM}" style="display:none"/></svg>')


def _sessions(start):
    bands = (
        ("is_london_open", "Open Londres", "#2f7a82"),
        ("is_ny_overlap", "Overlap NY", "#665496"),
        ("is_wmr_fix", "VETO WMR Fix", "#b74756"),
        ("is_rollover", "Rollover", "#795641"),
    )
    intervals = []
    masks = [time_masks(start + minute * 60) for minute in range(1440)]
    for key, title, color in bands:
        opening = None
        for minute, mask in enumerate([*masks, {}]):
            if mask.get(key):
                if opening is None:
                    opening = minute
            elif opening is not None:
                intervals.append((opening, minute, title, color))
                opening = None
    output = []
    for first, last, title, color in intervals:
        x1, x2 = (_xy(start + minute * 60, start) for minute in (first, last))
        output.append(f'<rect x="{x1:.2f}" y="{TOP}" width="{x2-x1:.2f}" height="{BOTTOM-TOP}" '
                      f'fill="{color}" opacity=".28"><title>{title}</title></rect>')
    return "".join(output)


def _price_chart(bars, events, walls, start):
    values = [b["close"] for b in bars]
    if not values:
        return '<p class="muted">Aucune clôture M5 pour cette date.</p>'
    if events:
        values.extend(e["close"] for e in events)
    changes = {start, bars[-1]["bar_end_ts"]}
    for tf in ("w1", "d1", "h4"):
        changes.update(end for end in walls.ends[tf] if start < end <= bars[-1]["bar_end_ts"])
    snapshots = [(stamp, walls.at(stamp, bars[0]["close"])) for stamp in sorted(changes)]
    levels = [snapshot[name] for _, snapshot in snapshots for name in PRICE_WALLS if name in snapshot]
    lo, hi = min(values + levels), max(values + levels)
    margin = max((hi - lo) * 0.06, PIP)
    lo, hi = lo - margin, hi + margin
    y = _scale(lo, hi)
    x = lambda stamp: _xy(stamp, start)
    content = [_sessions(start), _line([(b["bar_end_ts"], b["close"]) for b in bars], x, y, "#e7f2ff")]
    for name in PRICE_WALLS:
        color = "#c5a5ff" if name.startswith("fibo") else "#e2cb8c"
        segments = []
        previous = None
        for stamp, snapshot in snapshots:
            value = snapshot.get(name)
            if previous is not None:
                segments.append(f'H{x(stamp):.2f}')
            if value is not None and value != previous:
                command = "V" if previous is not None else f"M{x(stamp):.2f},"
                segments.append(f"{command}{y(value):.2f}")
            previous = value
        if segments:
            content.append(f'<path d="{"".join(segments)}" fill="none" stroke="{color}" '
                           f'stroke-dasharray="5 5" opacity=".8"><title>{name}</title></path>')
    marks = defaultdict(list)
    for index, event in enumerate(events):
        if not event["signature"].startswith("VETO_"):
            marks[event["ts_utc"]].append((index, event))
    for stamp, group in marks.items():
        px = x(stamp)
        center = y(group[0][1]["close"]) - 13
        height = (len(group) - 1) * 15
        top = max(TOP + 8, min(BOTTOM - 8 - height, center - height / 2))
        for slot, (index, event) in enumerate(group):
            py = top + slot * 15
            name = event["signature"].split("_")[0]
            label = f"{name} · {_when(stamp)} UTC · {event['timeframe']}"
            content.append(f'<g class="pin" tabindex="0" role="button" aria-label="{label}" data-event="{index}" '
                           f'transform="translate({px:.1f} {py:.1f})"><title>{label}</title>'
                           f'<rect x="-9" y="-7" width="18" height="14" rx="3"/><text y="3" '
                           f'text-anchor="middle">{name}</text></g>')
    return _chart("GBPUSD M5 et murs HTF", start, lo, hi, "".join(content), decimals=5)


def _bounds_lines(rows, name, x, y, color):
    return "".join(_line([(bar["bar_end_ts"], metrics["quantiles"].get(name, {}).get(p))
                          for bar, metrics in rows], x, y, color, dashed=True, muted=True)
                   for p in ("p10", "p90"))


def _sdi_chart(tf, rows, start):
    if not any(bar["forces"] for bar, _ in rows):
        return '<p class="muted">Aucun SDI exploitable pour cette date.</p>'
    x = lambda stamp: _xy(stamp, start)
    y = _scale(0, 100)
    series = COLORS if tf in {"h1", "m30", "m15"} else {c: COLORS[c] for c in ("gbp", "usd")}
    content = [f'<path class="neutral" d="M{LEFT},{y(50):.1f}H{RIGHT}"/>']
    for currency, color in series.items():
        content.append(_line([(bar["bar_end_ts"], bar["forces"].get(currency)) for bar, _ in rows],
                             x, y, color, dashed=currency not in {"gbp", "usd"}))
        if currency in {"gbp", "usd"}:
            content.append(_bounds_lines(rows, currency, x, y, color))
    legend = " ".join(f'<span style="color:{color}">{c.upper()}</span>' for c, color in series.items())
    return f'<div class="legend">{legend} · P10 / P90 en tirets</div>' + _chart(
        f"SDI {tf.upper()}", start, 0, 100, "".join(content))


def _volume_chart(rows, start):
    if not rows:
        return '<p class="muted">Volume M5 indisponible.</p>'
    x = lambda stamp: _xy(stamp, start)
    volumes = [bar["tick_volume"] or 0 for bar, _ in rows]
    top = max(max(volumes), 1)
    y = _scale(0, top)
    columns = []
    for (bar, _), volume in zip(rows, volumes):
        columns.append(f'<path d="M{x(bar["bar_end_ts"]):.1f},{y(0):.1f}V{y(volume):.1f}"/>')
    content = '<g stroke="#6b9db6" stroke-width="2">' + "".join(columns) + "</g>"
    content += _bounds_lines(rows, "tick_volume", x, y, "#f5ca7a")
    return _chart("Ticks M5 et seuils P10/P90", start, 0, top, content)


def _excursions(event, bars_by_tf, ends):
    """Measure price excursions only when the full horizon is observed."""
    stamp, price = event["ts_utc"], event["close"]
    details = event["details"]
    sig = event["signature"].split("_")[0]
    side = details.get("direction", 0)
    if sig == "S5" and details.get("recross"):
        side = (event["g_u"] > 0) - (event["g_u"] < 0)
    if sig == "S7":
        divergence = details.get("dual_force")
        if divergence:
            side = 1 if divergence["extreme"] == "low" else -1
        elif details.get("repulsion"):
            side = (event["g_u"] > 0) - (event["g_u"] < 0)
    if sig == "VETO":
        side = 0
    result = {}
    for minutes in (30, 60):
        end = stamp + minutes * 60
        for tf, duration in (("m1", 60), ("m5", 300)):
            stamps = ends[tf]
            left, right = bisect_right(stamps, stamp), bisect_right(stamps, end)
            bars = bars_by_tf[tf][left:right]
            if (len(bars) != minutes * 60 // duration or stamps[right - 1] != end or
                    bars[0]["ts_utc"] != stamp or
                    any(b["high"] is None or b["low"] is None for b in bars)):
                continue
            high, low = max(b["high"] for b in bars), min(b["low"] for b in bars)
            up, down = (high - price) / PIP, (price - low) / PIP
            mfe, mae = (up, down) if side > 0 else (down, up)
            magnitudes = (dict(mfe_pips=round(max(0, mfe), 2), mae_pips=round(max(0, mae), 2))
                          if side else dict(up_pips=round(max(0, up), 2), down_pips=round(max(0, down), 2)))
            result[f"+{minutes}m"] = dict(magnitudes, source=tf.upper())
            break
    return result


def _trajectory(tf, bars, walls, stamp):
    end = bisect_right([bar["bar_end_ts"] for bar in bars], stamp)
    recent = bars[max(0, end - 4):end]
    name = {"w1": "Murs hebdomadaires", "d1": "Fond journalier", "h4": "Cadre et inertie"}[tf]
    if not recent:
        body = "Clôture indisponible"
    else:
        latest = recent[-1]
        prefix = {"w1": "prev_w1", "d1": "prev_d1", "h4": "h4_5d"}[tf]
        bounds = [walls.get(prefix + "_low"), walls.get(prefix + "_high")]
        steps = " → ".join(f'{bar["close"]:.5f}' for bar in recent)
        body = f'<p class="steps">{steps}</p>'
        if all(value is not None for value in bounds):
            body += f"<p>Bas / haut <b>{bounds[0]:.5f} / {bounds[1]:.5f}</b></p>"
        if tf != "w1" and all(c in latest["forces"] for c in ("gbp", "usd")):
            forces = latest["forces"]
            body += f'<p>GBP–USD <b>{forces["gbp"] - forces["usd"]:+.1f}</b> · {latest["sdi_quality"]}</p>'
    if tf == "w1":
        badge = ("SDI W1 réservé · vue prix/murs" if recent and recent[-1]["sdi_quality"] == "ok" else
                 "SDI W1 désactivé warmup<600")
        body += f'<small>{escape(badge)}</small>'
    return f'<section><h2>{tf.upper()} <span>{name}</span></h2>{body}</section>'


def _carnet(events, target):
    lines = [f"# CARNET_EXEMPLES_LECTURE · {target.isoformat()}", "", "GBPUSD · OBSERVATION_ONLY", ""]
    for event in events:
        sig = event["signature"]
        wall = event.get("dist_mur_pips")
        distance = f"{wall:.1f} pips" if wall is not None else "indisponible"
        lines.extend((f"## {_when(event['ts_utc'])} UTC · {sig}", "",
                      f"- GBP–USD {event['g_u']:+.1f} | Mur {distance}",
                      f"- Empreinte `{json.dumps(event['details'], ensure_ascii=False)}`"))
        if event.get("excursions"):
            lines.append(f"- Excursions `{json.dumps(event['excursions'], ensure_ascii=False)}`")
        lines.append("")
    return "\n".join(lines)


STYLE = """
:root{color-scheme:dark;--base:#0b141f;--panel:#132131;--line:#304258;--ink:#f2f6fa;--muted:#a9bbcc}
*{box-sizing:border-box}body{margin:0;background:var(--base);color:var(--ink);font:15px/1.45 system-ui,sans-serif}
main{max-width:1510px;margin:auto;padding:20px}header,.toolbar,.clocks,.legend{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header{justify-content:space-between}h1{font-size:clamp(23px,3vw,34px);margin:0}h2{font-size:17px;margin:0 0 8px}h3{margin:12px 0 6px;font-size:15px}
h2 span,small,p.muted{color:var(--muted)}p{margin:6px 0}.clocks{color:var(--muted);font-variant-numeric:tabular-nums}
section,aside{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:13px;min-width:0}
.sas,.cards{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px;margin:13px 0}.cards{grid-template-columns:repeat(3,minmax(0,1fr))}
.sas small{display:block}.sas strong{font-size:17px}.active{color:#ffb4a3}.clear{color:#9ae3bf}.steps{font-variant-numeric:tabular-nums}
.workspace{display:grid;grid-template-columns:minmax(0,3fr) minmax(270px,1fr);gap:10px}.panels{display:grid;gap:10px;align-content:start}
aside{align-self:start;position:sticky;top:10px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;max-height:300px;overflow:auto}
button,select{background:#1b334a;color:var(--ink);border:1px solid #536e87;border-radius:5px;padding:6px 10px;cursor:pointer;font:inherit}
:focus-visible{outline:2px solid #ffcf91;outline-offset:3px}.chart{width:100%;display:block}.chart text{fill:var(--muted);font:10px system-ui}
.grid{stroke:#314355;stroke-width:.7}.neutral{stroke:#7e8d9f;stroke-dasharray:3 3}.cursor{stroke:#e4edf7;stroke-dasharray:3 3;pointer-events:none}
.pin{cursor:pointer}.pin rect{fill:#344261;stroke:#e7c787}.pin text{fill:#fff;font-size:9px;font-weight:bold}.legend,.muted{color:var(--muted);font-size:13px}
@media(max-width:850px){.workspace{grid-template-columns:1fr}aside{position:static}.sas{grid-template-columns:repeat(2,1fr)}}
@media(max-width:540px){main{padding:10px}.cards{grid-template-columns:1fr}}
"""
SCRIPT = """
const events = JSON.parse(document.getElementById('events').textContent);
const guide = JSON.parse(document.getElementById('guide').textContent);
const carnet = document.getElementById('carnet').value;
const feedback = document.getElementById('feedback');
const output = document.getElementById('inspection');
const paris = new Intl.DateTimeFormat('fr-FR',{timeZone:'Europe/Paris',hour:'2-digit',minute:'2-digit'});
const utcTime = ms => new Date(ms).toISOString().slice(11,16);
function clocks(stamp) {
  const ms = stamp * 1000;
  return utcTime(ms) + ' UTC | ' + paris.format(ms) + ' Paris | ' + utcTime(ms + 7200000) + ' MT4 GMT+2';
}
function openEvent(index) {
  if (index === '') return;
  const item = events[index];
  if (!item) return;
  const veto = item.signature === 'VETO_CONTRADICTION_EURGBP';
  const fallback = [veto ? 'Le croisement GBP–USD est contredit par EUR–GBP.' : 'Congestion du duel H1.', 'Lecture contextuelle.'];
  const [why, trap] = guide[item.signature.split('_')[0]] || fallback;
  const heading = document.createElement('h3');
  heading.textContent = item.signature;
  const context = document.createElement('p');
  const time = clocks(item.ts_utc);
  const wall = item.dist_mur_pips === null ? 'indisponible' : item.dist_mur_pips.toFixed(1) + ' pips · ' + item.nearest_wall_name;
  context.textContent = item.timeframe + ' · Clôture ' + time + ' · GBP–USD ' + item.g_u.toFixed(1) + ' · Mur ' + wall;
  const opening = document.createElement('p');
  opening.textContent = 'Ouverture · ' + clocks(item.bar_open_ts);
  const explanation = document.createElement('p');
  explanation.textContent = 'Pourquoi ça paie · ' + why;
  const caution = document.createElement('p');
  caution.textContent = 'Piège qui tue le motif · ' + trap;
  const details = document.createElement('pre');
  details.textContent = JSON.stringify(item.details, null, 2);
  const excursions = document.createElement('p');
  const measurements = Object.entries(item.excursions || {}).map(([h,v]) => {
    const values = 'mfe_pips' in v ? 'MFE ' + v.mfe_pips + ' / MAE ' + v.mae_pips : '↑ max ' + v.up_pips + ' / ↓ max ' + v.down_pips;
    return h + ' ' + values + ' pips (' + v.source + ')';
  });
  excursions.textContent = 'Excursions historiques · ' + (measurements.join(' · ') || 'horizon complet indisponible');
  output.replaceChildren(heading, context, opening, explanation, caution, details, excursions);
  document.getElementById('event-select').value = String(index);
}
for (const pin of document.querySelectorAll('.pin')) {
  pin.addEventListener('click', () => {openEvent(pin.dataset.event); output.scrollIntoView({block:'nearest'});});
  pin.addEventListener('keydown', e => { if (['Enter',' '].includes(e.key)) { e.preventDefault(); openEvent(pin.dataset.event); output.scrollIntoView({block:'nearest'}); } });
}
document.getElementById('event-select').addEventListener('change', e => openEvent(e.target.value));
document.getElementById('pin-filter').addEventListener('change', e => {
  for (const pin of document.querySelectorAll('.pin')) {
    const item = events[pin.dataset.event];
    const micro = item.timeframe === 'M5' || item.timeframe === 'M1';
    const mode = e.target.value;
    const visible = mode === 'all' || (mode === 'htf' && !micro) ||
                    (mode === 'micro' && micro) || (mode === 'clear' && !item.details.blocked_by_wall);
    pin.style.display = visible ? '' : 'none';
  }
});
document.getElementById('tf').addEventListener('change', e => {
  for (const panel of document.querySelectorAll('[data-tf]')) panel.hidden = panel.dataset.tf !== e.target.value;
});
const cursors = [...document.querySelectorAll('.cursor')];
for (const chart of document.querySelectorAll('.chart')) {
  chart.addEventListener('pointermove', e => {
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(chart.getScreenCTM().inverse());
    const x = Math.max(58, Math.min(884, p.x));
    for (const cursor of cursors) { cursor.removeAttribute('hidden'); cursor.style.display = ''; cursor.setAttribute('transform', 'translate(' + x + ' 0)'); }
    const minutes = Math.round((x - 58) / 826 * 1440);
    document.getElementById('cursor-time').textContent = clocks(Number(document.body.dataset.dayStart) + minutes * 60);
  });
  chart.addEventListener('pointerleave', () => {
    for (const cursor of cursors) cursor.style.display = 'none';
    document.getElementById('cursor-time').textContent = '';
  });
}
document.getElementById('download').addEventListener('click', () => {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([carnet], {type:'text/markdown;charset=utf-8'}));
  link.download = 'CARNET_EXEMPLES_LECTURE.md'; link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 500);
});
document.getElementById('copy').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText(carnet); feedback.textContent = 'Copié'; }
  catch {
    const field = document.getElementById('carnet');
    field.hidden = false; field.focus(); field.select();
    if (document.execCommand('copy')) { field.hidden = true; feedback.textContent = 'Copié'; }
    else { feedback.textContent = 'Copier la sélection'; }
  }
});
"""


def _render(target, start, stamp, bars, days, walls, wall, veto, eurgbp_veto, events, watch,
            conflicts=()):
    masks = time_masks(stamp)
    clock = "<span>Dernière clôture</span>" + "".join(f"<span>{label}</span>" for label in clock_labels(stamp))
    distance = wall["dist_mur_pips"]
    wall_label = f'{distance:.1f} pips · {wall["nearest_wall_name"]}' if distance is not None else "Indisponible"
    flags = []
    for label, active in (("VETO CONG H1", veto), ("VETO CONTRADICTION EURGBP", eurgbp_veto),
                          ("WMR Fix", masks["is_wmr_fix"]),
                          ("Rollover", masks["is_rollover"])):
        state = "Actif" if active else "Inactif" if active is False else "Indisponible"
        flags.append(f'<section><small>{label.replace(" ", "_") if label.startswith("VETO") else label}</small><strong class="{"active" if active else "clear"}">{state}</strong></section>')
    flags.append(f'<section><small>Mur HTF le plus proche</small><strong>{escape(wall_label)}</strong></section>')
    flags.append(f'<section><small>Collisions UTC</small><strong>{len(conflicts)}</strong></section>')
    modes = sorted({metrics.get("quantile_mode", "global_fallback") for rows in days.values()
                    for _, metrics in rows if metrics.get("quantile_mode")})
    flags.append(f'<section><small>Quantiles</small><strong>{escape(", ".join(modes) or "Indisponible")}</strong></section>')
    recent = {(event["signature"], event["timeframe"]): event for event in events if 0 <= stamp - event["ts_utc"] <= 3600
              and not event["signature"].startswith("VETO_")}
    summary = " · ".join(f'{sig.split("_")[0]} {e["timeframe"]} {_when(e["ts_utc"])}'
                         for (sig, _), e in recent.items())
    choices = "".join(f'<option value="{i}">{_when(e["ts_utc"])} · {e["signature"]}</option>'
                      for i, e in enumerate(events))
    panels = "".join(f'<div data-tf="{tf}"{" hidden" if index else ""}>{_sdi_chart(tf, days[tf], start)}</div>'
                     for index, tf in enumerate(SERIES_TFS))
    tabs = "".join(f'<option value="{tf}">{tf.upper()}</option>' for tf in SERIES_TFS)
    cards = "".join(_trajectory(tf, bars[tf], wall, stamp) for tf in ("w1", "d1", "h4"))
    refresh = f'<meta http-equiv="refresh" content="{watch}">' if watch else ""
    event_json = json.dumps(events, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    guide_json = json.dumps(EYE_GUIDE, ensure_ascii=False)
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
{refresh}<title>Mon Œil à Travers la DB · {target}</title><style>{STYLE}</style></head>
<body data-day-start="{start}"><main><header><h1>Mon Œil à Travers la DB</h1><div class="clocks">{clock}</div></header>
<div class="sas">{"".join(flags)}</div>
<p class="muted">Pistes de la dernière heure · {escape(summary or "aucune")}</p>
<div class="cards">{cards}</div>
<div class="workspace"><div class="panels">
<section><h2>GBP/USD · M5 <span id="cursor-time" aria-live="off"></span></h2>
<div class="toolbar"><div class="legend">Open Londres · Overlap NY · VETO WMR Fix · Rollover · Murs W1 / D1 / H4 · Fibo 61,8 %</div>
<label>Pins <select id="pin-filter"><option value="all">Tous</option><option value="htf">≥ M15</option>
<option value="micro">M5–M1</option><option value="clear">Masquer bloqués mur</option></select></label></div>
{_price_chart([bar for bar, _ in days["m5"]], events, walls, start)}</section>
<section><div class="toolbar"><h2>Forces SDI</h2><label>Unité <select id="tf">{tabs}</select></label></div>{panels}</section>
<section><h2>Volume M5</h2><div class="legend">P10 compression / P90 libération</div>{_volume_chart(days["m5"], start)}</section>
</div><aside><h2>Inspecteur cognitif</h2>
<label>Piste <select id="event-select"><option value="">Choisir une piste</option>{choices}</select></label>
<div id="inspection"><p class="muted">Choisir une piste dans la liste ou sur le graphique.</p></div>
<div class="toolbar"><button id="copy">Copier le carnet</button><button id="download">Exporter .md</button>
<span id="feedback" role="status"></span></div>
<textarea id="carnet" aria-label="Carnet" hidden>{escape(_carnet(events, target))}</textarea>
</aside></div></main><script id="events" type="application/json">{event_json}</script>
<script id="guide" type="application/json">{guide_json}</script><script>{SCRIPT}</script></body></html>"""


def render_report(conn, target=None, *, now=None, watch=0):
    now = int(time.time()) if now is None else now
    latest = latest_close(conn, now)
    if latest is None:
        raise ValueError("Aucune clôture GBPUSD disponible")
    target = target or datetime.fromtimestamp(latest, UTC).date()
    start = int(datetime.combine(target, datetime.min.time(), UTC).timestamp())
    if start > now:
        raise ValueError("Date UTC future")
    end = min(start + DAY - 1, now)
    loaded = {tf: load_bars(conn, tf, start - lookback * DAY,
                            min(now, end + 3600) if tf in {"m1", "m5"} else end,
                            return_conflicts=True)
              for tf, lookback in HISTORY_DAYS.items()}
    bars = {tf: result[0] for tf, result in loaded.items()}
    conflicts = [dict(conflict, timeframe=tf.upper()) for tf, result in loaded.items()
                 for conflict in result[1]]
    ordered = sorted(((bar["bar_end_ts"], tf, bar) for tf, rows in bars.items() for bar in rows
                      if bar["bar_end_ts"] <= end),
                     key=lambda row: (row[0], -TF_SECONDS[row[1]], row[1]))
    stamps_today = [stamp for stamp, _, _ in ordered if stamp >= start]
    stamp = max(stamps_today, default=start)
    walls = HTFWalls(bars)
    eye = EyeObserver(walls)
    days = {tf: [] for tf in SERIES_TFS}
    events = []
    for closed, tf, bar in ordered:
        evaluate = start <= closed
        metrics, detected = eye.feed(tf, bar, evaluate=evaluate, record_wall=False)
        if evaluate and tf in days:
            days[tf].append((bar, metrics or {"quantiles": {}}))
        events.extend(detected)
    ends = {tf: [b["bar_end_ts"] for b in bars[tf]] for tf in ("m1", "m5")}
    for event in events:
        event["excursions"] = _excursions(event, bars, ends)
    if ordered and stamps_today:
        # Prefer the finest available price when several bars close together.
        priority = tuple(HISTORY_DAYS)
        anchor = max((row for row in ordered if row[0] == stamp), key=lambda row: priority.index(row[1]))[2]
        wall = walls.at(stamp, anchor["close"])
    else:
        wall = {"dist_mur_pips": None}
    return target, _render(target, start, stamp, bars, days, walls, wall, eye.h1_veto,
                           eye.eurgbp_veto, events, watch, conflicts)


def generate(source=None, output=None, target=None, *, watch=0, now=None):
    source = default_source_db() if source is None else source
    output = default_export_dir() if output is None else output
    with cold_connection(source) as conn:
        target, content = render_report(conn, target, now=now, watch=watch)
    path = Path(output).resolve() / f"oeil_db_{target}.html"
    if in_data_dir(path):
        raise ValueError("Export interdit dans data")
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", suffix=".tmp", delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(content)
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        replace_with_retry(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=default_source_db())
    parser.add_argument("--output-dir", type=Path, default=default_export_dir())
    parser.add_argument("--date", type=date.fromisoformat, help="Date UTC AAAA-MM-JJ")
    parser.add_argument("--watch", type=int, default=0, metavar="SECONDES")
    parser.add_argument("--open", action="store_true", help="Ouvrir la page dans le navigateur")
    args = parser.parse_args()
    if args.watch < 0:
        parser.error("--watch doit être positif ou nul")
    previous = None
    try:
        while True:
            try:
                path = generate(args.db, args.output_dir, args.date, watch=args.watch)
                if previous != path:
                    print(path, flush=True)
                    if args.open:
                        webbrowser.open(path.as_uri())
                previous = path
            except (OSError, sqlite3.Error, ValueError) as exc:
                print(f"Œil DB · {exc}", file=sys.stderr, flush=True)
                if not args.watch:
                    return 1
            if not args.watch:
                return 0
            time.sleep(args.watch)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
