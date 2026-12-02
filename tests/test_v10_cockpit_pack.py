"""Isolated Zone 1 regression tests: tmp_path databases, mocked network only."""
from contextlib import closing
import csv
import importlib.util
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
from scripts import v10_cockpit_pack as cp, v10_news_ledger as news

DAY = datetime(2026, 12, 1, tzinfo=timezone.utc)
START = int(DAY.timestamp())


def bar(tf='h1', ts=START, **changes):
    value = dict(_tf=tf, bar_time=ts, bar_time_utc=None,
                 created_at=datetime.fromtimestamp(ts + cp.TF_SECONDS[tf], timezone.utc).isoformat(),
                 open=1.2, high=1.201, low=1.199, close=1.2, warmup_ok=1,
                 **{c: 50.0 for c in cp.CURRENCIES})
    value.update(changes)
    return value


@pytest.fixture(autouse=True)
def isolation(tmp_path, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            value = datetime(2026, 12, 2, tzinfo=timezone.utc)
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)
    monkeypatch.setattr(cp, 'datetime', Clock)
    monkeypatch.setattr(news, 'BACKUP_ROOT', tmp_path)
    monkeypatch.setattr(news, 'LEDGER_PATH', tmp_path / 'ledger.json')
    monkeypatch.setattr(cp, 'BACKUP_ROOT', tmp_path)
    monkeypatch.setattr(cp, 'COLD_DB', tmp_path / 'cold.db')
    monkeypatch.setattr(cp, 'SOURCE_DB', tmp_path / 'source.db')
    monkeypatch.setattr(cp, 'EXPORT_DIR', tmp_path / 'exports')
    monkeypatch.setattr(cp, 'LEDGER_PATH', news.LEDGER_PATH)
    def forbidden(*args, **kwargs):
        raise AssertionError('Real network forbidden')
    monkeypatch.setattr(news.urllib.request, 'urlopen', forbidden)


@pytest.fixture
def source():
    with closing(sqlite3.connect(cp.SOURCE_DB)) as conn, conn:
        for tf in cp.TF_ORDER:
            cols = ', '.join(c + ' REAL' for c in cp.CURRENCIES)
            conn.execute(f'CREATE TABLE closed_{tf} (symbol TEXT, bar_time INTEGER, bar_time_utc INTEGER, created_at TEXT, open REAL, high REAL, low REAL, close REAL, warmup_ok INTEGER, {cols})')
            for i in range(20):
                ts = START - (20-i) * cp.TF_SECONDS[tf]
                b = bar(tf, ts, f_gbp=45.0 + cp.TF_ORDER.index(tf), high=1.201+i/10000)
                insert(conn, tf, b)
    return cp.SOURCE_DB


def insert(conn, tf, b):
    values = {k: v for k, v in b.items() if not k.startswith('_')}
    values['symbol'] = cp.SYMBOL
    conn.execute(f"INSERT INTO closed_{tf} ({','.join(values)}) VALUES ({','.join('?' for _ in values)})", tuple(values.values()))


def test_faireconomy_iso_offset_and_nullable_fields():
    event = {'country': 'USD', 'currency': None, 'title': 'NFP', 'event': None,
             'date': '2026-07-03T08:30:00-04:00', 'impact': 'High', 'actual': None}
    assert news.is_tier1_event(event)
    assert news.normalize_event(event)['event_utc'] == '2026-07-03T12:30:00Z'
    assert news.normalize_event(event)['title'] == 'NFP'
    assert not news.is_tier1_event({'country': None, 'impact': None})
    assert news.normalize_event({'date': None}) is None
    assert news.parse_event_time('2026-12-01', '12:30').hour == 12
    assert news.parse_event_time('invalid') is None


@pytest.mark.parametrize('utc,hour,zone', [
    ('2026-01-01T12:00:00Z', 13, 'CET'), ('2026-07-01T12:00:00Z', 14, 'CEST'),
    ('2026-03-29T00:59:00Z', 1, 'CET'), ('2026-03-29T01:00:00Z', 3, 'CEST'),
    ('2026-10-25T00:59:00Z', 2, 'CEST'), ('2026-10-25T01:00:00Z', 2, 'CET')])
