import json
import sqlite3
from contextlib import closing, nullcontext
from datetime import datetime, timedelta, timezone
from functools import partial
from tempfile import TemporaryDirectory

import pytest

from core.v10 import v10_radar_balises as radar
from scripts import v10_brief_flash as flash
from scripts import v10_cockpit_pack as cockpit

UTC = timezone.utc
NOON = datetime(2026, 12, 2, 12, tzinfo=UTC)
STAMP = int(NOON.timestamp())


def bar(tf, end, gap=0, *, price=1.3, volume=100, **forces):
    return {"ts_utc": end - radar.TF_SECONDS[tf], "bar_end_ts": end, "close": price,
            "high": price + .0005, "low": price - .0005, "tick_volume": volume,
            "forces": {"gbp": 50 + gap, "usd": 50, **forces}}


def m1_series(start, gaps):
    return [bar("m1", start + i * 60, gap) for i, gap in enumerate(gaps)]


def test_sg_au_bord_droit_et_metriques_de_bloc():
    assert radar.sg([23] * 7) == (0, 0)
    assert radar.sg([k ** 2 + 3 * k for k in range(-6, 1)]) == (3, 2)
    assert radar.cohesion([1, 1, 1, 0]) == pytest.approx((.75, 3 ** .5))
    assert radar.cohesion([0, 0, 0, 0]) == (0, 0)
    assert radar.dominance(-3, 1) == pytest.approx(.5)
    assert radar.dominance(1, -3) == pytest.approx(-.5)
    assert radar.dominance(0, 0) == 0


@pytest.mark.parametrize("month, london, new_york", [(1, 7, 13), (4, 6, 12), (3, 7, 12)])
def test_vwap_ancres_et_dst(month, london, new_york):
    day = datetime(2026, month, 20, tzinfo=UTC)
    start = int(day.timestamp())
    bars = [bar("m5", start + 5 * 60, price=1.1)]
    for hour, price, volume in [(london + 1, 1.2, 200), (new_york, 1.3, 100)]:
        bars.extend(bar("m5", start + hour * 3600 + i * 300, price=price, volume=volume)
                    for i in range(1, 13))
    bars.append(bar("m5", start + (new_york + 1) * 3600 + 300, price=2))
    assert radar.anchored_vwaps(bars, day + timedelta(hours=london, minutes=55))["vwap_ldn"] is None
    before_ny = radar.anchored_vwaps(bars, day + timedelta(hours=new_york, minutes=55))
    assert before_ny["vwap_ny"] == pytest.approx(1.3)
    result = radar.anchored_vwaps(bars, day + timedelta(hours=new_york + 1))
    assert result["vwap_ldn_anchor_utc"][11:16] == f"{london + 1:02d}:00"
    assert result["vwap_ny_anchor_utc"][11:16] == f"{new_york:02d}:00"
    assert {key: result[key] for key in ("vwap_ldn", "vwap_ny", "vwap_day")} == pytest.approx({
        "vwap_ldn": (2 * 1.2 + 1.3) / 3, "vwap_ny": 1.3,
        "vwap_day": (1.1 + 24 * 1.2 + 12 * 1.3) / 37})


@pytest.mark.parametrize("volz, ratio, expected", [
    (1.2, .70, "ABSORPTION"), (1.2, .55, "ABSORPTION_FORTE"),
    (1.5, 1.25, "REJET_FORT"), (1, .85, "IMPULSION_REJET"),
    (.5, 1.55, None), (.5, 1.56, "VIDE_DE_CARNET"), (.51, 1.55, None), (1.2, .71, None),
])
def test_regimes(volz, ratio, expected):
    assert radar.regime(volz, ratio) == expected


def test_poc_m1_ignore_historique_aval_et_formante():
    cutoff = radar.M1_VOLUME_START
    bars = [bar("m1", cutoff, price=1.4, volume=10000)]
    bars.extend(bar("m1", cutoff + i * 60, price=1.3) for i in range(1, 61))
    bars.append(bar("m1", cutoff + 61 * 60, price=1.6, volume=10000))
    assert radar.poc_m1(bars, radar.utc(cutoff - 60)) is None
    assert radar.poc_m1(bars, radar.utc(cutoff + 59 * 60)) is None
    assert radar.poc_m1(bars, radar.utc(cutoff + 60 * 60)) == pytest.approx(1.3)


def test_hysteresis_glu_et_coalition(monkeypatch):
    engine = radar.Radar()
    start = STAMP - 2 * 3600
    h1 = [bar("h1", start + i * 3600, gap) for i, gap in enumerate((7, 5, 5.2, 6.4, 6.5))]
    records = list(engine.scan({"h1": h1}, start + 3600, start + 4 * 3600))
    assert [r["details"]["GLU_H1"]["active"] for r in records] == [True, False]
    block = dict.fromkeys(radar.BLOCKS[0], (1, 0))
    monkeypatch.setattr(radar, "cohesion", lambda _values: (1, 1.6))
    assert "COALITION" in engine.m15([], block)[0]
    monkeypatch.setattr(radar, "cohesion", lambda _values: (1, 1.3))
    assert not engine.m15([], block)[0]
    monkeypatch.setattr(radar, "cohesion", lambda _values: (1, 1.6))
    assert not engine.m15([], block)[0]
    monkeypatch.setattr(radar, "cohesion", lambda _values: (1, 1.19))
    assert not engine.m15([], block)[0]
    monkeypatch.setattr(radar, "cohesion", lambda _values: (1, 1.6))
    assert "COALITION" in engine.m15([], block)[0]


