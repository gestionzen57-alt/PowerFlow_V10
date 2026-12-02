import hashlib
import json
import re
import sqlite3
import sys
import urllib.error
from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import v10_brief_flash as flash

UTC = timezone.utc
NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)
STAMP = int(NOW.timestamp())


def strengths(**values):
    return {c: values.get(c, 50.0) for c in flash.lens.CURRENCIES}


def bar(stamp, tf, *, close=1.301, spread=10, volume=100, **forces):
    return {
        "ts_utc": stamp, "bar_end_ts": stamp + flash.lens.TF_SECONDS[tf], "close": close,
        "high": close, "low": close - spread * flash.PIP, "tick_volume": volume,
        "forces": strengths(**forces),
    }


def table(db, tf):
    currency_columns = ", ".join(f"f_{c} REAL" for c in flash.lens.CURRENCIES)
    db.execute(f"""CREATE TABLE closed_{tf}(
        symbol TEXT, bar_time INTEGER, bar_time_utc INTEGER, created_at TEXT, is_forming INTEGER,
        open REAL, high REAL, low REAL, close REAL, tick_volume INTEGER, {currency_columns}
    )""")


def insert(db, tf, stamp, *, marker=None, created=None, forming=0, symbol="GBPUSD", close=1.301, **forces):
    values = (symbol, stamp, marker, created, forming, close, close + 0.001, close - 0.001,
              close, 100, *strengths(**forces).values())
    placeholders = ", ".join("?" for _ in values)
    db.execute(f"INSERT INTO closed_{tf} VALUES ({placeholders})", values)


@pytest.fixture(autouse=True)
def isolate_sqlite_snapshots(tmp_path, monkeypatch):
    monkeypatch.setattr(flash.lens, "TemporaryDirectory", partial(TemporaryDirectory, dir=tmp_path))


@pytest.fixture
def cold_db(tmp_path, monkeypatch):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)

    source = tmp_path / "cold.db"
    monkeypatch.setattr(flash, "datetime", FixedClock)
    monkeypatch.setattr(flash, "SOURCE_DB", source)
    monkeypatch.setattr(flash.news, "LEDGER_PATH", tmp_path / "ledger.json")
    monkeypatch.delenv("V10_DRIVE_EXPORTS_DIR", raising=False)
    with closing(sqlite3.connect(source)) as db:
        table(db, "m1")
        insert(db, "m1", STAMP - 60)
        db.commit()
    return source


def test_normalisation_utc_dedoublonnage_et_epps(tmp_path):
    source = tmp_path / "clocks.db"
    with closing(sqlite3.connect(source)) as db:
        table(db, "m1")
        insert(db, "m1", STAMP - 600, close=1.31)
        insert(db, "m1", STAMP - 600 + 7200, marker=123, close=1.32)
        insert(db, "m1", STAMP - 540 + 7200, created=NOW.isoformat(), close=1.33)
        insert(db, "m1", STAMP - 480, forming=1)
        insert(db, "m1", STAMP - 420, symbol="EURUSD")
        insert(db, "m1", STAMP)
        db.commit()
    with flash.lens.cold_connection(source) as db:
        result = flash.load_bars(db, "m1", STAMP)
        assert db.execute("PRAGMA query_only").fetchone()[0] == 1
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    assert [b["ts_utc"] for b in result] == [STAMP - 600, STAMP - 540]
    assert [b["close"] for b in result] == [1.31, 1.33]
    assert result[0]["forces"] == {"gbp": 50, "usd": 50}


