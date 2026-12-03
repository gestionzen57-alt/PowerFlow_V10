"""Rotation V2.1 et export CSV à 23 colonnes, sur bases SQLite temporaires."""

import csv
import json
import math
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from core.v10.v10_db_lens import cold_connection, load_bars
from scripts import v10_export_light as light
from scripts import v10_rotation_rangs as rotation

UTC = timezone.utc
DAY = datetime(2026, 12, 2, tzinfo=UTC)
STAMP = int(DAY.timestamp())
CURRENCIES = rotation.CURRENCIES


@pytest.fixture
def sample_bars_data():
    bars = []
    for i in range(60):
        start = STAMP + (i - 26) * 900
        forces = dict(usd=65 - i * .6, eur=52, gbp=35 + i * .7, jpy=50 + i % 4,
                      cad=47, chf=40 + 3 * math.sin(i), aud=58 - i % 5, nzd=53)
        bars.append(dict(ts_utc=start, bar_end_ts=start + 900, forces=forces,
                         open=1.25, close=1.25 + i * .00001, high=1.251, low=1.249,
                         spread_points=10, is_rollover=False, sdi_quality="ok"))
    return bars


@pytest.fixture
def populated_db(tmp_path, monkeypatch, sample_bars_data):
    database = tmp_path / "source froid.db"
    monkeypatch.setenv("V10_CLOSED_DB_PATH", str(database))
    monkeypatch.setenv("V10_NEWS_LEDGER_PATH", str(tmp_path / "calendar.json"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(rotation, "EXPORT_DIR", tmp_path)
    monkeypatch.setattr(light, "EXPORT_DIR", tmp_path)
    with closing(sqlite3.connect(database)) as conn:
        for tf in (*rotation.TARGET_TFS, "w1", "m5", "m1"):
            conn.execute(f"""
                CREATE TABLE closed_{tf} (
                    symbol TEXT, bar_time INTEGER, bar_time_utc INTEGER, open REAL,
                    high REAL, low REAL, close REAL, tick_volume INTEGER, spread_points INTEGER,
                    {', '.join(f'f_{c} REAL' for c in CURRENCIES)},
                    warmup_ok INTEGER, created_at TEXT, fatman_version TEXT,
                    is_forming INTEGER DEFAULT 0
                )
            """)

        def insert(tf, start, bar, warmup=1):
            values = ("GBPUSD", start, start, bar["open"], bar["high"], bar["low"],
                      bar["close"], 100, bar["spread_points"], *(bar["forces"][c] for c in CURRENCIES),
                      warmup, datetime.fromtimestamp(start + rotation.TF_SECONDS[tf], UTC).isoformat(), "v2.1")
            conn.execute(f"INSERT INTO closed_{tf} VALUES ({', '.join(['?'] * 20)}, 0)", values)

        for bar in sample_bars_data:
            insert("m15", bar["ts_utc"], bar)
        bar = sample_bars_data[-1]
        insert("d1", STAMP - 7200, bar)
        insert("h1", STAMP - 3600, bar)
        insert("h1", STAMP, bar, warmup=0)
        insert("w1", STAMP - 604800, bar, warmup=0)
        for i in range(180):
            insert("m1", STAMP + 60 * i, bar)
        conn.commit()
    return database


def test_logit_centering_and_differences(sample_bars_data):
    assert rotation.logit(0) == rotation.logit(2)
    assert rotation.logit(100) == rotation.logit(98)
    assert rotation.logit(2) == pytest.approx(-rotation.logit(98))
    history = rotation.compute_variations(sample_bars_data[:4], "m15")
    assert all(math.fsum(row["Lc"].values()) == 0.0 for row in history)
    assert history[0]["dLc_1b"] is None and history[2]["dLc_3b"] is None
    for lag in (1, 3):
        assert history[3][f"dLc_{lag}b"] == {
            c: history[3]["Lc"][c] - history[3 - lag]["Lc"][c] for c in CURRENCIES
        }


def test_schmitt_preserves_ties_and_swaps_multiple_places(sample_bars_data):
    order = ["gbp", "usd", "eur", "jpy"]
    assert rotation.update_hysteresis_ranks(order, dict(gbp=0, usd=.16, eur=.16, jpy=.16), .16) == order
    assert rotation.update_hysteresis_ranks(order, dict(gbp=0, usd=1, eur=2, jpy=3), .16) == order[::-1]
    history = rotation.compute_variations(sample_bars_data, "m15")
    velocities = [v for bar in history[-20:] for v in bar["dLc_1b"].values()]
    expected_sigma = rotation.scaled_mad(velocities)
    assert history[-1]["sigma_dL"] == expected_sigma
    assert history[-1]["delta_h"] == max(.16, 1.5 * expected_sigma)


@pytest.mark.parametrize(("values", "regime"), [
    ({"gbp": 7}, "SOLO_ENDOGENE"), ({"jpy": 7}, "SOLO_EXOGENE"),
    ({"gbp": 3, "usd": -3}, "DUEL_PUR_GU"),
    ({"gbp": 2, "usd": 2, "jpy": -3}, "DERIVE_PARALLELE"),
    ({"gbp": 2, "usd": 2, "jpy": -2}, "ROTATION_COALITION"),
])
def test_energy_and_five_regimes(values, regime):
    vector = dict.fromkeys(CURRENCIES, 0.) | values
    result = rotation.detect_gbpusd_flux(vector, [1.] * 20)
    assert result["regime"] == regime
    assert result["E_rms"] == math.sqrt(sum(v * v for v in vector.values()))
    assert result["E_rms_ok"]
    assert result["flux_GU"] == vector["gbp"] - vector["usd"]
    assert result["E_max"] == pytest.approx(max(v * v for v in vector.values()) / result["E_tot"])


def test_energy_gate_requires_twenty_preceding_velocities():
    vector = dict.fromkeys(CURRENCIES, -1.) | {"gbp": 7.}
    assert not rotation.detect_gbpusd_flux(vector, [1.] * 19)["is_solo"]
    assert not rotation.detect_gbpusd_flux(vector, [10.] * 20)["is_solo"]
    assert rotation.detect_gbpusd_flux(vector, [1.] * 20)["is_solo"]
    flat = rotation.detect_gbpusd_flux(dict.fromkeys(CURRENCIES, 0.), [0.] * 20)
    assert flat["N_eff"] == 0 and not flat["is_solo"]


def test_blocks_relay_and_decoupling(sample_bars_data):
    bars = []
    for row, strength in zip(sample_bars_data, (80, 85, 78)):
        forces = dict.fromkeys(CURRENCIES, 50.) | {"gbp": strength, "usd": 100 - strength, "eur": 80.}
        bars.append({**row, "forces": forces})
    history = rotation.compute_variations(bars, "m15")
    row = history[-1]
    assert set(row["blocks"]) == {"COM", "HAV", "EUR", "NA"}
    prior = history[-2]["blocks"]["EUR"]["lvl_B"]
    earlier = history[-3]["blocks"]["EUR"]["lvl_B"]
    block = row["blocks"]["EUR"]
    assert block["lvl_B"] == pytest.approx((row["Lc"]["eur"] + row["Lc"]["gbp"]) / 2)
    assert block["acc_B"] == pytest.approx(block["lvl_B"] - 2 * prior + earlier)
    assert block["brake_B"] == pytest.approx(-prior * block["acc_B"])
    assert block["brake_B"] > 0
    assert block["Relay"] == pytest.approx(block["brake_B"] * abs(row["flux_GU"]) * row["B_GU"])
    assert row["decouplage_GE"] == row["dLc_1b"]["gbp"] - row["dLc_1b"]["eur"]


def test_rank_concordance_and_causal_alignment(sample_bars_data):
    direct = {c: i for i, c in enumerate(CURRENCIES, 1)}
    reverse = {c: 9 - direct[c] for c in CURRENCIES}
    assert rotation.rank_concordance(direct, direct) == (1, 1)
    assert rotation.rank_concordance(direct, reverse) == (-1, -1)
    low = [{"bar_end_ts": t, "ranks": direct, "rho_S_D1_H4": None} for t in (10, 20, 29, 30)]
    upper = [{"bar_end_ts": 20, "ranks": direct}, {"bar_end_ts": 30, "ranks": reverse}]
    rotation.align_concordance({"d1": upper, "h4": low})
    assert [row["rho_S_D1_H4"] for row in low] == [None, 1, 1, -1]
    row = rotation.compute_variations(sample_bars_data[:4], "m15")[-1]
    for lag in (1, 3):
        assert row[f"jump_flag_{lag}b"] == row[f"tau_K_{lag}b"] - row[f"rho_S_{lag}b"]


@pytest.mark.parametrize(("stamp", "compartment"), [
    ("2026-11-27T09:00", "B"), ("2026-11-27T16:00", "C"),
    ("2026-12-02T06:59", "B"), ("2026-12-02T07:00", "A"),
    ("2026-12-02T15:30", "C"), ("2026-12-02T16:30", "A"), ("2026-12-02T17:00", "B"),
    ("2026-12-04T13:14", "A"), ("2026-12-04T13:15", "C"), ("2026-12-04T14:30", "A"),
])
def test_compartments(stamp, compartment):
    assert rotation.classify_compartment(datetime.fromisoformat(stamp).replace(tzinfo=UTC).timestamp()) == compartment


def test_compartment_uses_a_stable_tier1_ledger(tmp_path, monkeypatch):
    path = tmp_path / "calendar.json"
    monkeypatch.setenv("V10_NEWS_LEDGER_PATH", str(path))
    start = DAY.replace(hour=10)
    path.write_text(json.dumps({"events": [
        {"event_utc": start.isoformat(), "impact": "High"},
        {"event_utc": (start + timedelta(hours=2)).isoformat(), "impact": "Low"},
    ]}), encoding="utf-8")
    calendar = rotation.session_calendar()
    assert rotation.classify_compartment(int(start.timestamp()), calendar) == "C"
    path.write_text("[]", encoding="utf-8")
    assert rotation.classify_compartment(int(start.timestamp()), calendar) == "C"
    assert rotation.classify_compartment(int(start.timestamp()) + 7200, calendar) == "A"


def test_causal_prefix_invariance(sample_bars_data):
    cutoff = 37
    end_ts = sample_bars_data[cutoff - 1]["bar_end_ts"]

    def calculate(bars):
        histories = {"d1": rotation.compute_variations(bars[::8], "d1"),
                     "h4": rotation.compute_variations(bars[::4], "h4"),
                     "h1": rotation.compute_variations(bars, "h1")}
        rotation.align_concordance(histories)
        return histories

    short, full = calculate(sample_bars_data[:cutoff]), calculate(sample_bars_data)
    deltas = []

    def compare(left, right):
        if isinstance(left, dict):
            assert left.keys() == right.keys()
            for key, value in left.items():
                compare(value, right[key])
        elif isinstance(left, float):
            deltas.append(abs(left - right))
        else:
            assert left == right

    for tf, prefix in short.items():
        end = [bar for bar in full[tf] if bar["bar_end_ts"] <= end_ts]
        assert len(prefix) == len(end)
        for left, right in zip(prefix, end):
            compare(left, right)
        assert rotation.detect_ordinal_events(prefix, tf) == [
            event for event in rotation.detect_ordinal_events(full[tf], tf) if event["bar_end_ts"] <= end_ts
        ]
    assert max(deltas) < 1e-12


def test_warmup_and_close_clock(populated_db):
    with cold_connection(populated_db) as conn:
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
        d1, = rotation.load_tf_bars(conn, "d1", DAY)
        assert d1["ts_utc"] == STAMP - 7200
        assert d1["bar_end_ts"] == STAMP + 79200
        assert d1["spread_points"] == 10
        assert len(rotation.load_tf_bars(conn, "h1", DAY)) == 1
        assert not rotation.load_tf_bars(conn, "w1", DAY)
        results = rotation.collect_day(conn, DAY)
    first = results["m15"]["history"][0]
    assert first["bar_end_ts"] == STAMP
    assert first["ts_paris"] == "2026-12-02 01:00 CET"
    assert first["E_threshold"] is not None


def test_missing_spread_projection(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    path = tmp_path / "legacy.sqlite"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE closed_m1 (symbol TEXT, bar_time INTEGER, close REAL)")
        conn.execute("INSERT INTO closed_m1 VALUES ('GBPUSD', ?, 1.25)", (STAMP,))
        conn.commit()
    with cold_connection(path) as conn:
        bar, = load_bars(conn, "m1", STAMP, STAMP + 60)
    assert bar["spread_points"] is None


def test_birth_node_largest_cluster():
    assert rotation.birth_cluster(dict(gbp=50, usd=54, eur=52, chf=51, nzd=60, aud=35, jpy=34)) == [
        ("gbp", 50), ("chf", 51), ("eur", 52), ("usd", 54)]
    assert not rotation.birth_cluster(dict(gbp=50, usd=54, eur=55))


def test_excursions_window_direction_spread_fallback_and_refractory():
    start = STAMP
    event = dict(tf="M15", type="NOEUD_NAISSANCE", key="GBP/USD/EUR",
                 bar_end_ts=start, close=1.25, flux_GU=-1, spread_points=10)
    times = [start, start + 60, start + 1800, start + 1801]
    m1 = [{"high": high, "low": low} for high, low in
          ((1.8, 1.1), (1.2504, 1.2498), (1.2502, 1.2492), (1.2600, 1.2300))]
    prices = {"m1": (times, m1), "m5": ([], [])}
    assert rotation.compute_mfe_mae_gbpusd(event, prices, 1800) == pytest.approx((7.5, 3.5))
    assert rotation.compute_mfe_mae_gbpusd(event | {"flux_GU": 1}, prices, 1800) == pytest.approx((3.5, 7.5))
    fallback = {"m1": ([], []), "m5": (times, m1)}
    assert rotation.compute_mfe_mae_gbpusd(event | {"spread_points": None}, fallback, 1800,
                                           fallback_spread_points=20) == pytest.approx((7, 3))
    accepted = {}
    enriched = rotation.replay_event(event, prices, accepted)
    assert "mfe_30m_pips" not in event and enriched["mfe_30m_pips"] == pytest.approx(7.5)
    repeat = rotation.replay_event(event | {"bar_end_ts": start + 1799}, prices, accepted)
    assert repeat["mfe_30m_pips"] is None and repeat["mfe_60m_pips"] is None
    edge = rotation.replay_event(event | {"bar_end_ts": start + 1800}, prices, accepted)
    assert edge["mfe_30m_pips"] is not None and edge["mfe_60m_pips"] is None


def test_svg_ticks_labels_and_empty_html(sample_bars_data):
    history = rotation.compute_variations(sample_bars_data, "m15")
    single = rotation.generate_svg_bump_chart(history[:1], "m15")
    assert 'cx="430.0"' in single and 'x1="430.0" x2="430.0"' in single
    two = rotation.generate_svg_bump_chart(history[:2], "m15")
    assert 'x1="780.0" x2="780.0"' in two
    assert two.count('text-anchor="middle"') == 2
    wide = rotation.generate_svg_bump_chart(history, "m15")
    assert "<circle" not in wide and wide.count('text-anchor="middle"') == 6
    for c, color in rotation.MT4_COLORS.items():
        assert f'fill="{color}">{c.upper()}' in wide
    html = rotation.generate_html({"m15": {"history": history}}, DAY)
    assert 'aria-selected="true" data-tab="m15"' in html
    assert html.count("Aucune clôture admissible.") == len(rotation.TF_ORDER) - 1


def test_live_cli(populated_db, tmp_path, monkeypatch):
    run_live = rotation.run_live
    monkeypatch.setattr(rotation, "run_live", lambda: run_live(now_utc=DAY + timedelta(hours=5)))
    before = populated_db.read_bytes()
    assert rotation.main(["--live"]) == 0
    txt = (tmp_path / "rotation_rangs_latest.txt").read_text(encoding="utf-8")
    html = (tmp_path / "rotation_rangs_latest.html").read_text(encoding="utf-8")
    assert "M15" in txt and "NEUTRE/GLU" not in txt
    assert "REPLAY A POSTERIORI" not in html
    assert populated_db.read_bytes() == before


def test_replay_date_cli(populated_db, tmp_path):
    assert rotation.main(["--replay-date", "2026-12-02", "--fallback-spread-points", "12"]) == 0
    stem = tmp_path / "rotation_rangs_2026-12-02"
    txt = stem.with_suffix(".txt").read_text(encoding="utf-8")
    assert "2026-12-02 UTC (replay)" in txt and "D1" in txt and "ROLLOVER" in txt
    rows = [json.loads(row) for row in stem.with_suffix(".jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(row["observe_only"] and row["compartment"] in "ABC" and row["bar_end_ts"] >= STAMP for row in rows)
    assert not any("mfe_30m_pips" in row for row in rows if row["row_type"] == "bar")
    assert any(row.get("mfe_30m_pips") is not None for row in rows)
    html = stem.with_suffix(".html").read_text(encoding="utf-8")
    assert "REPLAY A POSTERIORI" in html and 'event-item noeud-naissance' in html


def test_replay_range_cli_uses_one_snapshot(populated_db, tmp_path, monkeypatch):
    get_cold_conn = rotation.get_cold_conn
    snapshots = []

    def counted():
        snapshots.append(1)
        return get_cold_conn()

    monkeypatch.setattr(rotation, "get_cold_conn", counted)
    assert rotation.main(["--replay-range", "2026-12-01", "2026-12-02"]) == 0
    assert len(snapshots) == 1
    summary, = tmp_path.glob("rotation_rangs_summary_*.csv")
    with summary.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert {row["date"] for row in rows} == {"2026-12-01", "2026-12-02"}
    assert all(1 <= int(row[f"{c}_rank"]) <= 8 for c in ("gbp", "usd", "eur") for row in rows)


def test_light_csv_from_db_and_raw(populated_db, tmp_path):
    raw = tmp_path / "live_2026-12-02.csv"
    raw.write_text("tf,f_gbp,fatman_params\nM1,55,hidden\nM15,61,hidden\n", encoding="utf-8")
    assert light.main(["--csv", str(raw), "--no-m1"]) == 0
    from_csv = tmp_path / "live_light_nom1_2026-12-02.csv"
    with from_csv.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == light.LIGHT_COLUMNS and len(reader.fieldnames) == 23
        rows = list(reader)
    assert [(row["tf"], row["f_gbp"]) for row in rows] == [("M15", "61")]
    assert "fatman_params" not in from_csv.read_text(encoding="utf-8")
    from_db = tmp_path / "custom.csv"
    assert light.main(["--db", "--replay-date", "2026-12-02", "--no-m1", "--out", str(from_db)]) == 0
    with from_db.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert {"D1", "M15"} <= {row["tf"] for row in rows}
    assert not any(row["tf"] == "M1" for row in rows)
    assert all(float(row["f_gbp"]) > 0 and row["spread_points"] == "10"
               for row in rows if row["tf"] == "M15")