def test_antagoniste_du_meme_tf_et_couloir_m15():
    m15 = [bar("m15", STAMP + i * 900, gap) for i, gap in enumerate((8, 10, 8, 4, 5, 5, 6, 6, 12))]
    assert radar.repulsion(m15, "m15", 7, 5, 8, 1)
    assert not radar.repulsion(m15[1:], "m15", 7, 5, 8, 1)
    m15[2]["forces"]["gbp"] = 48
    assert not radar.repulsion(m15, "m15", 7, 5, 8, 1)
    m15 = [bar("m15", STAMP + i * 900, gap, jpy=jpy, eur=60)
           for i, (gap, jpy) in enumerate(((26, 18), (30, 15), (33, 12), (29, 17)))]
    assert radar.incurvations(m15, {}, {}) == [{
        "currency": "gbp", "antagonist": "jpy", "changes": {"gbp": [83, 79], "jpy": [12, 17]}}]


def test_hygiene_et_desarmement_meme_sans_barre():
    summer = datetime(2026, 7, 1, tzinfo=UTC)
    assert radar.hygiene(summer.replace(hour=14, minute=45), ()) == "WMR_FIX"
    assert radar.hygiene(summer.replace(hour=15, minute=5), ()) is None
    assert radar.hygiene(summer.replace(hour=20), ()) == "ROLLOVER"
    assert radar.hygiene(summer.replace(hour=22), ()) == "HORS_SESSION_ACTIVE"
    assert radar.hygiene(summer.replace(hour=5, minute=59), ()) == "HORS_SESSION_ACTIVE"
    assert radar.hygiene(summer.replace(hour=6), ()) is None
    assert radar.hygiene(NOON.replace(hour=6, minute=59), ()) == "HORS_SESSION_ACTIVE"
    assert radar.hygiene(NOON.replace(hour=7), ()) is None
    assert radar.hygiene(NOON.replace(hour=20, minute=59), ()) is None
    assert radar.hygiene(NOON.replace(hour=21), ()) == "ROLLOVER"
    assert radar.hygiene(NOON, [NOON + timedelta(minutes=5)]) == "NEWS_TIER_1"
    assert radar.hygiene(NOON, [NOON - timedelta(minutes=5, seconds=1)]) is None
    engine = radar.Radar()
    engine.armed_until = STAMP + 10 * 60
    assert list(engine.scan({}, STAMP, STAMP, [NOON])) == []
    assert engine.armed_until is None
    asia = STAMP - 6 * 3600
    engine.armed_at, engine.armed_until = asia - 300, asia + 1800
    m1 = m1_series(asia - 60, [-3, 7])
    assert not list(engine.scan({"m1": m1}, asia, asia))
    assert engine.armed_at is engine.armed_until is None


def test_eveil_m5_et_prolongation_m15_par_cloture():
    engine = radar.Radar()
    m1 = m1_series(STAMP - 120, [4, -4, 2, -2])
    m5 = [bar("m5", STAMP - 300, -1), bar("m5", STAMP, 1)]
    m5[0]["radar_jpy"], m5[1]["radar_jpy"] = 50, 50
    m15 = [bar("m15", STAMP + (i - 7) * 900, gap) for i, gap in enumerate([8] * 7 + [6, 12])]
    records = list(engine.scan({"m1": m1, "m5": m5, "m15": m15}, STAMP - 60, STAMP + 900))
    assert [(row["tf"], row["types"]) for row in records] == [
        ("M5", ["BASCULE_DUO"]), ("M1", ["CROISEMENT"]), ("M15", ["PINCEMENT_REPULSION"])]
    assert records[0]["details"]["BASCULE_DUO"]["gbp_usd_jpy"]
    assert records[1]["at_utc"] == (NOON + timedelta(minutes=1)).isoformat()
    assert records[0]["armed_until_utc"] == (NOON + timedelta(minutes=35)).isoformat()
    assert records[-1]["armed_until_utc"] == (NOON + timedelta(minutes=50)).isoformat()
    assert not list(engine.scan({}, STAMP + 50 * 60, STAMP + 50 * 60))
    assert engine.armed_until is None


