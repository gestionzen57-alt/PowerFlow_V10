"""Tests for causal, observation-only GBPUSD processing."""
from contextlib import closing
from datetime import date, datetime, timezone
from html.parser import HTMLParser
import json
import math
import sqlite3

import pytest

from core.v10.v10_alert_router import AlertRouter, VETO
from core.v10.v10_cortex_observer import (
    CURRENCIES, EURGBP_VETO, EYE_SIGNATURES, S7, S8, S9, TF_SECONDS,
    ClosedBarQuantiles, EyeObserver, simplex_geometry,
)
from core.v10.v10_db_lens import cold_connection, clock_labels, load_bars, make_bar, paris_to_utc, time_masks
from core.v10.v10_htf_walls import HTFWalls
from scripts.v10_visual_lens import generate

TARGET = date(2026, 11, 12)
DAY = int(datetime(2026, 11, 12, tzinfo=timezone.utc).timestamp())
NOON = DAY + 12 * 3600


def _db(tmp_path):
    return tmp_path / "source.db"


def _row(conn, tf, start, *, symbol="GBPUSD", stamp=None, created_ts=None, created_at=None,
         warm=1, close=1.3, forces=None, forming=0):
    columns = ", ".join(f"f_{c} REAL" for c in CURRENCIES)
    conn.execute(f"""CREATE TABLE IF NOT EXISTS closed_{tf} (
        symbol TEXT, bar_time INTEGER, bar_time_utc INTEGER, created_ts INTEGER,
        created_at TEXT, warmup_ok INTEGER, open REAL, high REAL, low REAL, close REAL,
        tick_volume INTEGER, is_forming INTEGER, {columns})""")
    forces = forces or {}
    fields = (symbol, start, stamp, created_ts, created_at, warm, close, close + 0.0002,
              close - 0.0002, close, 220, forming, *(forces.get(c, 50) for c in CURRENCIES))
    conn.execute(f'INSERT INTO closed_{tf} VALUES ({",".join("?" for _ in fields)})', fields)


def _bar(tf, end, *, gbp=60, usd=45, eur=50, close=1.3005, high=None, low=None, volume=100, **other):
    forces = {**dict.fromkeys(CURRENCIES, 50), **other, "gbp": gbp, "usd": usd, "eur": eur}
    row = dict(bar_time=end - TF_SECONDS[tf], close=close, open=close,
               high=close + 0.0001 if high is None else high,
               low=close - 0.0001 if low is None else low, tick_volume=volume, warmup_ok=1,
               **{f"f_{c}": v for c, v in forces.items()})
    return make_bar(row, tf)


def _eye():
    walls = HTFWalls({"d1": [_bar("d1", DAY, high=1.301, low=1.2800)]})
    return EyeObserver(walls)


def test_h1_veto_expires_after_five_bars_and_refreshes():
    eye = _eye()
    eye.feed("h1", _bar("h1", NOON, gbp=50, usd=48))
    assert eye.h1_veto is True
    eye.feed("h1", _bar("h1", NOON + 3600, gbp=50, usd=48))
    eye.feed("m1", _bar("m1", NOON + 5 * 3600, gbp=60, usd=45))
    assert eye.h1_veto is True
    eye.feed("m1", _bar("m1", NOON + 6 * 3600, gbp=60, usd=45))
    assert eye.h1_veto is None


def _event(events, signature):
    return next(event for event in events if event["signature"] == signature)


def test_atomic_wal_copy_and_normalization_dedup_symbol_w1(tmp_path):
    path = _db(tmp_path)
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        with writer:
            # Explicit GMT+2 v2.0.0, followed by two native UTC v2.1.0 revisions.
            _row(writer, "m5", NOON + 7200, stamp=NOON, created_ts=NOON + 300, close=1.31)
            _row(writer, "m5", NOON, created_ts=NOON + 300, created_at="2026-11-12T12:06:00Z", close=1.32)
            _row(writer, "m5", NOON, created_ts=NOON + 300, created_at="2026-11-12T12:05:00Z", close=1.33)
            _row(writer, "m5", NOON, symbol="EURUSD", close=1.99)
            _row(writer, "m5", NOON + 7500, created_ts=NOON + 600, close=1.34)
            _row(writer, "m5", NOON + 450, forming=1, close=1.99)
            _row(writer, "w1", DAY - 7 * 86400, warm=0)
            _row(writer, "w1", DAY - 14 * 86400, forces=dict.fromkeys(CURRENCIES, 10))
            _row(writer, "h4", DAY - 14400, forces=dict.fromkeys(CURRENCIES, 20))
        with cold_connection(path) as conn:
            assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                conn.execute("DELETE FROM closed_m5")
            bars = load_bars(conn, "m5", DAY, NOON + 800)
            assert [(b["ts_utc"], b["is_gmt2"], b["close"]) for b in bars] == [
                (NOON, 0, 1.32), (NOON + 300, 1, 1.34)]
            assert all(b["symbol"] == "GBPUSD" and b["tf_chart"] == b["tf_fatman"] == "M5" for b in bars)
            weekly = load_bars(conn, "w1", DAY - 15 * 86400, NOON)
            assert [b["sdi_quality"] for b in weekly] == ["neutral_w1", "low_warmup"]
            assert all(not b["forces"] and b["sum8"] is None and b["high"] > b["low"] for b in weekly)
            h4 = load_bars(conn, "h4", DAY - 86400, NOON)[0]
            assert h4["sum8_warn"] and h4["sum8"] == 160 and len(h4["forces"]) == 8


