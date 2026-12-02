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


@pytest.mark.parametrize("ghost", [False, True])
def test_telegram_mobile_avec_retard_et_panier(tmp_path, monkeypatch, ghost):
    monkeypatch.setattr(flash.news, "LEDGER_PATH", tmp_path / "absent.json")
    bars = {tf: [] for tf in ("w1", *flash.TFS)}
    for tf, gap in zip(flash.TELEGRAM_GAP_TFS, (-10, 0, 5, 10, 15)):
        duration = flash.lens.TF_SECONDS[tf]
        bars[tf] = [bar(STAMP - duration, tf, gbp=50 + gap, jpy=85 if tf == "m15" and ghost else 50)]
    bars["m15"].insert(0, bar(STAMP - 1800, "m15", gbp=60))
    bars["m1"] = [bar(STAMP - 420, "m1")]
    report, telegram = flash.build_report(bars, NOW)
    assert "G-U · H4 -10.0 / H1 +0.0 / M30 +5.0 / M15 +10.0 / M5 +15.0" in telegram.splitlines()
    assert ("FORCE FANTÔME · M15 JPY 87.5%" if ghost else "Panier sain") in telegram.splitlines()
    assert "ALERTE DB FIGÉE (retard 6.00 min)" in report.splitlines()
    assert "ALERTE DB FIGÉE (retard 6.00 min)" in telegram.splitlines()
    assert len(report.splitlines()) <= 35 and len(telegram.splitlines()) <= 10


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
    assert len(telegram.splitlines()) <= 10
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
        assert "V10 GBPUSD" in request.data.decode()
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