@pytest.mark.parametrize("arm_tf", ["m5", "m15"])
def test_rearmement_m1_et_reprise_du_journal(arm_tf):
    engine = radar.Radar()
    before = dict(at_utc=radar.utc(STAMP - 240).isoformat(), tf="M1", types=["CROISEMENT"],
                  armed_until_utc=radar.utc(STAMP + 1800).isoformat())
    engine.remember(before)
    m1 = m1_series(STAMP - 60, [-3, 5, -2])
    if arm_tf == "m5":
        arm_bars = [bar("m5", STAMP - 300, -1), bar("m5", STAMP, 1)]
        for current in arm_bars:
            current["radar_jpy"] = 50
    else:
        arm_bars = [bar("m15", STAMP + (i - 8) * 900, gap)
                    for i, gap in enumerate([8] * 7 + [6, 12])]

    armed, = engine.scan({arm_tf: arm_bars, "m1": m1}, STAMP, STAMP)
    assert armed["tf"] == arm_tf.upper()
    assert engine.armed_at == STAMP and engine.armed_side == 1 and engine.last_m1 == STAMP - 240

    restored = radar.Radar()
    restored.remember(before)
    restored.remember(armed)
    for session in (engine, restored):
        assert not list(session.scan({"m1": m1}, STAMP, STAMP))
        assert session.armed_side == 1
        assert not list(session.scan({"m1": m1}, STAMP + 60, STAMP + 60))


@pytest.mark.parametrize("regime, glu", [("VIDE_DE_CARNET", False), (None, True)])
def test_blocage_m5_sans_consommer_le_plafond(monkeypatch, regime, glu):
    monkeypatch.setattr(radar, "effort", lambda _bars: {"volz": .4, "sir_rel": 1.6, "regime": regime})
    m5 = [bar("m5", STAMP - 300, -1), bar("m5", STAMP, 1)]
    m5[0]["radar_jpy"], m5[1]["radar_jpy"] = 50, 50
    m1 = m1_series(STAMP - 60, [-3, 5, -2])
    engine = radar.Radar()
    engine.glu = glu
    result = list(engine.scan({"m1": m1, "m5": m5}, STAMP, STAMP + 60))
    if glu:
        assert not result and not engine.counts and engine.armed_at is engine.armed_until is None
    else:
        assert result[0]["tf"] == "M5" and result[0]["types"] == ["BASCULE_DUO"]
        assert result[0]["regime"] == "VIDE_DE_CARNET"  # Contexte passif.


def test_m5_bascule_sortie_recente_ou_m15():
    m5 = [bar("m5", STAMP + (i - 5) * 300, gap)
          for i, gap in enumerate([25, 4, 3, 2, 1, -1])]
    engine = radar.Radar()
    assert engine.m5(m5, {"regime": None})["BASCULE_DUO"]["sorties_extreme"] == ["GBP"]
    assert not engine.m5(m5[1:], {"regime": None})
    engine.last_m15 = STAMP - 45 * 60
    assert "BASCULE_DUO" in engine.m5(m5[1:], {"regime": None})
    engine.last_m15 -= 60
    assert not engine.m5(m5[1:], {"regime": None})


def test_sir_causal_et_contact_vwap_intrabar():
    current = bar("m5", STAMP + 300, volume=400)
    baseline = bar("m5", STAMP - 86400 + 300, volume=100)
    other_hour = bar("m5", STAMP - 900, volume=900)
    rollover = bar("m5", STAMP - 14 * 3600 + 300, volume=9999)
    extra_recent = [bar("m5", STAMP - i * 300, volume=100) for i in range(19, 3, -1)]
    market = radar.effort([baseline, rollover, *extra_recent, other_hour, current])
    assert market["sir_rel"] == pytest.approx(.5)
    recent = [bar("m5", STAMP - i * 300, volume=100 + i) for i in range(20, 0, -1)]
    yesterday = bar("m5", STAMP - 20 * 3600, volume=130)
    assert radar.effort([yesterday, rollover, *recent[1:], current]) == radar.effort(
        [yesterday, *recent[1:], current])
    same_hour = [bar("m5", STAMP - day * 86400 + 300, volume=25) for day in range(5, 0, -1)]
    assert radar.effort([*same_hour, *recent, current])["sir_rel"] == pytest.approx(.25)
    assert radar.effort([rollover])["sir_rel"] is None
    levels = dict(vwap_ldn=1.3008, vwap_ny=1.3009, vwap_day=None, poc_m1=None)
    reasons = radar.Radar().m5(
        [bar("m5", STAMP), current], {**market, **levels, "regime": "ABSORPTION"})
    assert "VOLUME_VWAP" not in reasons


def test_repulsion_et_refractaire_m1():
    engine = radar.Radar(daily_cap=3)
    engine.armed_until = STAMP + 35 * 60
    series = m1_series(STAMP - 60, [-1, -2, -6, -6, 2, 2, 2, -4, -4, -4, -4, -4, 2])
    result = list(engine.scan({"m1": series}, STAMP, STAMP + 12 * 60))
    assert [(row["at_utc"][11:16], row["types"]) for row in result] == [
        ("12:01", ["REPULSION"]), ("12:11", ["CROISEMENT"])]
    assert radar.repulsion(m1_series(STAMP, [.9, 3.2, 6]), "m1", 2, 4, 1, 2)
    assert not radar.repulsion(m1_series(STAMP, [.9, -.1, 6]), "m1", 2, 4, 1, 2)