def test_paris_dst_and_windows_fallback(monkeypatch, utc, hour, zone):
    dt = news.parse_event_time(utc)
    normal = news.paris_time(dt)
    def missing(*args):
        raise news.ZoneInfoNotFoundError('no tzdata')
    monkeypatch.setattr(news, 'ZoneInfo', missing)
    fallback = news.paris_time(dt)
    assert fallback.hour == normal.hour == hour
    assert fallback.tzname() == normal.tzname() == zone
    assert fallback.timestamp() == dt.timestamp()


@pytest.mark.parametrize('error', [HTTPError('url', 500, 'bad', {}, None), URLError('offline'),
                                   HTTPException('broken'), OSError('socket'),
                                   json.JSONDecodeError('bad', 'x', 0)])
def test_network_failure_keeps_ledger(monkeypatch, error):
    news.LEDGER_PATH.write_bytes(b'old ledger exact bytes')
    def fail(*args, **kwargs):
        raise error
    monkeypatch.setattr(news.urllib.request, 'urlopen', fail)
    assert news.sync_ledger() == 0
    assert news.LEDGER_PATH.read_bytes() == b'old ledger exact bytes'


def test_sync_idempotent_and_valid_feed(monkeypatch):
    monkeypatch.setattr(news, 'fetch_economic_calendar', lambda: [None, {'country': 'USD', 'title': 'CPI', 'date': '2026-12-01T08:30:00-05:00', 'impact': 'High'}])
    assert news.sync_ledger() > 0
    before = news.LEDGER_PATH.read_bytes()
    assert news.sync_ledger() == 0
    assert news.LEDGER_PATH.read_bytes() == before


@pytest.mark.parametrize('failure', ['fsync', 'replace'])
def test_atomic_write_preserves_old_and_cleans_tmp(tmp_path, monkeypatch, failure):
    path = tmp_path / 'output.txt'
    path.write_text('old')
    def fail(*args):
        raise OSError('disk failure')
    monkeypatch.setattr(news.os, failure, fail)
    with pytest.raises(OSError):
        news.atomic_write(path, 'new')
    assert path.read_text() == 'old'
    assert not path.with_name(path.name + '.tmp').exists()


def test_atomic_fsync_before_replace(tmp_path, monkeypatch):
    calls = []
    real_fsync, real_replace = news.os.fsync, news.os.replace
    monkeypatch.setattr(news.os, 'fsync', lambda fd: (calls.append('fsync'), real_fsync(fd))[-1])
    monkeypatch.setattr(news.os, 'replace', lambda a, b: (calls.append('replace'), real_replace(a, b))[-1])
    news.save_ledger([{'title': 'test'}])
    assert calls == ['fsync', 'replace']
    assert json.loads(news.LEDGER_PATH.read_text())[0]['title'] == 'test'


def test_cold_backup_readonly_timeout_and_atomic(source, monkeypatch):
    real = sqlite3.connect
    calls = []
    def connect(*args, **kwargs):
        calls.append((args, kwargs))
        return real(*args, **kwargs)
    monkeypatch.setattr(cp.sqlite3, 'connect', connect)
    assert cp.cold_backup()
    assert calls[0][0][0] == f'file:{source.as_posix()}?mode=ro'
    assert calls[0][1] == {'uri': True, 'timeout': 5.0}
    assert str(calls[1][0][0]).endswith('.tmp')
    conn = cp.load_cold_db()
    try:
        assert conn.execute('SELECT count(*) FROM closed_h1').fetchone()[0] == 20
        with pytest.raises(sqlite3.OperationalError):
            conn.execute('DELETE FROM closed_h1')
    finally:
        conn.close()


def test_backup_failure_preserves_cold_and_cockpit(tmp_path, monkeypatch, source):
    cp.COLD_DB.write_bytes(b'old cold')
    output = cp.write_cockpit_file('old cockpit', DAY)
    def fail(*args):
        raise OSError('swap failed')
    monkeypatch.setattr(cp.os, 'replace', fail)
    monkeypatch.setattr(sys, 'argv', ['cockpit', '--live'])
    assert cp.main() == 1
    assert cp.COLD_DB.read_bytes() == b'old cold'
    assert output.read_text() == 'old cockpit'
    assert not cp.COLD_DB.with_name(cp.COLD_DB.name + '.tmp').exists()
    # Windows refuses removal if connections are still open.
    source.unlink()


