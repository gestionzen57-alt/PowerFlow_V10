"""Route observational GBPUSD notes to JSONL and, explicitly, Telegram."""
from __future__ import annotations

import json
import logging
import math
import time
import re
from collections import Counter
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from core.v10.v10_cortex_observer import ARCHIVE_TFS, EURGBP_VETO, EYE_SIGNATURES, S9
from core.v10.v10_db_lens import paris_time, time_masks
from core.v10.v10_htf_walls import CLEARANCE_PIPS
from scripts.v10_rotation_rangs import m5_alert_eligible, m5_session

VETO = "VETO_CONG_H1"
VETOES = {VETO, EURGBP_VETO}
SIGNATURE_TFS = (
    {signature: {tf.upper()} for tf, signature in EYE_SIGNATURES.items()} |
    {signature: {tf.upper() for tf in tfs} for signature, tfs in ARCHIVE_TFS.items()} |
    {VETO: {"H1"}}
)
MICRO_TFS = {"M1", "M5"}
JOURNAL_TAIL_BYTES = 1 << 20


def _retry_permission(operation):
    for attempt in range(5):
        try:
            return operation()
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.02 * (attempt + 1))


def _valid_stamp(stamp):
    return type(stamp) is int and 0 < stamp < 100_000_000_000


def _valid_number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