def test_refractaire_m1_de_dix_minutes_inclut_repulsion(monkeypatch):
    engine = radar.Radar()
    engine.armed_until = STAMP + 35 * 60
    engine.last_m1 = engine.last_type["m1", "REPULSION"] = STAMP
    monkeypatch.setattr(engine, "m1", lambda *args: {"REPULSION": {}, "VELOCITE": {}, "CROISEMENT": {}})
    bars = {"m1": m1_series(STAMP, [0] * 16)}
    records = list(engine.scan(bars, STAMP + 60, STAMP + 15 * 60))
    assert [(row["at_utc"][11:16], row["types"]) for row in records] == [
        ("12:10", ["REPULSION", "VELOCITE", "CROISEMENT"])]


def test_velocite_redevient_isolee_apres_filtrage():
    engine = radar.Radar()
    engine.armed_at = STAMP - 600
    engine.armed_until = STAMP + 600
    engine.last_type["m1", "CROISEMENT"] = STAMP - 60
    assert not list(engine.scan({"m1": m1_series(STAMP - 60, [-1, 7])}, STAMP, STAMP))


@pytest.mark.parametrize("before, after, prior, current, expected", [
    (75, 76, (2, 1), (1, -1), True),
    (25, 24, (-2, -1), (-1, 1), True),
    (75, 70, (2, -1), (-1, -1), True),
    (75, 74, (2, 1), (-1, 1), False),
    (55, 56, (2, 1), (1, -1), False),
])
def test_pliure_m30_dirigee_vers_interieur(monkeypatch, before, after, prior, current, expected):
    monkeypatch.setattr(radar, "derivatives", lambda *args: {"gbp": prior})
    bars = [bar("m30", STAMP - 1800, before - 50), bar("m30", STAMP, after - 50)]
    reasons = radar.Radar().ambient("m30", bars, {"gbp": current})
    assert ("PLIURE_M30" in reasons) == expected


def test_plafond_global_et_nouveau_jour():
    m5 = [bar("m5", STAMP + day * 86400 + i * 300, gap)
          for day in range(2) for i, gap in enumerate([-3, 3, 3, 3, -3, 3])]
    for current in m5:
        current["radar_jpy"] = 50
    engine = radar.Radar(1)
    result = list(engine.scan({"m5": m5}, STAMP, STAMP + 86400 + 25 * 60))
    assert [row["at_utc"][:16] for row in result] == ["2026-12-02T12:05", "2026-12-03T12:05"]


@pytest.mark.parametrize("tfs, blocked", [
    (["H1", "M30"] * 2, ("h1", "m30")),
    (["M1"] * 6, ("m1",)),
    (["H1", "M30"] + ["M1"] * 6, ("h1", "m30", "m1")),
])
def test_sous_plafonds_et_reserve_m15_m5_apres_rechargement(tfs, blocked):
    engine = radar.Radar()
    day = NOON.date()
    assert engine.daily_cap == flash.DEFAULT_DAILY_CAP == 16
    for index, tf in enumerate(tfs):
        engine.remember(dict(at_utc=radar.utc(STAMP + index * 60).isoformat(), tf=tf,
                             types=["TEST"], armed_until_utc=None))
    for tf in blocked:
        assert not engine.has_budget(tf, day)
        assert engine.has_budget(tf, day + timedelta(days=1))
    assert engine.has_budget("m5", day) and engine.has_budget("m15", day)