@pytest.mark.parametrize('marker,created,expected', [
    (START-7200, None, START-7200), (0, None, START),
    (START, None, START),
    (None, None, START),
    (None, START+3600, START),
    (None, START+3600-120, START),
    (None, START+3600-121, START-7200)])
def test_gmt2_rule(marker, created, expected):
    value = bar(bar_time_utc=marker, created_at=created)
    out = cp.normalize_gmt2_to_utc([value])[0]
    assert out['ts_utc'] == expected
    assert out['is_gmt2'] == int(expected != START)
    assert value['bar_time_utc'] == marker  # Pure normalization, repeatable.


def test_dedup_native_first_then_latest_created_tf_identity():
    native = bar(created_at=START+4000)
    later = bar(created_at=START+5000, f_gbp=51)
    broker = bar(ts=START+7200, bar_time_utc=START, created_at=START+9000, f_gbp=99)
    other = bar('m5', created_at=START+300, f_gbp=42)
    result = cp.deduplicate_bars(cp.normalize_gmt2_to_utc([broker, native, other, later]))
    assert len(result) == 2
    assert {b['_tf']: b['f_gbp'] for b in result} == {'h1': 51, 'm5': 42}


@pytest.mark.parametrize('tf', ['h4', 'h1', 'm30', 'm15'])
def test_sum8_warns_and_preserves_prices(tf):
    values = [bar(tf, **{c: total/8 for c in cp.CURRENCIES}) for total in (349, 350, 400, 450, 451)]
    values += [bar(tf, warmup_ok=0), bar(tf, warmup_ok=None), bar(tf, f_gbp=101)]
    bars = cp.filter_warmup_sum8(values, tf)
    assert [b["sum8_warn"] for b in bars] == [True, False, False, False, True, False, False, False]
    assert [b["sdi_quality"] for b in bars[-3:]] == ["low_warmup", "unknown_warmup", "invalid_sdi"]
    assert all(b["close"] == 1.2 and b["f_gbp"] is None for b in bars[-3:])


def test_m5_no_blocking_sum8():
    assert len(cp.filter_warmup_sum8([bar('m5', **{c: 100 for c in cp.CURRENCIES})], 'm5')) == 1


@pytest.mark.parametrize('value', [None, float('nan'), float('inf')])
def test_invalid_ohlc_and_forces(source, value):
    with closing(sqlite3.connect(source)) as conn, conn:
        insert(conn, 'h1', bar(ts=START-3600, high=value))
        insert(conn, 'h1', bar(ts=START-7200+120, f_gbp=value))
    assert cp.cold_backup()
    conn = cp.load_cold_db()
    try:
        bars = cp.get_bars(conn, 'h1', DAY)
        assert all(cp.finite(b['high']) for b in bars)
        assert any(b['close'] == 1.2 and b['sdi_quality'] == 'invalid_sdi' for b in bars)
    finally:
        conn.close()


def test_missing_table_and_columns(tmp_path):
    with closing(sqlite3.connect(tmp_path / 'schema.db')) as conn, conn:
        assert cp.get_bars(conn, 'h1', DAY) == []
        conn.execute('CREATE TABLE closed_h1 (bar_time INTEGER)')
        assert cp.get_bars(conn, 'h1', DAY) == []
        with pytest.raises(ValueError):
            cp.get_bars(conn, 'h1;DROP', DAY)


def test_atr_uses_last_fifteen():
    old = [dict(high=10, low=0, close=1.2)] * 10
    recent = [dict(high=1.201, low=1.199, close=1.2)] * 15
    assert cp.compute_atr14(old+recent) == 20.0
    assert cp.compute_atr14(recent[:14]) is None
    assert cp.compute_atr14([dict(high=None, low=1, close=1)] * 15) is None


def test_previous_levels_normalized_deduplicated_last(source):
    with closing(sqlite3.connect(source)) as conn, conn:
        for tf in ('d1', 'w1'):
            ts = START-cp.TF_SECONDS[tf]
            insert(conn, tf, bar(tf, ts, high=1.9, created_at=datetime.fromtimestamp(START+10, timezone.utc).isoformat()))
            insert(conn, tf, bar(tf, ts+7200, high=9.9, bar_time_utc=ts, created_at=datetime.fromtimestamp(START+20, timezone.utc).isoformat()))
    assert cp.cold_backup()
    conn = cp.load_cold_db()
    try:
        levels = cp.get_key_levels(conn, DAY)
        assert levels['prev_d1_high'] == levels['prev_w1_high'] == 1.9
    finally:
        conn.close()


