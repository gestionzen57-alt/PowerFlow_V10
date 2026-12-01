#!/usr/bin/env python3
r"""
V10 News Ledger — Vase 2 : Registre Macro Tier-1 Live + Replay
Récupère le flux économique hebdomadaire public (ForexFactory / Faireconomy),
filtre les 8 devises majeures et les impacts High/Holiday, injecte fenêtres fixes WMR_FIX/ROLLOVER,
persiste idempotent dans D:\Backup_V10\v10_news_ledger.json.
"""
from __future__ import annotations

import argparse
import json
import os
from http.client import HTTPException
from calendar import monthrange
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import sys
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta
from pathlib import Path

BACKUP_ROOT = Path("D:/Backup_V10")
LEDGER_PATH = BACKUP_ROOT / "v10_news_ledger.json"

# 8 devises majeures — rétrocompatible : GBP/USD/EUR étaient Tier-1 historiques
TIER1_CURRENCIES = {"GBP", "USD", "EUR", "JPY", "CAD", "CHF", "AUD", "NZD"}
TIER1_IMPACTS = {"High", "Holiday"}

# Fenêtres fixes quotidiennes UTC
FIXED_WINDOWS = [
    {"title": "WMR_FIX", "start": "15:45", "end": "16:05", "currency": "USD", "impact": "High"},
    {"title": "ROLLOVER", "start": "21:00", "end": "23:00", "currency": "USD", "impact": "High"},
]

# Sources économiques publiques
ECONOMIC_SOURCES = [
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
    "https://cdn-nfs.faireconomy.media/ff_calendar_thisweek.json",
]

TIMEOUT_SECONDS = 8


def paris_time(dt: datetime) -> datetime:
    """Europe/Paris, including EU DST when Windows has no tzdata."""
    utc = dt.astimezone(timezone.utc)
    try:
        return utc.astimezone(ZoneInfo("Europe/Paris"))
    except ZoneInfoNotFoundError:
        def transition(month):
            last = datetime(utc.year, month, monthrange(utc.year, month)[1], 1, tzinfo=timezone.utc)
            return last - timedelta(days=(last.weekday() + 1) % 7)
        summer = transition(3) <= utc < transition(10)
        return utc.astimezone(timezone(timedelta(hours=2 if summer else 1), "CEST" if summer else "CET"))


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def fetch_economic_calendar() -> list[dict]:
    """Récupère le calendrier économique avec timeout 8s et fallback silencieux."""
    for url in ECONOMIC_SOURCES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "V10-NewsLedger/1.0"})
            with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, list):
                    return data
        except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, HTTPException, OSError, UnicodeError):
            continue
    return []


def parse_event_time(date_str: str | None, time_str: str | None = None) -> datetime | None:
    """Keep ISO offsets; legacy offset-free dates are explicitly UTC."""
    if not date_str:
        return None
    try:
        value = str(date_str).strip().replace("Z", "+00:00")
        if "T" not in value and " " not in value and time_str not in (None, "", "All Day", "Tentative"):
            value += "T" + time_str
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def resolve_scope(event: dict) -> str:
    """Classe les fenêtres fixes et GBP/USD dans CORE, les autres devises dans BASKET."""
    currency = str(event.get("currency") or "").strip().upper()
    return "core_pair" if event.get("source") == "fixed_window" or currency in {"GBP", "USD"} else "basket_sismograph"


def is_tier1_event(event: dict) -> bool:
    """Filtre strict : 8 devises majeures et impacts High/Holiday."""
    if not isinstance(event, dict):
        return False
    currency = (event.get("currency") or event.get("country") or "").upper()
    impact = (event.get("impact") or "").capitalize()
    return currency in TIER1_CURRENCIES and impact in TIER1_IMPACTS


def normalize_event(event: dict) -> dict | None:
    """Normalise un événement brut en entrée ledger."""
    if not isinstance(event, dict):
        return None
    dt = parse_event_time(event.get("date", ""), event.get("time", ""))
    if not dt:
        return None
    currency = (event.get("currency") or event.get("country") or "").upper()
    normalized = {
        "event_utc": dt.isoformat().replace("+00:00", "Z"),
        "currency": currency,
        "title": (event.get("title") or event.get("event") or "").strip(),
        "impact": (event.get("impact") or "").capitalize(),
        "actual": event.get("actual") or "",
        "forecast": event.get("forecast") or "",
        "previous": event.get("previous") or "",
        "source": "faireconomy",
    }
    normalized["scope"] = resolve_scope(normalized)
    return normalized


def inject_fixed_windows(base_date: datetime) -> list[dict]:
    """Injecte les fenêtres fixes WMR_FIX et ROLLOVER pour une date donnée."""
    windows = []
    for fw in FIXED_WINDOWS:
        start_h, start_m = map(int, fw["start"].split(":"))
        end_h, end_m = map(int, fw["end"].split(":"))
        start_dt = base_date.replace(hour=start_h, minute=start_m, second=0, microsecond=0, tzinfo=timezone.utc)
        end_dt = base_date.replace(hour=end_h, minute=end_m, second=0, microsecond=0, tzinfo=timezone.utc)
        event = {
            "event_utc": start_dt.isoformat().replace("+00:00", "Z"),
            "currency": fw["currency"],
            "title": fw["title"],
            "impact": fw["impact"],
            "actual": "",
            "forecast": "",
            "previous": "",
            "source": "fixed_window",
            "window_end_utc": end_dt.isoformat().replace("+00:00", "Z"),
        }
        event["scope"] = resolve_scope(event)
        windows.append(event)
    return windows