def test_watch_opt_in_sur_copie_froide_journal_et_telegram(tmp_path, monkeypatch, capsys):
    source = tmp_path / "source.db"
    with closing(sqlite3.connect(source)) as conn:
        ccys = ", ".join(f"f_{key} REAL" for key in flash.lens.CURRENCIES)
        conn.execute(f"""CREATE TABLE closed_m5 (
            symbol TEXT, bar_time INTEGER, bar_time_utc INTEGER, created_at TEXT, is_forming INTEGER,
            open REAL, high REAL, low REAL, close REAL, tick_volume INTEGER, warmup_ok INTEGER, {ccys})""")
        for delta, gbp, jpy, forming in [(-900, 80, 80, 1), (-600, 45, 50, 0), (-300, 56, 55, 0)]:
            when = STAMP + delta
            values = [({"gbp": gbp, "jpy": jpy}).get(key, 50) for key in flash.lens.CURRENCIES]
            conn.execute("INSERT INTO closed_m5 VALUES (" + ",".join("?" for _ in range(19)) + ")",
                         ("GBPUSD", when + 7200, when, NOON.isoformat(), forming, 1.301, 1.301, 1.299, 1.3,
                          100, 1, *values))
        conn.commit()
    before = source.read_bytes()
    monkeypatch.setattr(flash, "SOURCE_DB", source)
    monkeypatch.setattr(flash, "EXPORT_DIR", tmp_path / "default")
    monkeypatch.setattr(flash.lens, "TemporaryDirectory", partial(TemporaryDirectory, dir=tmp_path))
    monkeypatch.setattr(flash.news, "load_ledger", lambda: [])
    monkeypatch.setattr(flash, "run_cycle", lambda *args, **kwargs: 0)
    sent = []
    monkeypatch.setattr(flash, "send_flash", lambda message: not sent.append(message))

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return (NOON + timedelta(minutes=1)).astimezone(tz)

    monkeypatch.setattr(flash, "datetime", FixedClock)
    args = ["--watch", "--once", "--out-dir", str(tmp_path)]
    assert flash.main(args) == 0
    assert not sent
    assert not list(tmp_path.glob("radar_balises*"))
    assert flash.main(args + ["--enable-balises"]) == 0
    journal = tmp_path / "radar_balises_2026-12-02.jsonl"
    record, = map(json.loads, journal.read_text(encoding="utf-8").splitlines())
    with journal.open("ab") as stream:
        stream.write(b'{tronque\n\xff\n{}\n')
    assert flash.main(args + ["--enable-balises"]) == 0  # Reprise sans doublon.
    assert capsys.readouterr().err.count("ligne ignorée") == 3
    assert len(sent) == 1 and len(sent[0].splitlines()) <= 7 and sent[0].startswith("⚡ FLASH M5")
    assert (tmp_path / "radar_balises.lock").exists()
    assert not flash.EXPORT_DIR.exists()
    assert record["at_utc"] == NOON.isoformat()
    assert record["details"]["BASCULE_DUO"]["gbp_usd_jpy"]
    assert record["sg_v0"] == {}  # Pas de calcul avec un historique incomplet.
    assert record["observe_only"]
    assert "VWAP_LDN 1.30000" in radar.telegram(dict(record, vwap_ldn=1.3))
    assert "VWAP_NY 1.30100" in radar.telegram(dict(record, vwap_ldn=1.3, vwap_ny=1.301))

    monkeypatch.setattr(cockpit, "COLD_DB", source)
    replay_dir = tmp_path / "replay"
    assert radar.main(["--replay", "2026-12-02", "--out-dir", str(replay_dir)]) == 0
    assert json.loads((replay_dir / journal.name).read_text(encoding="utf-8")) == record
    assert "13:00 CET Paris / 14:00 GMT+2 MT4 · M5 · BASCULE_DUO" in capsys.readouterr().out
    assert len(sent) == 1
    assert source.read_bytes() == before
    with closing(flash.lens.open_readonly(source)) as conn:
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
        assert not flash.load_bars(conn, "m1", STAMP, radar=True)
        m5 = flash.load_bars(conn, "m5", STAMP, radar=True)
        assert len(m5) == 2
        # B#1: radar=True → full_basket=True → 8 forces ; sum8 peut être None si warmup inconnu
        assert all(set(row["forces"]) == set(flash.lens.CURRENCIES) for row in m5)


def test_watch_saute_io_hors_cloture_m5_et_rattrape_un_cycle(tmp_path, monkeypatch):
    watch = flash.RadarWatch(12, tmp_path)
    opens = []
    sent = []
    m5 = [bar("m5", STAMP - 300, -1), bar("m5", STAMP, 1)]
    for current in m5:
        current["radar_jpy"] = 50
    monkeypatch.setattr(flash, "radar_events", lambda: [])
    monkeypatch.setattr(flash.lens, "cold_connection", lambda source: nullcontext(opens.append(source)))
    monkeypatch.setattr(flash, "load_bars", lambda _, tf, *args, **kwargs: m5 if tf == "m5" else [])
    monkeypatch.setattr(flash, "send_flash", lambda message: not sent.append(message))
    watch.cursor = STAMP + 60
    assert watch.cycle(NOON + timedelta(minutes=3)) == 0
    assert watch.cursor == STAMP + 120 and not opens

    watch.cursor = STAMP - 60
    assert watch.cycle(NOON + timedelta(minutes=3)) == 0
    assert watch.cursor == STAMP + 120 and len(opens) == len(sent) == 1
    assert "13:00 Paris" in sent[0]

    blocked = flash.RadarWatch(12, tmp_path / "veto")
    blocked.cursor = STAMP - 60
    monkeypatch.setattr(flash, "radar_events", lambda: [NOON + timedelta(minutes=7)])
    assert blocked.cycle(NOON + timedelta(minutes=3)) == 0
    assert not blocked.journal(NOON.date()).exists()

def test_m5_flat_disarms_before_same_minute_m1(monkeypatch):
    engine = radar.Radar()
    engine.armed_at, engine.armed_until, engine.armed_side = STAMP - 600, STAMP + 1500, 1
    monkeypatch.setattr(engine, "m5", lambda *args: {"BASCULE_DUO": {}})
    monkeypatch.setattr(engine, "m1", lambda *args: pytest.fail("M1 evaluated during disarm minute"))
    series = {"m5": [bar("m5", STAMP - 300, 5), bar("m5", STAMP, 5)],
              "m1": [bar("m1", STAMP - 60, -8), bar("m1", STAMP, 8)]}
    record, = engine.scan(series, STAMP, STAMP)
    assert record["tf"] == "M5" and record["armed_until_utc"] is None
    assert engine.armed_at is engine.armed_until is engine.armed_side is None


def test_m5_reverse_disarms_then_rearms_new_side(monkeypatch):
    engine = radar.Radar()
    engine.armed_at, engine.armed_until, engine.armed_side = STAMP - 600, STAMP + 1500, 1
    monkeypatch.setattr(engine, "m5", lambda *args: {"BASCULE_DUO": {}})
    series = {"m5": [bar("m5", STAMP - 300, 5), bar("m5", STAMP, 4)]}
    record, = engine.scan(series, STAMP, STAMP)
    assert record["armed_side"] == engine.armed_side == -1
    assert record["armed_until_utc"] == (NOON + timedelta(minutes=35)).isoformat()
    assert engine.armed_at == STAMP