def test_unified_live_replay_lookback_ledger_once_and_tf_identity(source, monkeypatch):
    real_load = cp.load_macro_ledger
    calls = []
    monkeypatch.setattr(cp, 'load_macro_ledger', lambda: (calls.append(1), real_load())[-1])
    text, path = cp.build_cockpit(DAY, export_csv=True)
    assert len(calls) == 1
    assert text.count('MURS HTF') == 1
    assert 'N/A' not in text
    assert len(text.splitlines()) <= 55
    assert 'Europe/Paris' in text
    assert Path(path).exists()
    conn = cp.load_cold_db()
    try:
        for i, tf in enumerate(cp.TF_ORDER):
            a = cp.analyze_tf(cp.get_bars(conn, tf, DAY), tf, {})
            assert a['g'] == (None if tf == 'w1' else 45+i)
            assert a['tf'] == tf.upper()
    finally:
        conn.close()
    replay, _ = cp.build_cockpit_replay(DAY)
    assert 'REPLAY' in replay
    assert replay.splitlines()[2:] == text.splitlines()[2:]


def test_macro_tags_events_fix_rollover_boundaries():
    events = [{'event_utc': '2026-12-01T12:30:00Z', 'title': 'NFP'}] + news.inject_fixed_windows(DAY)
    def tag(time):
        return cp.macro_tag(int(news.parse_event_time('2026-12-01T'+time+'Z').timestamp()), events)
    assert tag('12:15:00') == 'NFP'
    assert tag('12:45:00') == 'NFP'
    assert tag('12:45:01') == ''
    assert tag('15:45:00') == 'WMR_FIX'
    assert tag('16:05:00') == 'WMR_FIX'
    assert tag('16:06:00') == ''
    assert tag('22:59:00') == 'ROLLOVER'
    assert tag('23:01:00') == ''


def test_csv_macro_tag_and_atomic_publication(source, monkeypatch):
    with closing(sqlite3.connect(source)) as conn, conn:
        insert(conn, 'm5', bar('m5', START+12*3600+30*60))
    news.save_ledger([{'event_utc': '2026-12-01T12:30:00Z', 'title': 'NFP', 'currency': 'USD', 'impact': 'High'}])
    assert cp.cold_backup()
    _, path = cp.build_cockpit(DAY, export_csv=True, replay=True)
    with Path(path).open(encoding='utf-8', newline='') as stream:
        rows = list(csv.DictReader(stream))
    assert any(r['macro_tag'] == 'NFP' and r['tf'] == 'M5' for r in rows)
    old = Path(path).read_bytes()
    def fail(*args):
        raise OSError('swap failed')
    monkeypatch.setattr(cp, 'cold_backup', lambda: True)
    monkeypatch.setattr(news.os, 'replace', fail)
    with pytest.raises(OSError):
        cp.build_cockpit(DAY, export_csv=True)
    assert Path(path).read_bytes() == old



def test_backup_missing_source_keeps_outputs():
    cp.COLD_DB.write_bytes(b"old cold")
    path = cp.write_cockpit_file("old cockpit", DAY)
    assert not cp.cold_backup()
    assert cp.COLD_DB.read_bytes() == b"old cold"
    assert path.read_text() == "old cockpit"


def test_txt_swap_failure_preserves_cockpit(monkeypatch):
    path = cp.write_cockpit_file("old cockpit", DAY)
    def fail(*args):
        raise OSError("disk error")
    monkeypatch.setattr(news.os, "replace", fail)
    with pytest.raises(OSError):
        cp.write_cockpit_file("new cockpit", DAY)
    assert path.read_text() == "old cockpit"
    assert not path.with_name(path.name + ".tmp").exists()