def test_clock_masks_and_paris_seasons():
    assert time_masks(DAY + 945 * 60)["is_wmr_fix"]
    assert not time_masks(DAY + 965 * 60)["is_wmr_fix"]
    assert time_masks(DAY + 21 * 3600)["is_rollover"]
    assert not time_masks(DAY + 23 * 3600)["is_rollover"]
    assert clock_labels(NOON)[1] == "13:00 CET"
    summer = int(datetime(2026, 7, 12, 12, tzinfo=timezone.utc).timestamp())
    assert clock_labels(summer)[1:] == ("14:00 CEST", "14:00 GMT+2")
    ambiguous = datetime(2026, 10, 25, 2, 30)
    assert paris_to_utc(ambiguous, fold=0).hour == 0
    assert paris_to_utc(ambiguous, fold=1).hour == 1
    with pytest.raises(ValueError, match="inexistante"):
        paris_to_utc(datetime(2026, 3, 29, 2, 30))


def test_walls_exclude_future_closes_and_use_current_utc_session():
    bars = {
        "w1": [_bar("w1", DAY, high=1.32, low=1.27), _bar("w1", DAY + 7 * 86400, high=1.9)],
        "d1": [_bar("d1", DAY, high=1.31, low=1.28), _bar("d1", DAY + 86400, high=1.8)],
        "h4": [_bar("h4", DAY - 5 * 86400, high=1.7), _bar("h4", DAY + 4 * 3600, high=1.305),
               _bar("h4", DAY + 8 * 3600, high=1.6)],
        "m1": [_bar("m1", DAY, high=1.7), _bar("m1", DAY + 60, high=1.302, low=1.300),
               _bar("m1", DAY + 120, high=1.7)],
    }
    walls = HTFWalls(bars)
    first = walls.at(DAY + 60, 1.304)
    assert first["prev_w1_high"] == 1.32 and first["prev_d1_low"] == 1.28
    assert "h4_5d_high" not in first
    assert first["session_high"] == 1.302 and first["session_low"] == 1.300
    result = walls.at(DAY + 4 * 3600, 1.304)
    assert result["h4_5d_high"] == 1.305 and result["prev_d1_high"] == 1.31
    assert result["dist_mur_pips"] == 10 and result["wall_clearance_ok"]
    assert result["dist_mur_up_pips"] == 10 and result["dist_mur_down_pips"] > 10
    assert result["nearest_wall_name"] == "h4_5d_high"


def test_simplex_and_hourly_ewma():
    forces = dict.fromkeys(CURRENCIES, 50.0)
    forces.update(usd=65, gbp=51, eur=49, aud=52, jpy=48)
    geo = simplex_geometry(forces)
    assert geo["span8"] == 17 and geo["span8_ex_usd"] == 4
    assert geo["std8"] > geo["std8_ex_usd"]
    assert geo["node_count"] == geo["node_count_ex_usd"] == 6
    assert all(geo[balance] > 0 for balance in
               ("ilr_usd_vs_g7", "ilr_risk_on_vs_safe", "ilr_gbp_vs_eur"))
    q = ClosedBarQuantiles()
    for _ in range(25):
        q.append(7, {"span8": 10, "d_gbp": -2})
    for _ in range(15):
        q.append(8, {"span8": 90, "d_gbp": 3})
    assert q.bounds(7, "span8") == dict.fromkeys(("p10", "p15", "p50", "p75", "p90"), 10) | {
        "mode": "hourly_utc", "n_bloc": 25}
    assert q.bounds(8, "d_gbp")["p90"] == 3
    assert q.bounds(9, "span8")["mode"] == "global_fallback"
    assert q.bounds(9, "span8")["p50"] > 50  # Recent values outweigh the 25 older bars.


def test_h1_congestion_and_s5_wall_and_epps():
    eye = _eye()
    _, events = eye.feed("h1", _bar("h1", NOON, gbp=50, usd=45))
    assert _event(events, VETO)["observe_only"]
    for i, (gbp, usd) in enumerate(((60, 50), (45, 50), (60, 50))):
        metrics, events = eye.feed("m5", _bar("m5", NOON + 300 * i, gbp=gbp, usd=usd))
    s5 = _event(events, EYE_SIGNATURES["m5"])
    assert s5["details"]["blocked_by_wall"] and s5["dist_mur_pips"] == 5
    assert s5["veto_cong_h1"]
    for tf in ("m5", "m1"):
        assert not {"ilr_usd_vs_g7", "span8", "basket_node", "domino_oceanic"} & metrics.keys()
        bar = _bar(tf, NOON + 900)
        assert set(bar["forces"]) == {"gbp", "usd"}
        new_metrics, _ = eye.feed(tf, bar)
        assert set(new_metrics["d_force"]) <= {"gbp", "usd", "gu"}


@pytest.mark.parametrize(("minute", "veto", "armed"), [(945, True, False), (965, False, True)])
def test_s6_wmr_and_rearm(minute, veto, armed):
    eye = _eye()
    end = DAY + minute * 60
    for i in range(8):
        eye.feed("m1", _bar("m1", end - (8 - i) * 60, gbp=50+i, usd=45+i))
    _, events = eye.feed("m1", _bar("m1", end, gbp=65, usd=53))
    s6 = _event(events, EYE_SIGNATURES["m1"])
    assert s6["details"]["veto_wmr_fix"] is veto
    assert s6["details"]["post_fix_armed"] is armed
    assert s6["status"] == "OBSERVATION_ONLY"


def test_s4_chute_differentielle_stays_descriptive():
    eye = _eye()
    for i in range(25):
        eye.feed("m15", _bar("m15", NOON - (25 - i) * 900, gbp=51 + i % 3, usd=48),
                 evaluate=False)
    bar = _bar("m15", NOON, gbp=72, usd=52, close=1.3012, high=1.3015, low=1.3008)
    bar["open"] = 1.3013
    _, events = eye.feed("m15", bar)
    s4 = _event(events, EYE_SIGNATURES["m15"])
    assert s4["details"]["chute_differentielle"] is True
    assert not s4["details"]["contradiction_eur_gbp"] and s4["veto_cong_h1"] is None
    assert s4["details"]["cascade"] == {"M15": NOON}