@pytest.mark.parametrize("currency,changes", [
    ("gbp", {"gbp": [84.19, 82.93], "jpy": [16.36, 21.84]}),
    ("usd", {"usd": [16.36, 21.84], "gbp": [84.19, 82.93]}),
])
def test_m15_incurvation_arms_turn_direction(monkeypatch, currency, changes):
    engine = radar.Radar()
    turn = {"currency": currency, "antagonist": "jpy" if currency == "gbp" else "gbp",
            "changes": changes}
    monkeypatch.setattr(engine, "m15", lambda *args: ({"INCURVATION": [turn]}, {}))
    series = {"m15": [bar("m15", STAMP - 900, 2), bar("m15", STAMP, 4)]}
    record, = engine.scan(series, STAMP, STAMP)
    assert record["armed_side"] == engine.armed_side == -1
    assert record["armed_until_utc"] == (NOON + timedelta(minutes=35)).isoformat()


def test_sg_rejects_middle_gap_even_with_correct_endpoints():
    offsets = [0, 1, 2, 2, 4, 5, 6]
    bars = [bar("m15", STAMP + i * 900, i) for i in offsets]
    assert radar.derivatives(bars, "m15", radar.DUO) == {}
    bars[3] = bar("m15", STAMP + 3 * 900, 3)
    assert set(radar.derivatives(bars, "m15", radar.DUO)) == set(radar.DUO)


def test_tier1_echo_uses_close_and_includes_exactly_sixty_minutes(monkeypatch):
    event = NOON - timedelta(hours=1)
    assert radar.hygiene(event + timedelta(minutes=5), [event]) == "NEWS_TIER_1"
    assert "ECHO_TIER1" not in radar.news.hygiene_tags(event + timedelta(minutes=5), [event])
    assert "ECHO_TIER1" not in radar.news.hygiene_tags(NOON + timedelta(seconds=1), [event])
    engine = radar.Radar()
    monkeypatch.setattr(engine, "m15", lambda *args: ({"PINCEMENT_REPULSION": {}}, {}))
    bars = [bar("m15", STAMP - 900, 2), bar("m15", STAMP, 4)]
    record, = engine.scan({"m15": bars}, STAMP, STAMP, [event])
    assert record["hygiene_tags"] == ["ECHO_TIER1"]
    assert record["echo_tier1_age_minutes"] == [60]
    assert "ECHO_TIER1 (60 min)" in radar.telegram(record)


def test_m15_cooldown_crosses_types(monkeypatch):
    engine = radar.Radar()
    sequence = iter(("INCURVATION", "COALITION", "PINCEMENT_REPULSION"))
    monkeypatch.setattr(engine, "m15", lambda *args: ({next(sequence): {}}, {}))
    bars = [bar("m15", STAMP + i * 900, i) for i in range(-1, 3)]
    result = list(engine.scan({"m15": bars}, STAMP, STAMP + 1800))
    assert [row["types"] for row in result] == [["INCURVATION"], ["PINCEMENT_REPULSION"]]


def test_diagnostics_forces_pures_et_reserve_ny():
    parallel = [bar("m15", STAMP + i * 900, gbp=55 + i, usd=45 + i, eur=45 + i) for i in range(4)]
    assert radar.parallel_diagnostic(parallel) == "CONGESTION_PARALLELE"
    differential = [bar("m15", STAMP + i * 900, gap=0, gbp=60 - 4 * i,
                        usd=70 - i) for i in range(4)]
    assert radar.parallel_diagnostic(differential) == "CHUTE_DIFF"
    engine = radar.Radar()
    day = NOON.date()
    engine.group_counts[day, "before_ny"] = 10
    assert not engine.has_budget("m15", day, STAMP - 60)
    assert engine.has_budget("m15", day, STAMP)


def test_relation_m1_et_alerte_congestion():
    engine = radar.Radar()
    engine.armed_side = 1
    engine.m15_context = {"CONGESTION_PARALLELE"}
    m1 = m1_series(STAMP - 60, [2, -2])
    cut = {tf: [] for tf in radar.CONTEXT_TFS}
    cut["m1"] = m1
    record = engine.record("m1", NOON, m1[-1], cut, {}, {},
                           {"regime": None, "volz": None, "sir_rel": None},
                           {"CROISEMENT": {}})
    assert record["m1_relation"] == "REPLI_CONTRE"
    assert "VOLUME_VWAP" not in record["types"]


def test_escalier_m5_contexte_seul_et_renfort_bascule():
    engine = radar.Radar()
    alone = [bar("m5", STAMP + i * 300, gbp=value, usd=50)
             for i, value in enumerate((80, 75, 70, 65))]
    assert radar.staircase(alone, "m5")
    assert engine.m5(alone, {"regime": None}) == {}
    cross = [bar("m5", STAMP + i * 300, gbp=value, usd=50)
             for i, value in enumerate((80, 70, 60, 40))]
    reasons = engine.m5(cross, {"regime": None})
    assert list(reasons) == ["BASCULE_DUO"]
    assert reasons["BASCULE_DUO"]["escalier_m5"]