def load_ledger() -> list[dict]:
    """Charge le ledger existant."""
    if LEDGER_PATH.exists():
        try:
            data = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
            return [e for e in data if isinstance(e, dict) and parse_event_time(e.get("event_utc")) and e.get("currency") and e.get("title")] if isinstance(data, list) else []
        except Exception:
            return []
    return []


def save_ledger(ledger: list[dict]) -> None:
    """Sauvegarde le ledger (idempotent)."""
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    atomic_write(LEDGER_PATH, json.dumps(ledger, indent=2, ensure_ascii=False, allow_nan=False))


def sync_ledger() -> int:
    """Met à jour le ledger avec les événements de la semaine courante."""
    raw_events = fetch_economic_calendar()
    existing = load_ledger()
    backfilled = 0
    for event in existing:
        scope = resolve_scope(event)
        if event.get("scope") != scope:
            event["scope"] = scope
            backfilled += 1

    if not raw_events:
        import logging
        logging.warning("[NewsLedger] ÉCHEC RÉSEAU — Aucun flux économique récupéré. Ledger existant préservé (pas d'écrasement). Scopes mis à jour : %d", backfilled)
        if backfilled:
            save_ledger(existing)
        else:
            print(f"[NewsLedger] Aucun flux récupéré. Ledger inchangé ({len(existing)} événements).")
        return 0

    existing_keys = {(e["event_utc"], e["currency"], e["title"]) for e in existing}

    # Déterminer la semaine courante (lundi 00:00 UTC)
    now = datetime.now(timezone.utc)
    week_start = now - timedelta(days=now.weekday())
    week_start = week_start.replace(hour=0, minute=0, second=0, microsecond=0)

    new_count = 0
    # Événements économiques
    for ev in raw_events:
        norm = normalize_event(ev)
        if not norm or not is_tier1_event(ev):
            continue
        key = (norm["event_utc"], norm["currency"], norm["title"])
        if key not in existing_keys:
            existing.append(norm)
            existing_keys.add(key)
            new_count += 1

    # Fenêtres fixes pour chaque jour de la semaine (lundi à vendredi)
    for day_offset in range(5):  # 0=lundi ... 4=vendredi
        day = week_start + timedelta(days=day_offset)
        for fw in inject_fixed_windows(day):
            key = (fw["event_utc"], fw["currency"], fw["title"])
            if key not in existing_keys:
                existing.append(fw)
                existing_keys.add(key)
                new_count += 1

    if new_count or backfilled:
        existing.sort(key=lambda event: parse_event_time(event["event_utc"]))
        save_ledger(existing)
    print(f"[NewsLedger] Sync OK — {new_count} nouveaux, {backfilled} scopes mis à jour, total {len(existing)}")
    return new_count


def format_date_block(date_str: str, ledger: list[dict] | None = None) -> str:
    """Affiche les événements Tier-1 des 8 devises et les fenêtres fixes du jour UTC."""
    if ledger is None:
        ledger = load_ledger()
    target = parse_event_time(date_str)
    if target is None:
        print(f"[NewsLedger] Format date invalide: {date_str} (attendu YYYY-MM-DD)")
        return ""

    start = target.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    lines = [f"[MACRO & VETO] {start:%Y-%m-%d} UTC"]
    for event in ledger:
        if not isinstance(event, dict):
            continue
        dt = parse_event_time(event.get("event_utc"))
        if dt is None or not start <= dt < end:
            continue
        utc_str = dt.strftime("%H:%M")
        paris_str = paris_time(dt).strftime("%H:%M %Z")
        scope_label = "[CORE]" if resolve_scope(event) == "core_pair" else "[BASKET]"
        fixed = event.get("source") == "fixed_window"
        end_dt = parse_event_time(event.get("window_end_utc")) if fixed else None
        if end_dt is not None:
            utc_str += f"–{end_dt:%H:%M}"
        fixed_label = " FIXED" if fixed else ""
        lines.append(
            f"  {utc_str} UTC ({paris_str}) | {event.get('currency', '')} | "
            f"{event.get('title', '')} [{event.get('impact', '')}]{fixed_label} {scope_label}"
        )
    if len(lines) == 1:
        return f"[MACRO & VETO] {start:%Y-%m-%d} — Aucun événement Tier-1 / fenêtre fixe"
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="V10 News Ledger — Tier-1 Macro Registry")
    parser.add_argument("--sync", action="store_true", help="Met à jour le registre depuis les sources publiques")
    parser.add_argument("--date", type=str, help="Affiche le bloc [MACRO & VETO] pour YYYY-MM-DD")
    args = parser.parse_args()

    if args.sync:
        return 0 if sync_ledger() >= 0 else 1
    elif args.date:
        print(format_date_block(args.date))
        return 0
    else:
        parser.print_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())