@pytest.mark.parametrize("tf", ["m5", "m15"])
def test_s7_repulsion_and_bilateral_divergence(tmp_path, tf):
    eye = _eye()
    duration = TF_SECONDS[tf]
    for i, (g, u, low) in enumerate(((58, 46, 1.3003), (49, 48, 1.3001), (55, 42, 1.3002))):
        _, events = eye.feed(tf, _bar(tf, NOON + i * duration, gbp=g, usd=u, low=low))
    s7 = _event(events, S7)
    assert s7["details"]["repulsion"]["axis_50"]
    eye = _eye()
    for i, (g, u, low) in enumerate(((45, 59, 1.3001), (46, 58, 1.3003), (49, 56, 1.3002))):
        eye.feed(tf, _bar(tf, NOON + i * duration, gbp=g, usd=u, low=low))
    _, weak = eye.feed(tf, _bar(tf, NOON + 3 * duration, gbp=48, usd=55, low=1.3000))
    assert not any(event["signature"] == S7 for event in weak)
    # A separate qualifying new low keeps the earlier pivot intact.
    eye = _eye()
    for i, (g, u, low) in enumerate(((45, 59, 1.3001), (46, 58, 1.3003), (49, 56, 1.3002))):
        eye.feed(tf, _bar(tf, NOON + i * duration, gbp=g, usd=u, low=low))
    _, events = eye.feed(tf, _bar(tf, NOON + 3 * duration, gbp=52, usd=52, low=1.3000))
    assert _event(events, S7)["details"]["dual_force"]["extreme"] == "low"
    router = AlertRouter(tmp_path / "alerts.jsonl")
    assert s7["timeframe"] == tf.upper() and s7["observe_only"]
    if tf == "m15":
        assert router.route(s7)["stage"] == 1


def test_s8_rotation_and_local_m5_ascension(tmp_path):
    eye = _eye()
    eye.feed("h1", _bar("h1", NOON, gbp=54, usd=44, aud=68))
    _, events = eye.feed("h1", _bar("h1", NOON + 3600, gbp=69, usd=45, aud=60))
    s8_h1 = _event(events, S8)
    assert s8_h1["details"]["rotation"] == "aud_vers_gbp"
    for i, (g, u, e) in enumerate(((48, 30, 50), (49, 34, 50), (50, 38, 51),
                                    (53, 44, 51), (55, 48, 52), (54, 52, 53), (52, 54, 53))):
        metrics, events = eye.feed("m5", _bar("m5", NOON + 3600 + i * 300, gbp=g, usd=u, eur=e,
                                              close=1.2999 + i * 0.0001))
    s8_m5 = _event(events, S8)
    assert s8_m5["details"]["usd_delta"] == 24 and s8_m5["details"]["gap_gbp_eur_usd"] <= 3
    assert s8_m5["timeframe"] == "M5" and "eur" not in metrics["d_force"]
    router = AlertRouter(tmp_path / "alerts.jsonl")
    assert router.route(s8_h1)["stage"] == 1
    assert s8_m5["dist_mur_pips"] < 10 <= s8_m5["dist_mur_in_dir_pips"]
    assert router.route(s8_m5)["stage"] == 2


def test_s9_oceanic_and_eurgbp_veto(tmp_path):
    eye = _eye()
    for i in range(25):
        eye.feed("m30", _bar("m30", NOON - (25 - i) * 1800, gbp=60+i%4, usd=50, aud=42+i%5),
                 evaluate=False)
    _, events = eye.feed("m30", _bar("m30", NOON, gbp=40, usd=50, aud=72))
    assert _event(events, S9)["details"]["currency"] == "aud"
    eye.feed("m15", _bar("m15", NOON, gbp=60, usd=50, eur=48))
    _, events = eye.feed("m15", _bar("m15", NOON + 900, gbp=50, usd=55, eur=28))
    veto = _event(events, EURGBP_VETO)
    assert _event(events, S9)["timeframe"] == "M15"
    assert veto["details"]["e_g"] == -22 and veto["veto_contradiction_eurgbp"]
    router = AlertRouter(tmp_path / "alerts.jsonl", daily_cap=0)
    assert router.route(veto)["stage"] == 1


