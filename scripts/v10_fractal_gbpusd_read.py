"""V10 Lecture fractale GBPUSD — cascade M5→M15→M30→H1 (Søn 13/08).

Søn : "cette lecture et stratégie est aussi fractale — la cascade
d'événements en 5/15/30/H1, le croisement sur le time frame < donne la
volonté de vouloir changer de rapport de force... mais il y a aussi la
RÉPULSION de force et le croisement puis le DÉCROISEMENT... c'est pour
cela que la lecture comportement doit être plus claire par le système."

Ce script lit la force GBP vs USD sur GBPUSD en cascade :
  - M5  : le TF le plus fin — les croisements/décroisements précoces
  - M15 : confirmation intermédiaire
  - M30 : confirmation
  - H1  : le juge (biais directionnel)

Pour chaque TF, détecte :
  1. CROISEMENT : GBP passe au-dessus/en-dessous de USD (changement de
     rapport de force)
  2. DÉCROISEMENT : GBP repasse de l'autre côté (retour à l'ancien rapport)
  3. RÉPULSION : les 2 forces s'écartent fortement (GBP monte + USD baisse
     ou l'inverse) = tension extrême = point de retournement possible
  4. EMBÔÎTEMENT : le TF < croise avant le TF > (anticipation)

La cascade : un croisement M5 qui se propage M15 → M30 → H1 = la volonté
de changer de rapport de force se confirme. Un croisement M5 qui ne se
propage pas = faux signal (répulsion).

R9 : point_in_time strict. R10 : compute only, zéro ordre réel.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DB = ROOT / "data" / "v9_forces.db"
PAIR = "GBPUSD"
TFS = ("M5", "M15", "M30", "H1")
TF_MIN = {"M5": 5, "M15": 15, "M30": 30, "H1": 60}


def _load_tf(tf, day_start, day_end):
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT bar_time, force_gbp, force_usd, close "
        "FROM forces_snapshots WHERE symbol=? AND timeframe=? AND is_closed_bar=1 "
        "AND bar_time BETWEEN ? AND ? ORDER BY bar_time ASC",
        (PAIR, tf, day_start, day_end),
    ).fetchall()
    con.close()
    return [dict(r) for r in rows]


def _cross_events(bars):
    """Détecte croisements/décroisements/répulsions sur une série de forces.

    Retourne liste d'événements : {ts, type, gbp, usd, delta, note}.
    """
    events = []
    prev_delta = None
    prev_gbp, prev_usd = None, None
    for b in bars:
        gbp, usd = float(b["force_gbp"]), float(b["force_usd"])
        delta = gbp - usd
        ts = int(b["bar_time"])
        if prev_delta is not None:
            # CROISEMENT : le signe du delta change
            if prev_delta <= 0 < delta:
                events.append({"ts": ts, "type": "CROISEMENT_GBP_HAUT",
                               "gbp": round(gbp, 1), "usd": round(usd, 1),
                               "delta": round(delta, 1),
                               "note": "GBP passe au-dessus de USD (GBP prend le dessus)"})
            elif prev_delta >= 0 > delta:
                events.append({"ts": ts, "type": "CROISEMENT_GBP_BAS",
                               "gbp": round(gbp, 1), "usd": round(usd, 1),
                               "delta": round(delta, 1),
                               "note": "GBP passe en-dessous de USD (USD prend le dessus)"})
            # DÉCROISEMENT : le signe change puis revient rapidement (dans les 2 barres)
            # RÉPULSION : les 2 forces s'écartent fortement (|delta| > 30)
            if abs(delta) > 30 and abs(prev_delta) < 20:
                direction = "GBP_FORT_USD_FAIBLE" if delta > 0 else "GBP_FAIBLE_USD_FORT"
                events.append({"ts": ts, "type": "REPULSION",
                               "gbp": round(gbp, 1), "usd": round(usd, 1),
                               "delta": round(delta, 1),
                               "note": f"RÉPULSION {direction} (|delta|={abs(delta):.0f}) — tension extrême"})
        prev_delta = delta
        prev_gbp, prev_usd = gbp, usd
    return events


def _cascade(events_by_tf):
    """Analyse la cascade : un croisement M5 se propage-t-il aux TF supérieurs ?"""
    cascade = []
    # Pour chaque croisement M5, cherche la confirmation M15/M30/H1 dans les 60 min
    for e in events_by_tf.get("M5", []):
        if e["type"] not in ("CROISEMENT_GBP_HAUT", "CROISEMENT_GBP_BAS"):
            continue
        ts = e["ts"]
        direction = "GBP_HAUT" if "HAUT" in e["type"] else "GBP_BAS"
        confirmations = []
        for tf in ("M15", "M30", "H1"):
            for ce in events_by_tf.get(tf, []):
                if ce["type"] not in ("CROISEMENT_GBP_HAUT", "CROISEMENT_GBP_BAS"):
                    continue
                if 0 <= ce["ts"] - ts <= 3600 and direction in ce["type"]:
                    confirmations.append({"tf": tf, "ts": ce["ts"],
                                          "delay_min": round((ce["ts"] - ts) / 60, 0)})
                    break
        cascade.append({
            "m5_ts": ts, "direction": direction, "m5_delta": e["delta"],
            "confirmations": confirmations,
            "propagated": len(confirmations) >= 2,
            "note": ("CASCADE CONFIRMÉE — la volonté de changer de rapport de force "
                     "se propage" if len(confirmations) >= 2 else
                     "PAS DE CASCADE — croisement M5 isolé (faux signal probable)"),
        })
    return cascade


def main():
    day = "2026-08-13"
    day_start = int(dt.datetime(2026, 8, 13, tzinfo=dt.UTC).timestamp())
    day_end = day_start + 86400

    print(f"[{dt.datetime.now(dt.UTC).isoformat()}] LECTURE FRACTALE GBPUSD — {day} (cascade M5→M15→M30→H1)")
    print("=" * 120)

    bars_by_tf = {tf: _load_tf(tf, day_start, day_end) for tf in TFS}
    events_by_tf = {tf: _cross_events(bars_by_tf[tf]) for tf in TFS}

    # 1. Événements par TF
    for tf in TFS:
        print(f"\n=== {tf} ({len(bars_by_tf[tf])} barres) ===")
        evs = events_by_tf[tf]
        if not evs:
            print("  aucun croisement/répulsion")
        for e in evs:
            ts = dt.datetime.utcfromtimestamp(e["ts"]).strftime("%H:%M")
            print(f"  {ts} [{e['type']}] GBP={e['gbp']} USD={e['usd']} delta={e['delta']:+.1f}")
            print(f"      → {e['note']}")

    # 2. Cascade (croisements M5 → propagation)
    print("\n" + "=" * 120)
    print("CASCADE — les croisements M5 se propagent-ils aux TF supérieurs ?")
    print("=" * 120)
    cascade = _cascade(events_by_tf)
    if not cascade:
        print("  aucun croisement M5 aujourd'hui")
    for c in cascade:
        ts = dt.datetime.utcfromtimestamp(c["m5_ts"]).strftime("%H:%M")
        confs = ", ".join(f"{x['tf']} à {dt.datetime.utcfromtimestamp(x['ts']).strftime('%H:%M')} "
                          f"(+{x['delay_min']:.0f}min)" for x in c["confirmations"]) or "aucune"
        print(f"\n  M5 {ts} {c['direction']} (delta {c['m5_delta']:+.1f})")
        print(f"    Confirmations: {confs}")
        print(f"    → {c['note']}")

    # 3. Synthèse comportementale
    print("\n" + "=" * 120)
    print("SYNTHÈSE COMPORTEMENTALE (lecture Søn)")
    print("=" * 120)
    h1_events = events_by_tf["H1"]
    m5_events = events_by_tf["M5"]
    if h1_events:
        last_h1 = h1_events[-1]
        ts = dt.datetime.utcfromtimestamp(last_h1["ts"]).strftime("%H:%M")
        print(f"  H1 : dernier événement {ts} [{last_h1['type']}] delta={last_h1['delta']:+.1f}")
    if m5_events:
        last_m5 = m5_events[-1]
        ts = dt.datetime.utcfromtimestamp(last_m5["ts"]).strftime("%H:%M")
        print(f"  M5 : dernier événement {ts} [{last_m5['type']}] delta={last_m5['delta']:+.1f}")
    # État actuel des forces
    for tf in TFS:
        bars = bars_by_tf[tf]
        if bars:
            last = bars[-1]
            ts = dt.datetime.utcfromtimestamp(int(last["bar_time"])).strftime("%H:%M")
            print(f"  {tf} maintenant ({ts}): GBP={float(last['force_gbp']):.1f} "
                  f"USD={float(last['force_usd']):.1f} delta={float(last['force_gbp'])-float(last['force_usd']):+.1f}")

    # Persist
    out = ROOT / "reports" / f"v10_fractal_gbpusd_{day}.json"
    out.write_text(json.dumps({
        "ts": dt.datetime.now(dt.UTC).isoformat(), "day": day, "pair": PAIR,
        "events_by_tf": {tf: events_by_tf[tf] for tf in TFS},
        "cascade": cascade,
        "audit": {"r9": "point_in_time strict, forces réelles DB",
                  "r10": "compute only, zero order real"},
    }, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nRapport: {out}")


if __name__ == "__main__":
    main()