class AlertRouter:
    observe_only = True

    def __init__(self, path, *, cooldown_minutes=None, daily_cap: int | None = None,
                 active_paris_hours: tuple[int, int] | None = (5, 22), enable_telegram=False):
        if daily_cap is not None and (type(daily_cap) is not int or daily_cap < 0):
            raise ValueError("Le plafond journalier doit être positif ou nul")
        if (active_paris_hours is not None and
                (not isinstance(active_paris_hours, tuple) or len(active_paris_hours) != 2 or
                 any(type(hour) is not int for hour in active_paris_hours) or
                 not 0 <= active_paris_hours[0] < active_paris_hours[1] <= 24)):
            raise ValueError("Fenêtre horaire Paris invalide")
        self.path = Path(path)
        self.daily_cap = daily_cap
        self.active_paris_hours = active_paris_hours
        self.cooldowns = {}
        for signature, minutes in (cooldown_minutes or {}).items():
            if signature not in SIGNATURE_TFS or not 0 <= minutes < float("inf"):
                raise ValueError(f"Cooldown invalide pour {signature}")
            self.cooldowns[signature] = minutes
        self.latest = {}
        self.fused_veto = set()          # (tf, stamp) where S9+EURGBP_VETO fused
        self.eurgbp_veto_seen = set()    # (tf, stamp) where EURGBP_VETO alone was emitted
        self.daily = Counter()
        self.lock = Lock()
        self.telegram = self._load_telegram() if enable_telegram else None
        self._restore()
        self.stopped = Event()
        self.queue = Queue(maxsize=16)
        self.worker = None
        if self.telegram is not None:
            self.worker = Thread(target=self._telegram_worker, name="v10-eye-telegram", daemon=True)
            self.worker.start()

    @staticmethod
    def _load_telegram():
        from core.v10.v10_db_lens import SOURCE_DB

        path = SOURCE_DB.parents[1] / "config" / "telegram.json"
        try:
            config = json.loads(path.read_text(encoding="utf-8-sig"))
            token = config["BOT_TOKEN"]
            chat = str(config["CHAT_ID"])
            if not isinstance(token, str) or not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
                raise ValueError("Token invalide")
            if not re.fullmatch(r"-?[0-9]+|@[A-Za-z0-9_]+", chat):
                raise ValueError("Chat invalide")
            return token, chat
        except (OSError, KeyError, TypeError, ValueError):
            logging.warning("Veilleur Telegram indisponible. Vérifier config/telegram.json.")
            return None

    def _restore(self):
        def read_tail():
            with self.path.open("rb") as journal:
                size = journal.seek(0, 2)
                if size > JOURNAL_TAIL_BYTES:
                    journal.seek(size - JOURNAL_TAIL_BYTES - 1)
                    if journal.read(1) != b"\n":
                        journal.readline(JOURNAL_TAIL_BYTES)
                else:
                    journal.seek(0)
                return journal.read(JOURNAL_TAIL_BYTES)

        try:
            for line in _retry_permission(read_tail).splitlines():
                try:
                    entry = json.loads(line)
                    sig, tf, stamp = entry["signature"], entry["timeframe"], entry["ts_utc"]
                    if tf in SIGNATURE_TFS.get(sig, ()) and _valid_stamp(stamp):
                        self._remember(sig, tf, stamp)
                        # B#7: restaurer fused_veto et le crédit daily cohérent
                        if entry.get("fused_veto") is True:
                            self.fused_veto.add((tf, stamp))
                            if sig not in VETOES:
                                self.daily[stamp // 86400] -= 1
                        # B#7: restaurer EURGBP_VETO vu seul
                        if entry.get("eurgbp_veto_alone") is True:
                            self.eurgbp_veto_seen.add((tf, stamp))
                except (KeyError, TypeError, ValueError):
                    continue
        except FileNotFoundError:
            pass

    def _append(self, text):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        journal = _retry_permission(lambda: self.path.open("a", encoding="utf-8"))
        with journal:
            journal.write(text)

    def _telegram_worker(self):
        while not self.stopped.is_set():
            try:
                message = self.queue.get(timeout=0.1)
            except Empty:
                continue
            try:
                if not self.stopped.is_set():
                    self._send(message)
            finally:
                self.queue.task_done()

    def close(self):
        self.stopped.set()
        while True:
            try:
                self.queue.get_nowait()
            except Empty:
                break
            self.queue.task_done()

    def wait_closed(self):
        if self.worker is not None:
            self.worker.join(timeout=2.2)

    def _remember(self, signature, tf, stamp):
        key = signature, tf
        self.latest[key] = max(stamp, self.latest.get(key, 0))
        if signature not in VETOES:
            self.daily[stamp // 86400] += 1

    def route(self, event):
        signature, tf = event.get("signature"), event.get("timeframe")
        stamp = event.get("ts_utc")
        if tf == "M1":
            return None  # Microscope de contexte, jamais une alerte live.
        if tf == "M5" and _valid_stamp(stamp) and not m5_alert_eligible(m5_session(stamp)):
            return None
        if (tf not in SIGNATURE_TFS.get(signature, ()) or
                event.get("status") != "OBSERVATION_ONLY" or event.get("observe_only") is not True or
                not _valid_stamp(stamp) or self.stopped.is_set()):
            return None
        wall = event.get("dist_mur_pips")
        directional_wall = event.get("dist_mur_in_dir_pips", wall)
        gap = event.get("g_u")
        if any(value is not None and not _valid_number(value) for value in (wall, directional_wall, gap)):
            return None
        utc = datetime.fromtimestamp(stamp, timezone.utc)
        paris = paris_time(utc)
        if self.active_paris_hours is not None and not (
                self.active_paris_hours[0] <= paris.hour < self.active_paris_hours[1]):
            return None
        masks = time_masks(stamp)
        if masks["is_rollover"] and signature not in VETOES:
            return None
        if tf in MICRO_TFS:
            if (not masks["session_active"] or masks["is_wmr_fix"] or
                    event.get("veto_cong_h1") is not False or event.get("veto_contradiction_eurgbp") is True or
                    directional_wall is None or directional_wall < CLEARANCE_PIPS or
                    event.get("details", {}).get("blocked_by_wall") or
                    event.get("details", {}).get("veto_wmr_fix")):
                return None
        # B#7: fusion S9 + VETO EUR-GBP — seulement si S9 effectivement impliqué
        s9_involved = signature == S9 and event.get("veto_contradiction_eurgbp") is True
        veto_alone = signature == EURGBP_VETO
        fused = s9_involved
        with self.lock:
            # Bloquer tout EURGBP_VETO au même (tf, stamp) qu'un S9 déjà fusionné, même sans flag
            if veto_alone and (tf, stamp) in self.fused_veto:
                return None
            # Bloquer S9 si EURGBP_VETO seul déjà émis au même (tf, stamp) — même sans flag sur S9
            if signature == S9 and (tf, stamp) in self.eurgbp_veto_seen:
                return None
            if fused and (tf, stamp) in self.fused_veto:
                return None
            if veto_alone and (tf, stamp) in self.eurgbp_veto_seen:
                return None
            last = self.latest.get((signature, tf))
            cooldown = self.cooldowns.get(signature, 20 if tf in MICRO_TFS else 45)
            if last is not None and (stamp <= last or stamp - last < cooldown * 60):
                return None
            if (self.daily_cap is not None and signature not in VETOES and not fused and
                    self.daily[stamp // 86400] >= self.daily_cap):
                return None
            mt4_hour = (utc.hour + 2) % 24
            clocks = (f"{paris:%H:%M} Paris ({utc:%H:%M} UTC / "
                      f"{mt4_hour:02d}:{utc.minute:02d} MT4)")
            gap_text = f"G-U {gap:+.1f}" if gap is not None else "G-U indisponible"
            wall_name = event.get("nearest_wall_name") or "nom inconnu"
            wall_text = f"Mur {wall:.1f}p ({wall_name})" if wall is not None else "Mur indisponible"
            # B#7: libellé NAISSANCE CONTRARIÉE seulement si S9 impliqué
            verdict = ("🟡 NAISSANCE CONTRARIÉE · VETO EUR-GBP" if fused else
                       signature if signature in VETOES else "PISTE")
            message = f"{clocks} · GBPUSD {tf} · {signature}\n{gap_text} · {wall_text} · {verdict}"
            # B#7: persister fused_veto et eurgbp_veto_alone dans l'entrée JSONL
            entry = dict(event, message=message, stage=2 if tf in MICRO_TFS else 1,
                         fused_veto=fused, eurgbp_veto_alone=veto_alone)
            self._append(json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n")
            self._remember(signature, tf, stamp)
            if fused:
                self.fused_veto.add((tf, stamp))
                if signature not in VETOES:
                    self.daily[stamp // 86400] -= 1
            if veto_alone:
                self.eurgbp_veto_seen.add((tf, stamp))
            if self.worker is not None and not self.stopped.is_set():
                try:
                    self.queue.put_nowait(message)
                except Full:
                    logging.warning("File Telegram pleine. Alerte conservée dans le journal.")
        return entry

    def _send(self, message):
        token, chat = self.telegram
        data = urlencode({"chat_id": chat, "text": message}).encode("utf-8")
        request = Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
        try:
            with urlopen(request, timeout=2.0):
                pass
        except (OSError, ValueError, HTTPException):
            # B#12: capturer HTTPException, log générique sans URL/token/secret
            logging.warning("Échec de l'envoi Telegram du veilleur.")