def test_backup_destination_open_failure_closes_source(source, monkeypatch):
    real_connect = cp.sqlite3.connect
    opened = []
    def connect(path, **kwargs):
        if str(path).endswith(".tmp"):
            raise sqlite3.OperationalError("destination unavailable")
        conn = real_connect(path, **kwargs)
        opened.append(conn)
        return conn
    monkeypatch.setattr(cp.sqlite3, "connect", connect)
    assert not cp.cold_backup()
    with pytest.raises(sqlite3.ProgrammingError):
        opened[0].execute("SELECT 1")


def test_raw_broker_boundary_normalized_before_day_filter(source):
    # UTC 23:00 is stored at 01:00 on the next broker day.
    raw_ts = START+25*3600
    with closing(sqlite3.connect(source)) as conn, conn:
        insert(conn, 'h1', bar('h1', raw_ts, bar_time_utc=START+23*3600, created_at='2026-12-02T00:00:00Z'))
    assert cp.cold_backup()
    conn = cp.load_cold_db()
    try:
        bars = cp.get_bars(conn, 'h1', DAY)
        assert bars[-1]['ts_utc'] == START+23*3600
    finally:
        conn.close()


# ===== NEW TESTS FOR 8 CURRENCIES + SCOPE FIELD =====

def test_news_ledger_8_currencies_and_scope(tmp_path, monkeypatch):
    """Test que les 8 devises majeures sont supportées avec scope rétrocompatible."""
    monkeypatch.setattr(news, 'BACKUP_ROOT', tmp_path)
    monkeypatch.setattr(news, 'LEDGER_PATH', tmp_path / 'ledger.json')
    monkeypatch.setattr(news, 'fetch_economic_calendar', lambda: [
        {'country': 'EUR', 'title': 'ECB Rate', 'date': '2026-12-01T12:45:00Z', 'impact': 'High'},
        {'country': 'JPY', 'title': 'BOJ Decision', 'date': '2026-12-01T03:00:00Z', 'impact': 'High'},
        {'country': 'CAD', 'title': 'BOC Rate', 'date': '2026-12-01T14:00:00Z', 'impact': 'High'},
        {'country': 'CHF', 'title': 'SNB Rate', 'date': '2026-12-01T08:30:00Z', 'impact': 'High'},
        {'country': 'AUD', 'title': 'RBA Minutes', 'date': '2026-12-01T00:30:00Z', 'impact': 'High'},
        {'country': 'NZD', 'title': 'RBNZ Rate', 'date': '2026-12-01T21:00:00Z', 'impact': 'High'},
        {'country': 'GBP', 'title': 'BoE Rate', 'date': '2026-12-01T12:00:00Z', 'impact': 'High'},
        {'country': 'USD', 'title': 'FOMC Minutes', 'date': '2026-12-01T18:00:00Z', 'impact': 'High'},
    ])
    assert news.sync_ledger() > 0
    with monkeypatch.context() as patch:
        writes = []
        patch.setattr(news, "save_ledger", writes.append)
        assert news.sync_ledger() == 0
        assert not writes
    ledger = json.loads(news.LEDGER_PATH.read_text(encoding="utf-8"))
    currencies = {e["currency"] for e in ledger}
    assert currencies == {"GBP", "USD", "EUR", "JPY", "CAD", "CHF", "AUD", "NZD"}
    # Vérifier scope
    for e in ledger:
        if e["currency"] in ("GBP", "USD"):
            assert e["scope"] == "core_pair"
        else:
            assert e["scope"] == "basket_sismograph"
    # Fenêtres fixes ont scope core_pair
    fixed = [e for e in ledger if e.get("source") == "fixed_window"]
    for e in fixed:
        assert e["scope"] == "core_pair"