def test_horizon_cascade_opposee_et_bloc_eu_codirectionnel():
    cut = {tf: [] for tf in radar.CONTEXT_TFS}
    cut["h4"] = [bar("h4", STAMP, gbp=35, usd=57)]
    cut["m30"] = [bar("m30", STAMP, gbp=70, usd=35)]
    cut["h1"] = [bar("h1", STAMP, gbp=59.1, usd=28.4, eur=64.5)]
    result = radar.horizon_readings(cut)
    assert result["M30"]["cascade"] == "AMORCE"
    assert result["H1"]["bloc_eu"] == "UNI"
    cut["h4"] = [bar("h4", STAMP, gbp=57, usd=35)]
    assert radar.horizon_readings(cut)["M30"]["cascade"] == "SATURATION"
    cut["m30"] = [bar("m30", STAMP, gbp=55, usd=40)]
    assert radar.horizon_readings(cut)["M30"]["cascade"] == "RELAIS"
    cut["h1"] = [bar("h1", STAMP, gbp=59.1, usd=28.4, eur=20)]
    assert radar.horizon_readings(cut)["H1"]["bloc_eu"] == "FRACTURE"


def test_priorite_m15_sur_m30_a_quota_presque_epuise(monkeypatch):
    engine = radar.Radar()
    stamp = STAMP + 3600
    engine.group_counts[radar.utc(stamp).date(), "before_late"] = 12
    monkeypatch.setattr(engine, "m15", lambda *args: ({"INCURVATION": {}, "COALITION": {}}, {}))
    monkeypatch.setattr(engine, "ambient", lambda *args: {"PLIURE_M30": {}})
    bars = {tf: [bar(tf, stamp - radar.TF_SECONDS[tf], 1), bar(tf, stamp, 2)]
            for tf in ("m15", "m30")}
    result = list(engine.scan(bars, stamp, stamp))
    assert len(result) == 1
    assert result[0]["tf"] == "M15"
    assert result[0]["types"] == ["INCURVATION", "COALITION"]


@pytest.mark.parametrize("g,u,label", [
    ((50, 53, 56), (50, 47, 44), "ciseau"),
    ((50, 53, 56), (40, 43, 46), "parallèle"),
    ((60, 58, 56), (40, 42, 44), "pincement"),
    ((68, 72, 69), (40, 40, 40), "pliure"),
    ((45, 47, 55), (55, 53, 45), "croisé 0b"),
])
def test_courbes_geometrie_strictement_intra_tf(g, u, label):
    series = [bar("m15", STAMP + i * 900, gbp=g[i], usd=u[i], eur=85)
              for i in range(3)]
    line = radar.curve_line("m15", series)
    assert label in line and "E " not in line
    assert "→" in line and "G-U" not in line


def test_courbes_approche_extreme_w1_et_frontiere_epps():
    approach = [bar("m5", STAMP + i * 300, gbp=g, usd=45, eur=90)
                for i, g in enumerate((60, 63, 67))]
    assert "🔸" in radar.curve_line("m5", approach)
    approach[-1]["forces"]["gbp"] = 72
    assert "⚡" in radar.curve_line("m5", approach)
    assert "E " not in radar.curve_line("m5", approach)
    assert "E " not in radar.curve_line("m1", approach)
    warm = [dict(approach[-1], warmup_ok_observation=0, forces_observation={"gbp": 99, "usd": 1})]
    assert radar.curve_line("w1", warm) == "W1  ⚠️ chauffe (<600) · hors lecture"


def test_quatre_modeles_routage_sans_volz_double(tmp_path, monkeypatch):
    monkeypatch.setattr(flash.news, "LEDGER_PATH", tmp_path / "absent.json")
    point = flash.build_report(flash_bars := {tf: [] for tf in ("w1", *flash.TFS)}, NOON)[1]
    assert point.startswith("🗺️ POINT DE SITUATION") and point.count("VolZ") == 1
    base = {"at_utc": NOON.isoformat(), "tf": "M15", "types": ["COALITION"],
            "details": {"COALITION": {"USD": True}}, "price": 1.301,
            "curves_by_tf": {}, "armed_until_utc": None, "hygiene_tags": [],
            "regime": None, "volz": None, "sir_rel": None}
    structural = radar.telegram(base)
    assert structural.startswith("🎯 ALERTE RADAR") and "📈 COURBES CLÉS" in structural
    micro = radar.telegram(dict(base, tf="M5", types=["BASCULE_DUO"], details={"BASCULE_DUO": {}}))
    assert micro.startswith("⚡ FLASH M5") and 5 <= len(micro.splitlines()) <= 6
    assert micro.count("VolZ") == 1 and "G/U/E" not in micro
    veto = radar.telegram(dict(base, tf="H1", types=["GLU_H1"],
                               details={"GLU_H1": {"active": True}}))
    assert veto.startswith("⛔ VETO") and len(veto.splitlines()) <= 4