def test_w1_uniquement_murs_et_sum8_d1(tmp_path):
    source = tmp_path / "htf.db"
    with closing(sqlite3.connect(source)) as db:
        table(db, "w1")
        table(db, "d1")
        week = flash.lens.TF_SECONDS["w1"]
        insert(db, "w1", STAMP - week - 3600, gbp=80, usd=20)
        insert(db, "w1", STAMP - week + 3600, close=1.4)
        insert(db, "d1", STAMP - 86400, **dict.fromkeys(flash.lens.CURRENCIES, 30))
        db.commit()
    with flash.lens.cold_connection(source) as db:
        week = flash.load_bars(db, "w1", STAMP)
        daily = flash.load_bars(db, "d1", STAMP)
    assert len(week) == 1 and week[0]["forces"] == {}
    assert daily[0]["close"] == 1.301 and daily[0]["forces"] == {}
    bars = dict(w1=week, d1=daily, m1=[bar(STAMP - 60, "m1")], m5=[])
    walls = flash.wall_lines(bars, NOW)
    assert "Prev W1 H/L · 1.30200 (+10.0p) / 1.30000 (-10.0p)" in walls
    assert "plus proche HTF 10.0p · Espace libre (>= 10p)" in walls[0]
    assert any(line.startswith("Jour H/L · 1.30100 (+0.0p)") for line in walls)