def test_news_ledger_backfills_scope_offline_and_skips_identical_writes(tmp_path, monkeypatch):
    monkeypatch.setattr(news, 'BACKUP_ROOT', tmp_path)
    monkeypatch.setattr(news, 'LEDGER_PATH', tmp_path / 'ledger.json')
    monkeypatch.setattr(news, 'fetch_economic_calendar', lambda: [])
    old_ledger = [
        {"event_utc": "2026-12-01T13:30:00+01:00", "currency": "usd", "title": "NFP", "impact": "High"},
        {"event_utc": "2026-12-01T16:45:00+01:00", "currency": "JPY", "title": "WMR_FIX",
         "impact": "High", "source": "fixed_window", "window_end_utc": "2026-12-01T17:05:00+01:00"},
        {"event_utc": "2026-12-01T03:00:00", "currency": "JPY", "title": "BOJ",
         "impact": "High", "scope": "core_pair"},
    ]
    news.save_ledger(old_ledger)
    out = news.format_date_block("2026-12-01")
    assert "12:30 UTC" in out and "NFP [High] [CORE]" in out
    assert "15:45–16:05 UTC" in out and "WMR_FIX [High] FIXED [CORE]" in out
    assert "BOJ [High] [BASKET]" in out

    assert news.sync_ledger() == 0
    assert [event["scope"] for event in news.load_ledger()] == [
        "core_pair", "core_pair", "basket_sismograph",
    ]
    records = []
    monkeypatch.setattr(news, "save_ledger", records.append)
    assert news.sync_ledger() == 0
    assert not records


def test_macro_veto_block_uses_utc_day_and_legacy_scopes():
    events = [
        {"event_utc": "2026-12-01T23:30:00", "currency": "GBP", "title": "BOE"},
        {"event_utc": "2026-12-02T00:01:00Z", "currency": "EUR", "title": "ECB"},
    ]
    naive = cp.get_macro_veto_block(DAY.replace(tzinfo=None), events)
    local = datetime(2026, 12, 2, 0, 30, tzinfo=timezone(timedelta(hours=1)))
    assert cp.get_macro_veto_block(local, events) == naive
    assert "[SCOPE] CORE:1 | BASKET:0" in naive
    assert "BOE" in naive and "ECB" not in naive


def test_cockpit_pack_macro_veto_core_vs_basket(tmp_path, monkeypatch, source):
    """Test affichage [SCOPE] CORE vs BASKET dans le cockpit."""
    monkeypatch.setattr(cp, 'BACKUP_ROOT', tmp_path)
    monkeypatch.setattr(cp, 'COLD_DB', tmp_path / 'cold.db')
    monkeypatch.setattr(cp, 'SOURCE_DB', source)
    monkeypatch.setattr(cp, 'EXPORT_DIR', tmp_path / 'exports')
    monkeypatch.setattr(cp, 'LEDGER_PATH', tmp_path / 'ledger.json')
    monkeypatch.setattr(news, 'BACKUP_ROOT', tmp_path)
    monkeypatch.setattr(news, 'LEDGER_PATH', tmp_path / 'ledger.json')

    # Ledger avec core_pair et basket_sismograph
    # Core: NFP + WMR_FIX + ROLLOVER (injected) = 3
    # Basket: BOJ + SNB + BOC = 3
    ledger_events = [
        {"event_utc": "2026-12-01T12:30:00Z", "currency": "USD", "title": "NFP", "impact": "High", "source": "faireconomy", "scope": "core_pair"},
        {"event_utc": "2026-12-01T15:45:00Z", "currency": "USD", "title": "WMR_FIX", "impact": "High", "source": "fixed_window", "window_end_utc": "2026-12-01T16:05:00Z", "scope": "core_pair"},
        {"event_utc": "2026-12-01T03:00:00Z", "currency": "JPY", "title": "BOJ", "impact": "High", "source": "faireconomy", "scope": "basket_sismograph"},
        {"event_utc": "2026-12-01T08:30:00Z", "currency": "CHF", "title": "SNB", "impact": "High", "source": "faireconomy", "scope": "basket_sismograph"},
        {"event_utc": "2026-12-01T14:00:00Z", "currency": "CAD", "title": "BOC", "impact": "High", "source": "faireconomy", "scope": "basket_sismograph"},
    ]
    news.save_ledger(ledger_events)

    local = datetime(2026, 12, 2, 0, 30, tzinfo=timezone(timedelta(hours=1)))
    assert cp.cold_backup()
    text, csv_path = cp.build_cockpit(local, export_csv=True, replay=True)
    assert text.startswith("=== V10 COCKPIT REPLAY 2026-12-01 UTC ===")
    assert Path(csv_path).name == "extract_2026-12-01_tagged.csv"
    assert "[SCOPE] CORE:3 | BASKET:3" in text
    assert "NFP [High] [CORE]" in text
    assert "WMR_FIX [High] FIXED [CORE]" in text
    assert "BOJ [High] [BASKET]" in text
    assert "SNB [High] [BASKET]" in text