def test_s9_veto_fused_once_and_m1_passive(tmp_path):
    router = AlertRouter(tmp_path / "fused.jsonl", daily_cap=0)
    base = dict(timeframe="M15", ts_utc=NOON, status="OBSERVATION_ONLY",
                observe_only=True, g_u=2.0, dist_mur_pips=12.0,
                veto_contradiction_eurgbp=True)
    entry = router.route(base | {"signature": S9})
    assert entry and "NAISSANCE CONTRARIÉE · VETO EUR-GBP" in entry["message"]
    assert router.route(base | {"signature": EURGBP_VETO}) is None
    assert len((tmp_path / "fused.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    assert router.route(base | {"signature": EYE_SIGNATURES["m1"], "timeframe": "M1"}) is None
    reverse = AlertRouter(tmp_path / "reverse.jsonl", daily_cap=0)
    # B#7: EURGBP_VETO alone shows signature name, not "NAISSANCE CONTRARIÉE"
    entry_rev = reverse.route(base | {"signature": EURGBP_VETO})
    assert entry_rev and "VETO_CONTRADICTION_EURGBP" in entry_rev["message"]
    assert "NAISSANCE CONTRARIÉE" not in entry_rev["message"]
    # B#7: S9 now blocked after EURGBP_VETO at same (tf, stamp) — symmetric
    assert reverse.route(base | {"signature": S9}) is None
    assert len((tmp_path / "reverse.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    # B#7: restart router, state restored, both orders still blocked
    restart = AlertRouter(tmp_path / "reverse.jsonl", daily_cap=0)
    assert restart.route(base | {"signature": S9}) is None
    assert restart.route(base | {"signature": EURGBP_VETO}) is None


def test_offline_export_with_clickable_archived_signatures(tmp_path):
    path = _db(tmp_path)
    with closing(sqlite3.connect(path)) as conn, conn:
        for tf in TF_SECONDS:
            _row(conn, tf, DAY - TF_SECONDS[tf])
        for i, (g, u, e) in enumerate(((58, 46, 50), (50, 49, 49), (55, 45, 50), (50, 55, 28))):
            _row(conn, "m15", NOON + i * 900, forces={"gbp": g, "usd": u, "eur": e})
        _row(conn, "m5", NOON)
    output = generate(path, tmp_path / "out", now=NOON + 4000, watch=60)
    content = output.read_text(encoding="utf-8")
    assert output.name == f"oeil_db_{TARGET}.html"
    assert "http://" not in content and "https://" not in content
    assert 'http-equiv="refresh" content="60"' in content
    assert "VETO_CONG_H1" in content and EURGBP_VETO in content and "CARNET_EXEMPLES_LECTURE" in content
    assert 'aria-label="S7 ·' in content and 'aria-label="S9 ·' in content

    class Page(HTMLParser):
        def __init__(self):
            super().__init__()
            self.svg_count = 0

        def handle_starttag(self, tag, attrs):
            if tag == "script":
                assert "src" not in dict(attrs)
            self.svg_count += tag == "svg"

    page = Page()
    page.feed(content)
    assert page.svg_count >= 4


def test_alert_cooldown_cap_restart_and_micro_gates(tmp_path):
    path = tmp_path / "alerts.jsonl"
    signature = EYE_SIGNATURES["m5"]
    router = AlertRouter(path, daily_cap=2, cooldown_minutes={signature: 20})

    def event(sig, tf, stamp, **kwargs):
        return dict(signature=sig, timeframe=tf, ts_utc=stamp, status="OBSERVATION_ONLY",
                    observe_only=True, dist_mur_pips=10, veto_cong_h1=False) | kwargs

    assert router.route(event(signature, "M5", NOON, dist_mur_pips=9.9)) is None
    assert router.route(event(signature, "M5", NOON, veto_cong_h1=True)) is None
    assert router.route(event(signature, "M5", DAY + 945 * 60)) is None
    assert router.route(event(signature, "M5", DAY + 3 * 3600)) is None
    assert router.route(event(signature, "M5", NOON))["stage"] == 2
    assert router.route(event(signature, "M5", NOON + 1199)) is None
    assert router.route(event(signature, "M5", NOON + 1200))
    assert router.route(event(EYE_SIGNATURES["h4"], "H4", NOON + 7200)) is None
    assert router.route(event(VETO, "H1", NOON + 7200))["stage"] == 1
    restarted = AlertRouter(path, daily_cap=2)
    assert restarted.route(event(EYE_SIGNATURES["h4"], "H4", NOON + 9000)) is None
    assert restarted.route(event(signature, "M5", NOON + 86400))
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 4 and all(len(record["message"].splitlines()) == 2 for record in records)


def test_router_default_unlimited_and_explicit_cap(tmp_path):
    signature = EYE_SIGNATURES["h4"]
    base = dict(signature=signature, timeframe="H4", status="OBSERVATION_ONLY",
                observe_only=True, dist_mur_pips=12, g_u=2)
    unlimited = AlertRouter(tmp_path / "unlimited.jsonl")
    capped = AlertRouter(tmp_path / "capped.jsonl", daily_cap=2)
    for i in range(3):
        event = base | {"ts_utc": NOON + i * 3600}
        assert unlimited.route(event)
        assert bool(capped.route(event)) == (i < 2)
    assert AlertRouter(tmp_path / "zero.jsonl", daily_cap=0).route(base | {"ts_utc": NOON}) is None


@pytest.mark.parametrize("day,utc_hours", [
    (date(2026, 11, 12), [(3, 59), (4, 0), (20, 59), (21, 0)]),
    (date(2026, 7, 12), [(2, 59), (3, 0), (19, 59), (20, 0)]),
])
def test_router_paris_window_cet_cest(tmp_path, day, utc_hours):
    router = AlertRouter(tmp_path / "window.jsonl", cooldown_minutes={VETO: 0})
    for (hour, minute), accepted in zip(utc_hours, (False, True, True, False)):
        stamp = int(datetime(day.year, day.month, day.day, hour, minute,
                             tzinfo=timezone.utc).timestamp())
        event = dict(signature=VETO, timeframe="H1", ts_utc=stamp,
                     status="OBSERVATION_ONLY", observe_only=True, g_u=1.5)
        assert bool(router.route(event)) == accepted
    open_router = AlertRouter(tmp_path / "always.jsonl", active_paris_hours=None)
    assert open_router.route(event | {"ts_utc": stamp + 60})


@pytest.mark.parametrize("day,paris,utc,mt4", [
    (date(2026, 11, 12), "13:00", "12:00", "14:00"),
    (date(2026, 7, 12), "14:00", "12:00", "14:00"),
])
def test_router_message_three_clocks_and_verdict(tmp_path, day, paris, utc, mt4):
    stamp = int(datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc).timestamp())
    router = AlertRouter(tmp_path / "message.jsonl")
    base = dict(timeframe="H1", ts_utc=stamp, status="OBSERVATION_ONLY",
                observe_only=True, g_u=-3.2, dist_mur_pips=12.4,
                nearest_wall_name="h4_5d_high")
    entry = router.route(base | {"signature": VETO})
    assert entry["message"].splitlines() == [
        f"{paris} Paris ({utc} UTC / {mt4} MT4) · GBPUSD H1 · {VETO}",
        f"G-U -3.2 · Mur 12.4p (h4_5d_high) · {VETO}",
    ]
    assert len(entry["message"].splitlines()) == 2
    assert "PISTE" in AlertRouter(tmp_path / "piste.jsonl").route(
        base | {"signature": EYE_SIGNATURES["h1"]})["message"].splitlines()[1]



def test_s1_h4_bend_keeps_sign_and_tracks_base():
    eye = _eye()
    for i, (g, u, p) in enumerate(((59, 42, 1.3015), (64, 44, 1.3018), (61, 46, 1.3025))):
        bar = _bar("h4", NOON + i * 14400, gbp=g, usd=u, close=p)
        if i == 2:
            bar.update(open=1.3013, low=1.30105)
        _, events = eye.feed("h4", bar)
    details = _event(events, EYE_SIGNATURES["h4"])["details"]
    assert details["gbp_bend_before_usd"] and len(details["staircase_closes"]) == 3
    assert "base_67_held" in details


def test_s2_after_wider_twelve_hours_and_both_spans():
    eye = _eye()
    for i in range(25):
        span = 15 + i % 5
        eye.feed("h1", _bar("h1", NOON - (25 - i)*3600, gbp=50 + span, usd=45, jpy=50 - span),
                 evaluate=False)
    _, events = eye.feed("h1", _bar("h1", NOON, gbp=51, usd=48, jpy=49))
    details = _event(events, EYE_SIGNATURES["h1"])["details"]
    assert details["span8"] == 3 and details["span8_ex_usd"] == 2
    assert _event(events, VETO)["g_u"] == 3


@pytest.mark.parametrize("sign", [1, -1])
def test_s3_coordinated_double_trough_against_gbpusd(sign):
    eye = _eye()
    sequence = [(55, 60, 60, 60, 1.2990), (42, 61, 62, 62, 1.2995),
                (55, 58, 59, 58, 1.2991), (47, 62, 62, 63, 1.3006),
                (56, 59, 60, 65, 1.2999), (57, 57, 59, 60, 1.2993)]
    found = []
    for i, (u, g, a, c, price) in enumerate(sequence):
        usd, gbp, aud, cad = [50 + sign * (value - 50) for value in (u, g, a, c)]
        close = 1.3 + sign * (price - 1.3)
        _, events = eye.feed("m30", _bar("m30", NOON + i * 1800, usd=usd, gbp=gbp,
                                         aud=aud, cad=cad, close=close))
        found.extend(event for event in events if event["signature"] == EYE_SIGNATURES["m30"])
    assert len(found) == 1
    details = found[0]["details"]
    assert details["currency"] == "usd" and details["direction"] == -sign
    assert details["pivot_forces"] == [50 - 8 * sign, 50 - 3 * sign]
    assert set(details["coordinated"]) >= {"usd", "gbp", "aud"}


def test_cortex_observe_path_ignores_forming_and_journals_closed(tmp_path):
    import asyncio
    from core.v10.v10_cortex_live import CortexLive, CortexConfig

    cortex = CortexLive(CortexConfig(output_dir=str(tmp_path), bootstrap_db_path=None,
                                     news_ledger_path=str(tmp_path / "ledger.json")))

    async def run():
        payload = json.dumps(dict(symbol="GBPUSD", bar_time=NOON, close=1.3, warmup_ok=1,
                                  forces=dict.fromkeys(CURRENCIES, 50))).encode()
        journal = tmp_path / "oeil_alertes.jsonl"
        await cortex._process_message(b"forming.h1", payload)
        forming = json.dumps(json.loads(payload) | {"is_forming": True}).encode()
        await cortex._process_message(b"closed.h1", forming)
        assert not journal.exists()
        assert not cortex.observer.force_history
        await cortex._process_message(b"closed.h1", payload)
        event = json.loads(journal.read_text(encoding="utf-8"))
        assert event["signature"] == VETO and event["observe_only"]
        await cortex._process_message(b"closed.h1", payload)
        assert len(journal.read_text(encoding="utf-8").splitlines()) == 1

    try:
        asyncio.run(run())
    finally:
        cortex.stop()


def test_telegram_opt_in_and_network_error_stays_local(tmp_path, monkeypatch):
    from core.v10 import v10_alert_router as module

    calls = []

    def config():
        calls.append("config")
        return "123:fake", "123"

    def send(_request, *, timeout):
        calls.append(timeout)
        raise TimeoutError("simulated network error")

    monkeypatch.setattr(AlertRouter, "_load_telegram", staticmethod(config))
    monkeypatch.setattr(module, "urlopen", send)
    event = dict(signature=VETO, timeframe="H1", ts_utc=NOON, status="OBSERVATION_ONLY",
                 observe_only=True, dist_mur_pips=10, g_u=2)
    assert AlertRouter(tmp_path / "default.jsonl").route(event)
    assert not calls
    router = AlertRouter(tmp_path / "enabled.jsonl", enable_telegram=True)
    try:
        assert router.route(event)
        router.queue.join()
        assert calls == ["config", 2.0]
    finally:
        router.close()
        router.wait_closed()
    assert not router.worker.is_alive()



def test_fibo_uses_range_and_does_not_count_as_wall():
    bars = {"h4": [_bar("h4", DAY, high=1.325, low=1.275),
                   _bar("h4", DAY + 14400, high=1.310, low=1.295)]}
    walls = HTFWalls(bars)
    stamp = DAY + 14400
    at_fibo = 1.275 + 0.618 * (1.325 - 1.275)
    wall = walls.at(stamp, at_fibo, 1)
    assert wall["fibo_618_up"] == pytest.approx(at_fibo)
    assert wall["fibo_source"] == "h4_5d"
    assert wall["nearest_wall_name"] == "h4_5d_high"
    assert wall["dist_mur_in_dir_pips"] == wall["dist_mur_up_pips"] == 191
    assert wall["wall_clearance_ok"]
    assert walls.at(stamp, at_fibo, -1)["dist_mur_in_dir_pips"] == 309


def test_s5_detects_four_bar_recross_without_parallel_spam():
    eye = _eye()
    sequence = [(60, 49), (50, 54), (51, 56), (52, 58), (53, 60), (61, 54)]
    for i, (g, u) in enumerate(sequence):
        _, events = eye.feed("m5", _bar("m5", NOON + i * 300, gbp=g, usd=u))
        if i < 5:
            assert all(event["signature"] != EYE_SIGNATURES["m5"] for event in events)
    s5 = _event(events, EYE_SIGNATURES["m5"])
    assert s5["details"]["recross"] and s5["details"]["blocked_by_wall"]


def test_s4_chute_differentielle_without_wall():
    eye = EyeObserver()
    for i in range(25):
        eye.feed("m15", _bar("m15", NOON - (25 - i)*900, gbp=48+i%3, usd=56),
                 evaluate=False)
    _, events = eye.feed("m15", _bar("m15", NOON, gbp=41, usd=55))
    details = _event(events, EYE_SIGNATURES["m15"])["details"]
    assert details["chute_differentielle"] and not details["pic_extreme_mur"]


def test_s6_after_a_transition_and_no_pin_inside_drift():
    eye = _eye()
    restart = DAY + 965 * 60
    gaps = [(50, 40), (51, 41.3), (52, 42.6), (53, 43.9), (54, 45.2), (55, 46.5),
            (56, 47.8), (57, 49.1), (58, 50.4), (57.5, 51), (55, 52), (53, 53)]
    pins = []
    for i, (g, u) in enumerate(gaps):
        _, events = eye.feed("m1", _bar("m1", restart - (10-i)*60, gbp=g, usd=u))
        pins.extend(event for event in events if event["signature"] == EYE_SIGNATURES["m1"])
    assert len(pins) == 1
    assert pins[0]["ts_utc"] == restart
    assert pins[0]["details"]["transition_bars"] == 1 and pins[0]["details"]["post_fix_armed"]


def test_s8_significant_chf_rotation_requires_context():
    for tf, near, final, expected in (("m15", False, 57, False), ("m15", True, 59, False),
                                       ("m15", True, 57, True), ("h1", False, 57, True)):
        eye = _eye() if near else EyeObserver()
        step = TF_SECONDS[tf]
        for i in range(21):
            eye.feed(tf, _bar(tf, NOON - (23-i)*step, gbp=55, chf=49+i%5),
                     evaluate=False)
        eye.feed(tf, _bar(tf, NOON-2*step, gbp=57, chf=52))
        eye.feed(tf, _bar(tf, NOON-step, gbp=60, chf=72))
        _, events = eye.feed(tf, _bar(tf, NOON, gbp=final, chf=60))
        assert any(e["signature"] == S8 for e in events) is expected


def test_short_gaps_reset_deltas_and_tails_then_resume_history():
    eye = _eye()
    for tf in ("m5", "h4"):
        step = TF_SECONDS[tf]
        eye.feed(tf, _bar(tf, NOON))
        eye.tail_runs[tf]["gbp"] = ("high", 8)
        m, _ = eye.feed(tf, _bar(tf, NOON+2*step))
        assert m["d_force"] == {} and len(eye.series[tf]) == 2
        assert eye.tail_runs[tf]["gbp"][1] <= 1
        m, _ = eye.feed(tf, _bar(tf, NOON+20*step))
        assert m["d_force"] == {} and len(eye.series[tf]) == (1 if tf == "m5" else 3)


@pytest.mark.parametrize(("day", "shift", "rollover_hour"), [
    (date(2026, 7, 13), 1, 20), (date(2026, 12, 1), 0, 21), (date(2026, 10, 26), 0, 20),
])
def test_dst_masks_match_cortex_macro(tmp_path, day, shift, rollover_hour):
    from core.v10.v10_cortex_observer import MacroTagCache

    stamp = int(datetime.combine(day, datetime.min.time(), timezone.utc).timestamp())
    fix = stamp + (945 - shift*60)*60
    roll = stamp + rollover_hour*3600
    macro = MacroTagCache(str(tmp_path / "missing.json"))
    for time, key, tag in ((fix, "is_wmr_fix", "WMR_FIX"), (roll, "is_rollover", "ROLLOVER")):
        assert not time_masks(time-60)[key]
        assert time_masks(time)[key] and macro.get_macro_tag(time) == tag
    assert not time_masks(fix+20*60)["is_wmr_fix"] and macro.get_macro_tag(fix+20*60) is None
    assert time_masks(stamp + (7-shift)*3600)["is_london_open"]
    assert time_masks(stamp + (12-shift)*3600)["is_ny_overlap"]


def test_bootstrap_copied_v20_clock_and_weekly_warmup(tmp_path, monkeypatch):
    from core.v10 import v10_cortex_observer as module

    path = _db(tmp_path)
    with closing(sqlite3.connect(path)) as conn, conn:
        _row(conn, "h1", NOON + 7200, stamp=NOON+7200, created_ts=NOON+3700)
        conn.execute("ALTER TABLE closed_h1 ADD COLUMN fatman_version TEXT DEFAULT 'v2.0.0'")
        _row(conn, "w1", DAY - 21*86400, warm=1)
        _row(conn, "w1", DAY - 14*86400, warm=0)
        _row(conn, "w1", DAY - 7*86400, warm=1, forces=dict.fromkeys(CURRENCIES, 5))
    monkeypatch.setattr(module.time, "time", lambda: NOON+7300)
    observer = module.create_observer(module.ObserverConfig(timeframes=["h1", "w1"], output_dir=str(tmp_path)))
    try:
        assert observer.bootstrap_from_closed_db(path) == {"w1": 0, "h1": 1}
        assert observer.last_bar_time["GBPUSD", "h1"] == NOON
        assert ("GBPUSD", "w1") not in observer.last_forces
    finally:
        observer.stop()


def test_daily_invalid_numbers_and_text_forming(tmp_path):
    with closing(sqlite3.connect(_db(tmp_path))) as conn, conn:
        _row(conn, "d1", DAY-2*86400, forces=dict.fromkeys(CURRENCIES, 5))
        _row(conn, "d1", DAY-86400, forming="True")
    with cold_connection(_db(tmp_path)) as conn:
        bar, = load_bars(conn, "d1", DAY-2*86400, NOON)
    assert len(bar["forces"]) == 8 and bar["sum8_warn"]
    assert make_bar(dict(bar_time=True, close=1.3), "m5") is None


def test_router_rollover_numeric_and_eurgbp_guard(tmp_path):
    router = AlertRouter(tmp_path / "journal.jsonl", daily_cap=20)
    event = dict(signature=EYE_SIGNATURES["h4"], timeframe="H4", ts_utc=NOON,
                 status="OBSERVATION_ONLY", observe_only=True, dist_mur_pips=10, g_u=2)
    for field in ("ts_utc", "dist_mur_pips", "g_u"):
        for bad in (True, float("nan"), float("inf")):
            assert router.route(event | {field: bad}) is None
    assert router.route(event | {"ts_utc": DAY+21*3600}) is None
    assert router.route(event | {"signature": VETO, "timeframe": "H1", "ts_utc": DAY+21*3600}) is None
    assert router.route(event | {"signature": EYE_SIGNATURES["m5"], "timeframe": "M5",
                                 "veto_cong_h1": False, "veto_contradiction_eurgbp": True}) is None


def test_swap_and_journal_retry_permission(tmp_path, monkeypatch):
    from pathlib import Path
    from core.v10 import v10_db_lens as lens

    source, destination = tmp_path / "a.tmp", tmp_path / "b"
    source.write_text("test", encoding="utf-8")
    real_replace = lens.os.replace
    calls = []

    def replace(src, dst):
        calls.append(dst)
        if len(calls) < 5:
            raise PermissionError
        real_replace(src, dst)

    monkeypatch.setattr(lens.os, "replace", replace)
    lens.replace_with_retry(source, destination)
    assert len(calls) == 5 and destination.read_text() == "test"

    original = Path.open
    path = tmp_path / "alert.jsonl"
    attempts = []

    def delayed(item, *args, **kwargs):
        if item == path and args[0] in ("rb", "a"):
            attempts.append(args[0])
            if attempts.count(args[0]) < 3:
                raise PermissionError
        return original(item, *args, **kwargs)

    monkeypatch.setattr(Path, "open", delayed)
    router = AlertRouter(path)
    event = dict(signature=VETO, timeframe="H1", ts_utc=NOON, status="OBSERVATION_ONLY",
                 observe_only=True, dist_mur_pips=10, g_u=2)
    assert router.route(event) and attempts == ["rb"]*3 + ["a"]*3


def test_telegram_sender_never_blocks_routing(tmp_path, monkeypatch):
    from threading import Event

    entered, finish = Event(), Event()

    def hold_send(self, _message):
        entered.set()
        assert finish.wait(3)

    monkeypatch.setattr(AlertRouter, "_load_telegram", staticmethod(lambda: ("123:fake", "123")))
    monkeypatch.setattr(AlertRouter, "_send", hold_send)
    router = AlertRouter(tmp_path / "alerts.jsonl", enable_telegram=True, cooldown_minutes={VETO: 0})
    event = dict(signature=VETO, timeframe="H1", ts_utc=NOON, status="OBSERVATION_ONLY",
                 observe_only=True, dist_mur_pips=10, g_u=2)
    try:
        assert router.route(event)
        assert entered.wait(1)
        for i in range(20):
            assert router.route(event | {"ts_utc": NOON+i+1})
        assert router.queue.qsize() == 16 and not finish.is_set()
    finally:
        router.close()
        finish.set()
        router.wait_closed()
    assert not router.worker.is_alive()



def test_s4_extreme_wick_rejection_separate_from_differential():
    eye = _eye()
    for i in range(25):
        eye.feed("m15", _bar("m15", NOON - (25 - i)*900, gbp=51+i%3, usd=48),
                 evaluate=False)
    bar = _bar("m15", NOON, gbp=72, usd=45, close=1.3006, high=1.3011, low=1.3005)
    bar["open"] = 1.3007
    _, events = eye.feed("m15", bar)
    details = _event(events, EYE_SIGNATURES["m15"])["details"]
    assert details["pic_extreme_mur"] and not details["chute_differentielle"]
    assert details["rejet_mur"] == "prev_d1_high"


def test_environment_paths_and_offline_excursion_orientation(tmp_path, monkeypatch):
    from core.v10.v10_db_lens import default_source_db
    from scripts.v10_visual_lens import _excursions, default_export_dir

    for key, path in (("V10_CLOSED_DB_PATH", tmp_path / "copy.db"), ("V10_EXPORT_DIR", tmp_path / "export")):
        monkeypatch.setenv(key, str(path))
    assert default_source_db() == tmp_path / "copy.db"
    assert default_export_dir() == tmp_path / "export"

    m1 = [_bar("m1", NOON + i*60, high=1.3015, low=1.2995) for i in range(1, 61)]
    bars = {"m1": m1, "m5": []}
    ends = {"m1": [b["bar_end_ts"] for b in m1], "m5": []}
    base = dict(ts_utc=NOON, close=1.3, g_u=11)
    short = base | dict(signature=S8, details={"direction": -1})
    neutral = base | dict(signature=VETO, details={})
    assert _excursions(short, bars, ends)["+30m"] == dict(mfe_pips=5, mae_pips=15, source="M1")
    assert _excursions(neutral, bars, ends)["+60m"] == dict(up_pips=15, down_pips=5, source="M1")


def test_make_bar_m5_eight_currency_basket():
    """make_bar attaches forces_8/sdi_quality_8/sum8_8/sum8_warn_8 on M5 (B#1)."""
    forces8 = {c: 50.0 for c in CURRENCIES}
    forces8["gbp"] = 60.0
    forces8["usd"] = 45.0
    row = dict(bar_time=NOON - 300, close=1.3005, open=1.3000, high=1.3010, low=1.2995,
               tick_volume=100, warmup_ok=1, **{f"f_{c}": v for c, v in forces8.items()})
    bar = make_bar(row, "m5")
    assert bar is not None
    assert "forces_8" in bar and "sdi_quality_8" in bar and "sum8_8" in bar and "sum8_warn_8" in bar
    assert len(bar["forces_8"]) == 8
    assert bar["sdi_quality_8"] in ("ok", "sum8_warn")
    assert set(bar["forces"].keys()) == {"gbp", "usd"}  # 2-key unchanged
    # sum8_8 should be math.fsum of all 8
    assert bar["sum8_8"] == pytest.approx(math.fsum(forces8.values()))
    assert bar["sum8_warn_8"] == (not (350 <= bar["sum8_8"] <= 450))


def test_make_bar_m5_low_warmup_quality():
    """M5 with warmup_ok=0 gets low_warmup quality_8."""
    forces8 = {c: 50.0 for c in CURRENCIES}
    row = dict(bar_time=NOON - 300, close=1.3005, open=1.3000, high=1.3010, low=1.2995,
               tick_volume=100, warmup_ok=0, **{f"f_{c}": v for c, v in forces8.items()})
    bar = make_bar(row, "m5")
    assert bar is not None
    assert bar["sdi_quality_8"] == "low_warmup"
    assert bar["sum8_8"] is None
    assert bar["forces_8"] == {}


def test_make_bar_m5_invalid_sdi_quality():
    """M5 with incomplete forces gets invalid_sdi quality_8."""
    forces8 = {c: 50.0 for c in CURRENCIES}
    del forces8["jpy"]  # incomplete
    row = dict(bar_time=NOON - 300, close=1.3005, open=1.3000, high=1.3010, low=1.2995,
               tick_volume=100, warmup_ok=1, **{f"f_{c}": v for c, v in forces8.items()})
    bar = make_bar(row, "m5")
    assert bar is not None
    assert bar["sdi_quality_8"] == "invalid_sdi"
    assert bar["sum8_8"] is None
    assert bar["forces_8"] == {}


def test_make_bar_m5_full_basket_low_warmup_clears_forces():
    """make_bar with full_basket=True and warmup_ok=0 clears forces on M5."""
    forces8 = {c: 50.0 for c in CURRENCIES}
    row = dict(bar_time=NOON - 300, close=1.3005, open=1.3000, high=1.3010, low=1.2995,
               tick_volume=100, warmup_ok=0, **{f"f_{c}": v for c, v in forces8.items()})
    bar = make_bar(row, "m5", full_basket=True)
    assert bar is not None
    assert bar["sdi_quality_8"] == "low_warmup"
    assert bar["forces_8"] == {}
    assert bar["forces"] == {}  # forces also cleared when full_basket=True and quality not ok


def test_make_bar_m1_full_basket_low_warmup_clears_forces():
    """make_bar with full_basket=True and warmup_ok=0 clears forces on M1 (B#1)."""
    forces8 = {c: 50.0 for c in CURRENCIES}
    row = dict(bar_time=NOON - 60, close=1.3005, open=1.3000, high=1.3010, low=1.2995,
               tick_volume=100, warmup_ok=0, **{f"f_{c}": v for c, v in forces8.items()})
    bar = make_bar(row, "m1", full_basket=True)
    assert bar is not None
    assert bar["forces"] == {}  # forces cleared for M1 too when full_basket=True and total is None


def test_s9_blocked_without_flag_after_eurgbp_veto():
    """S9 blocked at same (tf, stamp) after EURGBP_VETO even without veto_contradiction_eurgbp flag."""
    from core.v10.v10_alert_router import AlertRouter
    from core.v10.v10_cortex_observer import S9, EURGBP_VETO
    import tempfile
    tmpdir = tempfile.mkdtemp()
    try:
        router = AlertRouter(tmpdir + "/alerts.jsonl", daily_cap=0)
        stamp = NOON
        base = dict(timeframe="M15", ts_utc=stamp, status="OBSERVATION_ONLY",
                    observe_only=True, g_u=2.0, dist_mur_pips=12.0,
                    veto_contradiction_eurgbp=True)
        # First route EURGBP_VETO alone
        e1 = router.route(base | {"signature": EURGBP_VETO})
        assert e1 is not None and "VETO_CONTRADICTION_EURGBP" in e1["message"]
        # Then route S9 WITHOUT the flag (veto_contradiction_eurgbp removed)
        e2 = router.route(base | {"signature": S9})
        # Should be blocked because EURGBP_VETO was already emitted at same (tf, stamp)
        assert e2 is None, "S9 should be blocked after EURGBP_VETO even without flag"
    finally:
        import shutil
        shutil.rmtree(tmpdir)