def test_copie_froide_lit_les_pages_wal_sans_les_publier(tmp_path):
    source = tmp_path / "source-wal.db"
    with closing(sqlite3.connect(source)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        table(writer, "m1")
        insert(writer, "m1", STAMP - 60)
        writer.commit()
        wal = source.with_suffix(".db-wal")
        before = wal.read_bytes()
        with flash.lens.cold_connection(source) as reader:
            snapshot = Path(reader.execute("PRAGMA database_list").fetchone()[2])
            assert snapshot.is_relative_to(tmp_path)
            assert list(snapshot.parent.iterdir()) == [snapshot]
            assert len(flash.load_bars(reader, "m1", STAMP)) == 1
        assert wal.read_bytes() == before


@pytest.mark.parametrize(("gap", "expected"), [(5, "ACTIF"), (-5, "ACTIF"), (5.01, "HORS GLU")])
def test_glu_h1(gap, expected, monkeypatch, tmp_path):
    monkeypatch.setattr(flash.news, "LEDGER_PATH", tmp_path / "absent.json")
    bars = {tf: [] for tf in ("w1", *flash.TFS)}
    bars["h1"] = [bar(STAMP - 3600, "h1", gbp=50 + gap)]
    report, _ = flash.build_report(bars, NOW)
    assert f"Glu H1 {expected}" in report


@pytest.mark.parametrize(("m30", "h4", "status"), [
    ((75, 35), (40, 60), "AMORCE (M30 contre H4)"),
    ((75, 35), (60, 40), "SATURATION (M30 aligné H4)"),
    ((60, 50), (60, 40), "RELAIS"),
    ((55, 45), (44, 56), "CONTRE H4 (hors extrême)"),
    ((54, 45), (44, 56), "NEUTRE"),
    ((55, 45), (45, 55), "NEUTRE"),
    ((75, 35), (55, 45), "NEUTRE"),
])
def test_cascade(m30, h4, status):
    assert flash.cascade_status(dict(zip(("gbp", "usd"), m30)), dict(zip(("gbp", "usd"), h4))) == status


def test_age_et_logit_sur_barres_contigues():
    bars = [bar(STAMP + offset, "m15", gbp=g, usd=u)
            for offset, g, u in [(-4500, 72, 50), (-2700, 25, 55), (-1800, 75, 45), (-900, 80, 40)]]
    assert flash.extreme_age(bars, "m15") == 2
    change = flash.logit_change(bars, "m15")
    assert change["gbp"] - change["usd"] == pytest.approx(
        flash.logit(80) - flash.logit(40) - (flash.logit(75) - flash.logit(45))
    )
    assert flash.logit_change([bars[0], bars[-1]], "m15") == {}


def test_emax_force_fantome():
    old = bar(STAMP - 1800, "m15")
    new = bar(STAMP - 900, "m15", jpy=85)
    pole, energy, residual = flash.basket_pole(flash.logit_change([old, new], "m15"))
    assert (pole, energy, residual) == ("jpy", pytest.approx(87.5), 0.0)
    change = dict.fromkeys(flash.lens.CURRENCIES, 0.2)
    change.update(jpy=5.0, gbp=0.5)
    assert flash.basket_pole(change)[2] == pytest.approx(0.3)
    assert flash.basket_pole(dict.fromkeys(flash.lens.CURRENCIES, 0)) is None


def test_sir_et_mediane_causale_hors_rollover():
    day = int(datetime(2026, 12, 2, tzinfo=UTC).timestamp())
    previous = [bar(day + 19 * 3600 + i * 300, "m5") for i in range(20)]
    rollover_bars = [bar(day + 21 * 3600 + i * 300, "m5", spread=100, volume=2500) for i in range(24)]
    current = bar(day + 23 * 3600, "m5", spread=20, volume=400)
    assert flash.sir(current) == pytest.approx(1.0)
    micro, result = flash.microscope([*previous, *rollover_bars, current])
    assert "SIR 1.00 / médiane 20 1.00" in micro
    assert "EXPANSION · vol_rel 4.00 · rng_rel 2.00 · KER(3) —" in result
    consecutive = [bar(day + i * 300, "m5", close=price) for i, price in enumerate((1.1, 1.2, 1.1, 1.2))]
    assert flash.efficiency(consecutive) == pytest.approx(1 / 3)


@pytest.mark.parametrize(("spread", "volume", "relative_sir", "status"), [
    (12.5, 125, "1.12", "EXPANSION"),
    (10, 160, "0.79", "ABSORPTION"),
    (12.5, 90, "1.32", "VIDE DE LIQUIDITÉ"),
    (12.5, 100, "1.25", "NORMAL"),
    (8, 80, "0.89", "COMPRESSION"),
])
def test_effort_resultat_et_sir_rel(spread, volume, relative_sir, status):
    history = [bar(STAMP - 300 * i, "m5") for i in range(21, 1, -1)]
    current = bar(STAMP - 300, "m5", spread=spread, volume=volume)
    micro, result = flash.microscope([*history, current])
    assert f"sir_rel {relative_sir}" in micro
    assert result.startswith(f"Effort/Résultat {status} ·")


@pytest.mark.parametrize(("now", "delay", "expected"), [
    (NOW, timedelta(minutes=5), False),
    (NOW, timedelta(minutes=5, seconds=1), True),
    (NOW.replace(hour=21), timedelta(minutes=10), False),
    (NOW.replace(hour=23), timedelta(minutes=10), True),
    (NOW + timedelta(days=3), timedelta(minutes=10), False),
    (NOW + timedelta(days=4), timedelta(minutes=10), False),
])
def test_alerte_fraicheur_m1(now, delay, expected):
    close = int((now - delay).timestamp())
    header, alert = flash.database_freshness({"bar_end_ts": close}, now)
    assert ("ALERTE DB FIGÉE" in header) is expected
    if expected:
        assert alert == header and f"{delay.total_seconds() / 60:.2f} min" in alert
    else:
        assert alert is None


def mobile_bars(now=NOW, *, h1=60, m30=75, h4=30, m5=55, m1=55, volume=100,
                close=1.301, wall_pips=10, ghost=False, delay=0, spread=10):
    stamp = int(now.timestamp())
    bars = {tf: [] for tf in ("w1", *flash.TFS)}
    for tf, gbp in (("h4", h4), ("h1", h1), ("m30", m30), ("m15", 60)):
        duration = flash.lens.TF_SECONDS[tf]
        old_gbp = gbp + 1 if tf == "h4" else gbp - 1
        if tf == "m15":
            old_gbp = gbp
        bars[tf] = [bar(stamp - 2 * duration, tf, gbp=old_gbp, eur=60),
                    bar(stamp - duration, tf, gbp=gbp, eur=60,
                        jpy=85 if tf == "m15" and ghost else 50)]
    bars["d1"] = [bar(stamp - 90000, "d1", close=close + 30 * flash.PIP, spread=80)]
    bars["w1"] = [bar(stamp - 608400, "w1", close=close + 50 * flash.PIP, spread=50 + wall_pips)]
    bars["m5"] = [bar(stamp - 300 * i, "m5") for i in range(21, 1, -1)]
    bars["m5"].append(bar(stamp - 300, "m5", gbp=m5, volume=volume, spread=spread))
    bars["m1"] = [bar(stamp - 60 * (delay + 1), "m1", close=close, gbp=m1)]
    return bars


@pytest.mark.parametrize(("changes", "light", "motif"), [
    ({}, "🟢", "Amorce"),
    ({"h4": 70, "m30": 61}, "🟢", "Relais"),
    ({"h4": 70}, "🟡", "Saturation"),
    ({"wall_pips": 9.99}, "🟡", "Mur proche"),
    ({"volume": 99.9}, "🟡", "volume M5 faible"),
    ({"m5": 45}, "🟡", "M5 à contre-sens"),
    ({"m1": 45}, "🟡", "M1 à contre-sens"),
    ({"h1": 55, "wall_pips": 9}, "🔴", "Glu H1"),
    ({"ghost": True}, "🔴", "Force fantôme JPY"),
])
def test_telegram_feux(tmp_path, monkeypatch, changes, light, motif):
    monkeypatch.setattr(flash.news, "LEDGER_PATH", tmp_path / "absent.json")
    _, telegram = flash.build_report(mobile_bars(**changes), NOW)
    posture = telegram.splitlines()[1]
    assert posture.startswith(light) and motif in posture


def test_telegram_mobile_et_fiche_inchangee(tmp_path, monkeypatch):
    monkeypatch.setattr(flash.news, "LEDGER_PATH", tmp_path / "absent.json")
    report, telegram = flash.build_report(mobile_bars(delay=6), NOW)
    lines = telegram.splitlines()
    assert len(lines) == 8
    assert lines[0] == "🇬🇧🇺🇸 GBP/USD · 13:00 Paris (12:00U) · 🔥 OVERLAP NY · ⚠️ DB FIGÉE (+6.00 min)"
    assert lines[2] == "📊 H4 -20.0 ↘ | H1 +10.0 ↗ | M30 +25.0 ↗ (AMORCE · 2 boug.) | M15 +10.0"
    assert lines[3] == "🧠 POURQUOI · Bloc EU uni · Panier sain · M5 Respire"
    assert lines[4] == ("🧱 OÙ (1.30100 · Espace libre 10.0p) · Haut D1 1.30400 (+30.0p)"
                        " | Bas D1/W1 1.30000 (-10.0p) | Jour 1.30000–1.30100")
    assert "✅ SI M5 franchit 1.30100 et M1 tient" in lines[5]
    assert "❌ SI M5 repasse au-dessous de 1.30100" in lines[6]
    assert lines[7].endswith("⛔ Prochain veto : WMR FIX 16:45 Paris")
    assert not any(term in telegram for term in ("KER", "dLogit", "vol_rel"))
    assert len(report.splitlines()) <= 35
    # Empreinte du rapport UTF-8 produit sur ces mêmes barres avant le changement Telegram.
    assert hashlib.sha256(report.encode("utf-8")).hexdigest() == "056a798ebade3b4de48a8e90044a3cc179cb7a25e7668e9182d3d86a977d52ee"


@pytest.mark.parametrize(("hour", "minute", "session", "light", "motif"), [
    (6, 59, "🌙 ASIE", "🔴", "Session Asie"),
    (7, 0, "🌅 LONDRES", "🟢", "Amorce"),
    (10, 0, "⏳ MI-LONDRES (vol prudent)", "🟡", "Créneau prudent"),
    (15, 45, "⛔ VETO WMR FIX", "🔴", "Fix en cours"),
    (16, 5, "🌆 FIN NY", "🟡", "Créneau prudent"),
    (21, 0, "⛔ VETO ROLLOVER", "🔴", "Rollover en cours"),
])
def test_telegram_sessions(tmp_path, monkeypatch, hour, minute, session, light, motif):
    monkeypatch.setattr(flash.news, "LEDGER_PATH", tmp_path / "absent.json")
    now = NOW.replace(hour=hour, minute=minute)
    _, telegram = flash.build_report(mobile_bars(now, delay=6), now)
    header, posture, *_ = telegram.splitlines()
    assert session in header
    assert ("DB FIGÉE" in header) is (hour != 21)
    assert posture.startswith(light) and motif in posture


@pytest.mark.parametrize(("day", "delay", "flag"), [(2, 5, False), (2, 6, True), (5, 6, False), (6, 6, False)])
def test_telegram_fraicheur_m1(tmp_path, monkeypatch, day, delay, flag):
    monkeypatch.setattr(flash.news, "LEDGER_PATH", tmp_path / "absent.json")
    now = NOW.replace(day=day)
    _, telegram = flash.build_report(mobile_bars(now, delay=delay), now)
    assert ("DB FIGÉE" in telegram.splitlines()[0]) is flag


@pytest.mark.parametrize(("spread", "volume", "label"), [
    (12.5, 125, "Expansion"), (10, 160, "Absorption"), (12.5, 90, "Vide liq."),
    (8, 80, "Compression"), (12.5, 100, "Respire"),
])
def test_telegram_effort_m5_sans_panier(tmp_path, monkeypatch, spread, volume, label):
    monkeypatch.setattr(flash.news, "LEDGER_PATH", tmp_path / "absent.json")
    bars = mobile_bars(spread=spread, volume=volume)
    bars["m5"][-1]["forces"]["jpy"] = 95
    _, telegram = flash.build_report(bars, NOW)
    assert f"Panier sain · M5 {label}" in telegram.splitlines()[3]


def test_telegram_news_et_heure_paris_ete(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger.json"
    monkeypatch.setattr(flash.news, "LEDGER_PATH", ledger)
    ledger.write_text('''[
        {"event_utc":"2026-07-02T12:05:00Z","title":"Statistique britannique","currency":"GBP","impact":"High"}
    ]''', encoding="utf-8")
    now = NOW.replace(month=7)
    _, telegram = flash.build_report(mobile_bars(now), now)
    lines = telegram.splitlines()
    assert "14:00 Paris (12:00U)" in lines[0]
    assert lines[1] == "🔴 MAINS DANS LES POCHES — Annonce majeure GBP à ±5 min"
    assert lines[7] == ("⏰ QUAND · Annonce à ±5 min GBP Statistique britannique à 14:05 Paris"
                        " · ⛔ Prochain veto : WMR FIX 17:45 Paris")
    earlier = now - timedelta(seconds=1)
    _, telegram = flash.build_report(mobile_bars(earlier), earlier)
    assert "Annonce à ±5 min" not in telegram


def test_macro_du_jour_alerte_et_veto(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger.json"
    monkeypatch.setattr(flash.news, "LEDGER_PATH", ledger)
    ledger.write_text("""[
        {"event_utc":"2026-12-02T15:40:00Z","title":"Statistique britannique","currency":"GBP","impact":"High"},
        {"event_utc":"2026-12-02T12:15:00Z","title":"Statistique japonaise","currency":"JPY","impact":"High"}
    ]""", encoding="utf-8")
    day, alert, veto = flash.macro_lines(NOW + timedelta(hours=3, minutes=45))
    assert "[CORE] GBP" in day and "[BASKET] JPY" in day
    assert alert.startswith("ALERTE Tier-1 ±5 min") and "[CORE] GBP" in alert
    assert "Veto en cours · WMR_FIX" in veto and "ROLLOVER" in veto


def test_dry_run(cold_db, tmp_path, monkeypatch, capsys):
    out, drive = tmp_path / "out", tmp_path / "drive"
    drive.mkdir()
    monkeypatch.setattr(flash, "send_flash", lambda _: pytest.fail("Envoi pendant le dry-run"))
    assert flash.main(["--dry-run", "--send-telegram", "--out-dir", str(out), "--drive-dir", str(drive)]) == 0
    report, telegram = capsys.readouterr().out.split("\nAperçu Telegram\n")
    assert len(report.rstrip().splitlines()) <= 35
    assert len(telegram.splitlines()) == 8
    assert "OBSERVATION_ONLY" in report and "Paris" in report
    assert "Fraîcheur DB · retard M1 0.00 min" in report
    assert "M1  | 02/12 12:00 | 1.30100" in report
    assert not out.exists() and not list(drive.iterdir())


def test_ecriture_atomique_et_drive(cold_db, tmp_path, monkeypatch):
    out, drive = tmp_path / "out", tmp_path / "drive"
    out.mkdir()
    drive.mkdir()
    latest = out / flash.LATEST_NAME
    latest.write_text("version précédente", encoding="utf-8")
    monkeypatch.setenv("V10_DRIVE_EXPORTS_DIR", str(drive))
    monkeypatch.setattr(flash, "send_flash", lambda _: pytest.fail("Envoi sans demande"))
    replace = flash.lens.os.replace
    attempts = 0

    def replace_once_locked(source, destination):
        nonlocal attempts
        assert source.parent == destination.parent and source.suffix == ".tmp"
        if destination == latest:
            attempts += 1
            assert latest.read_text(encoding="utf-8") == "version précédente"
            if attempts == 1:
                raise PermissionError("Verrou Windows simulé")
        replace(source, destination)

    monkeypatch.setattr(flash.lens.os, "replace", replace_once_locked)
    assert flash.main(["--out-dir", str(out)]) == 0
    archives = [p for p in out.iterdir() if re.fullmatch(r"brief_flash_\d{4}-\d{2}-\d{2}_\d{4}\.txt", p.name)]
    assert len(archives) == 1 and attempts == 2
    assert latest.read_bytes() == archives[0].read_bytes() == (drive / flash.LATEST_NAME).read_bytes()
    assert sorted(p.suffix for p in out.iterdir()) == [".txt", ".txt"]
    assert list(drive.iterdir()) == [drive / flash.LATEST_NAME]


def test_telegram_opt_in_sans_fuite(cold_db, tmp_path, monkeypatch, capsys, caplog):
    from scripts import v10_telegram_notifier as notifier

    token, chat = "123456:SECRET_FICTIF", "-98765432"
    config = tmp_path / "telegram.json"
    config.write_text(f'{{"BOT_TOKEN":"{token}","CHAT_ID":"{chat}"}}', encoding="utf-8")
    monkeypatch.setattr(notifier, "CONFIG_PATH", config)
    out, drive = tmp_path / "out", tmp_path / "drive"
    drive.mkdir()
    calls = []

    def unavailable(request, *, timeout, context):
        assert token in request.full_url and chat in request.data.decode()
        assert json.loads(request.data)["text"].startswith("🇬🇧🇺🇸 GBP/USD · 13:00 Paris")
        calls.append(timeout)
        raise urllib.error.URLError(f"{token} {chat}")

    monkeypatch.setattr(notifier.urllib.request, "urlopen", unavailable)
    assert flash.main(["--send-telegram", "--out-dir", str(out), "--drive-dir", str(drive)]) == 0
    assert calls == [3]
    console = capsys.readouterr()
    assert "Envoi Telegram indisponible" in console.err
    for text in (console.out, console.err, caplog.text,
                 *(file.read_text(encoding="utf-8") for file in (*out.iterdir(), *drive.iterdir()))):
        assert token not in text and chat not in text


def test_telegram_sans_configuration(cold_db, tmp_path, monkeypatch, capsys):
    from scripts import v10_telegram_notifier as notifier

    monkeypatch.setattr(notifier, "CONFIG_PATH", tmp_path / "missing.json")
    monkeypatch.setattr(flash.lens, "PRODUCTION_ROOT", tmp_path)
    monkeypatch.setattr(notifier, "send_telegram", lambda *a, **k: pytest.fail("Envoi sans configuration"))
    assert flash.main(["--send-telegram", "--out-dir", str(tmp_path / "out")]) == 0
    assert capsys.readouterr().err == "Envoi Telegram indisponible.\n"