def test_macro_tag_cache_compatibility_with_scope(monkeypatch, tmp_path):
    """Test MacroTagCache compatible avec les événements 8 devises + scope."""
    from core.v10.v10_cortex_observer import MacroTagCache
    ledger_path = tmp_path / "ledger.json"
    events = [
        {"event_utc": "2026-12-01T12:30:00Z", "currency": "USD", "title": "NFP", "impact": "High", "source": "faireconomy", "scope": "core_pair"},
        {"event_utc": "2026-12-01T03:00:00Z", "currency": "JPY", "title": "BOJ", "impact": "High", "source": "faireconomy", "scope": "basket_sismograph"},
        {"event_utc": "2026-12-01T15:45:00Z", "currency": "USD", "title": "WMR_FIX", "impact": "High", "source": "fixed_window", "window_end_utc": "2026-12-01T16:05:00Z", "scope": "core_pair"},
    ]
    ledger_path.write_text(json.dumps(events), encoding="utf-8")
    cache = MacroTagCache(str(ledger_path), window_min=15, poll_sec=0)
    # TIER1 déclenché par NFP (High impact)
    assert cache.get_macro_tag(int(datetime(2026, 12, 1, 12, 30, tzinfo=timezone.utc).timestamp())) == "TIER1"
    # JPY High impact aussi TIER1
    assert cache.get_macro_tag(int(datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc).timestamp())) == "TIER1"
    # WMR_FIX déclenché
    assert cache.get_macro_tag(int(datetime(2026, 12, 1, 15, 50, tzinfo=timezone.utc).timestamp())) == "WMR_FIX"
    # Hors fenêtre = None
    assert cache.get_macro_tag(int(datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc).timestamp())) is None

@pytest.mark.parametrize("month,raw_shift,marker_kind,close_shift", [
    (12, 0, "none", 0), (12, 7200, "utc", 7200), (7, 10800, "utc", 0),
    (7, 10800, "raw", 10800), (7, 10800, "none", 10800),
])
def test_canonical_clock(month, raw_shift, marker_kind, close_shift):
    stamp = int(datetime(2026, month, 2, 12, tzinfo=timezone.utc).timestamp())
    raw = stamp + raw_shift
    marker = {"none": None, "utc": stamp, "raw": raw}[marker_kind]
    row = bar("h1", raw, bar_time_utc=marker, bar_close_time=stamp + 3600 + close_shift,
              created_at=stamp + 3605)
    canonical = cp.normalize_gmt2_to_utc([row])[0]
    lens = cp.lens.make_bar(row, "h1")
    assert canonical["ts_utc"] == lens["ts_utc"] == stamp
    assert canonical["bar_end_ts"] == lens["bar_end_ts"] == stamp + 3600
    assert cp.normalize_gmt2_to_utc([row | {"bar_close_time": row["bar_close_time"] + 60}]) == []


@pytest.mark.parametrize("month,fix_hour,roll_hour", [(1, 15, 21), (3, 15, 20), (7, 14, 20), (10, 15, 20)])
def test_hygiene_shared_dst_and_endpoints(month, fix_hour, roll_hour):
    from core.v10 import v10_radar_balises as radar

    day = datetime(2026, month, 27 if month in (3, 10) else 20, tzinfo=timezone.utc)
    if month == 10:
        day = day.replace(day=28)
    fix, roll = list(news.fixed_windows(day))
    assert fix[1].hour == fix_hour and roll[1].hour == roll_hour
    assert radar.hygiene(fix[1], ()) == "WMR_FIX"
    assert radar.hygiene(fix[2], ()) != "WMR_FIX"


def test_month_end_and_december_vigilance():
    day = datetime(2026, 10, 30, 15, tzinfo=timezone.utc)
    assert "WMR_FIN_MOIS" in news.hygiene_tags(day)
    assert "WMR_FIN_MOIS" not in news.hygiene_tags(day - timedelta(minutes=1))
    dec = datetime(2026, 12, 16, 10, tzinfo=timezone.utc)
    assert set(news.hygiene_tags(dec)) == {"POST_15_DEC", "MI_LONDRES"}
    assert "POST_15_DEC" not in news.hygiene_tags(dec - timedelta(days=1))