def test_reperes_extremes_attaches_a_la_bonne_devise():
    def line(g, u):
        return radar.curve_line("m30", [bar("m30", STAMP + i * 1800, gbp=g[i], usd=u[i])
                                        for i in range(3)])
    assert "G 65→69→71↗⚡ · U 45→45→44↘" in line((65, 69, 71), (45, 45, 44))
    assert "G 50→50→49↘ · U 65→68→71↗⚡" in line((50, 50, 49), (65, 68, 71))
    assert "G 60→63→67↗🔸 · U 45→44→43↘" in line((60, 63, 67), (45, 44, 43))
    assert "G 45→44→43↘ · U 40→37→34↘🔸" in line((45, 44, 43), (40, 37, 34))


def test_fleches_suivent_les_valeurs_affichees_et_d1_partiel():
    series = [bar("h4", STAMP + i * 14400, gbp=g, usd=u)
              for i, (g, u) in enumerate(((39, 62), (38, 63), (40, 64)))]
    assert "G 39→38→40↗ · U 62→63→64↗" in radar.curve_line("h4", series)
    series[-1]["forces"].update(gbp=38.2, usd=63.3)
    assert "G 39→38→38→ · U 62→63→63→" in radar.curve_line("h4", series)
    daily = [bar("d1", STAMP + i * 86400, gbp=g, usd=u) for i, (g, u) in
             enumerate(((50, 50), (34, 66), (33, 66)))]
    daily[0]["forces"] = {}
    assert "D1 🔴 -33 · G 34→33↘🔸 · U 66→66→🔸" in radar.curve_line("d1", daily)
    assert "D1 🔴 -33 · G 33🔸 · U 66🔸" in radar.curve_line("d1", daily[-1:])


def test_tension_armement_et_flash_direction_alignement():
    base = {"at_utc": NOON.isoformat(), "tf": "M15", "types": ["COALITION"],
            "details": {"COALITION": {}}, "price": 1.301, "curves_by_tf": {},
            "armed_until_utc": (NOON + timedelta(minutes=35)).isoformat(),
            "armed_side": -1, "hygiene_tags": [], "regime": None, "volz": None,
            "sir_rel": None, "context_gaps": {"H4": -24, "H1": 16, "M30": 29}}
    structural = radar.telegram(base)
    assert "H4 🔴 -24 vs H1 🟢 +16 vs M30 🟢 +29" in structural
    assert "surveillance vendeuse jusqu'à 13:35 Paris" in structural
    micro = dict(base, tf="M5", types=["BASCULE_DUO"],
                 details={"BASCULE_DUO": {}}, curves_by_tf={"M5": [
                     {"gbp": 54, "usd": 44}, {"gbp": 50, "usd": 48}, {"gbp": 47, "usd": 53}]},
                 forces_by_tf={"M15": {"gbp": 40, "usd": 60}})
    flash_text = radar.telegram(micro)
    assert "BASCULE DUO VENDEUSE · alignée H4/M15" in flash_text
    assert "G 54→50→47↘ · U 44→48→53↗" in flash_text
    micro["tf"] = "M1"
    micro["types"] = ["CROISEMENT"]
    micro["details"] = {"CROISEMENT": {}}
    micro["curves_by_tf"]["M1"] = micro["curves_by_tf"]["M5"]
    micro["m1_relation"] = "ALIGNE"
    assert "CROISEMENT VENDEUR · M1 ALIGNE" in radar.telegram(micro)


def test_fermeture_duo_en_sens_oppose_qui_se_rapproche_est_pincement():
    series = [bar("m5", STAMP + i * 300, gbp=g, usd=u)
              for i, (g, u) in enumerate(((54, 22), (50, 30), (47, 37)))]
    assert radar.curve_line("m5", series).endswith("pincement")


def test_telegram_flash_m5_rounds_gaps():
    """FLASH M5/M1 telegram uses round(G) - round(U) for gap display."""
    from core.v10.v10_radar_balises import telegram
    base = {
        "at_utc": NOON.isoformat(), "tf": "M5", "types": ["BASCULE_DUO"],
        "details": {"BASCULE_DUO": {}}, "price": 1.301, "curves_by_tf": {},
        "armed_until_utc": (NOON + timedelta(minutes=35)).isoformat(),
        "armed_side": 1, "hygiene_tags": [], "regime": None, "volz": None,
        "sir_rel": None, "context_gaps": {"H4": 10, "H1": 5, "M30": -3},
        "forces_by_tf": {"M15": {"gbp": 50, "usd": 50}},
        "curves_by_tf": {
            "M5": [
                {"gbp": 54.4, "usd": 44.3},  # round: 54 - 44 = 10
                {"gbp": 50.6, "usd": 48.2},  # round: 51 - 48 = 3
                {"gbp": 47.8, "usd": 53.1},  # round: 48 - 53 = -5
            ]
        }
    }
    text = telegram(base)
    # Gaps use rounded values: 54-44=10, 51-48=3, 48-53=-5
    # Spread display shows last two gaps: +3→-5
    assert "G 54→51→48↘" in text
    assert "U 44→48→53↗" in text
    assert "G-U +3→-5" in text
