"""Isolated regression tests for v10_cortex_digest.py — tmp_path only, no network, no real DB."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.v10 import v10_cortex_observer as observer
from scripts import v10_cortex_digest as digest

DAY = datetime(2026, 12, 1, tzinfo=timezone.utc)
DAY_STR = "2026-12-01"
SYMBOL = "GBPUSD"


def make_ctx(tf: str, bar_time: int, **kw) -> dict:
    """Helper pour créer un contexte ObserverContext-like."""
    base = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "symbol": SYMBOL,
        "timeframe": tf,
        "bar_time": bar_time,
        "bar_close": 1.2500,
        "quantile_mode": "hourly_utc",
        "hour_utc": 12,
        "market_hour_slot": 12,
        "g_u": 5.0,
        "e_g": 2.0,
        "sum8": 400.0,
        "tick_volume": 100,
        "fatman_version": "v1.0",
        "basket_dispersion_all": 12.5,
        "basket_dispersion_ex_usd": 10.2,
        "basket_node_ex_usd": 0,
        "ilr_balances": {"usd_vs_g7": 0.5, "gbp_eur_vs_rest": -0.3, "carry_vs_funding": 0.8, "gbp_vs_eur": 0.1},
        "velocity_extreme": {"delta_gbp": "normal", "delta_usd": "normal", "delta_gu": "normal"},
        "level_tail_persistence": {"gbp": 0, "usd": 0},
        "epps_filtered": tf in {"m1", "m5"},
        "macro_tag": None,
    }
    base.update(kw)
    return base


@pytest.fixture
def jsonl_dir(tmp_path, monkeypatch):
    """Crée un dossier JSONL de test avec rotation."""
    d = tmp_path / "cortex_observer"
    d.mkdir()
    monkeypatch.setenv("V10_CORTEX_OUTPUT_DIR", str(d))
    return d


def write_jsonl(file: Path, lines: list[dict]) -> None:
    with file.open("w", encoding="utf-8") as f:
        for line in lines:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")


def test_get_jsonl_files_single_and_rotated(jsonl_dir):
    """Test détection fichiers simple et rotation _001, _002..."""
    base = f"cortex_observer_{DAY_STR.replace('-', '')}.jsonl"
    write_jsonl(jsonl_dir / base, [{"test": 1}])
    write_jsonl(jsonl_dir / f"cortex_observer_{DAY_STR.replace('-', '')}_001.jsonl", [{"test": 2}])
    write_jsonl(jsonl_dir / f"cortex_observer_{DAY_STR.replace('-', '')}_002.jsonl", [{"test": 3}])
    # Autre date ignorée
    write_jsonl(jsonl_dir / "cortex_observer_20261130.jsonl", [{"test": 4}])
    for name in (
        "cortex_observer_202612010.jsonl", "cortex_observer_20261201_bak.jsonl",
        "cortex_observer_20261201_001_copy.jsonl", "cortex_observer_undated.jsonl",
    ):
        (jsonl_dir / name).touch()
    (jsonl_dir / "cortex_observer_20261201_010.jsonl").touch()
    (jsonl_dir / "cortex_observer_20261201_000.jsonl").mkdir()

    files = digest.get_jsonl_files(jsonl_dir, DAY_STR)
    assert len(files) == 4
    # Ordre : base d'abord, puis _001, _002
    assert files[0].name == base
    assert files[1].name.endswith("_001.jsonl")
    assert files[2].name.endswith("_002.jsonl")
    assert files[3].name.endswith("_010.jsonl")


def test_get_jsonl_files_missing_dir(tmp_path):
    """Dossier absent -> liste vide, pas de crash."""
    missing = tmp_path / "missing"
    files = digest.get_jsonl_files(missing, DAY_STR)
    assert files == []


def test_iter_jsonl_lines_tolerant_malformed(jsonl_dir, capsys):
    """Lignes JSON tronquées/invalides comptées dans malformed sans planter."""
    stamp = int(DAY.timestamp())
    path = jsonl_dir / "cortex_observer_20261201.jsonl"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(make_ctx("h1", stamp)).encode() +
                     b'\n\n  \n[1, 2]\n{"bad": \xff}\n' +
                     json.dumps(make_ctx("m15", stamp)).encode() + b'\n{"incomplete":')
    ctxs, malformed = digest.iter_jsonl_lines([path, path.with_suffix(".missing")], SYMBOL)
    assert malformed == 4
    assert len(ctxs["h1"]) == len(ctxs["m15"]) == 1
    errors = capsys.readouterr().err
    assert f"{path}:5:" in errors
    assert ".missing" in errors


def test_iter_jsonl_lines_filters_symbol(jsonl_dir):
    """Seul le symbole demandé est retenu."""
    lines = [
        make_ctx("h1", int(DAY.timestamp()), symbol="EURUSD"),
        make_ctx("H1", int(DAY.timestamp()), symbol="gbpusd"),
        make_ctx("H1", int(DAY.timestamp()), mode="FORMING"),
        make_ctx("h1", int(DAY.timestamp()), topic="forming.h1"),
        make_ctx("h1", int(DAY.timestamp()), is_forming=True),
        make_ctx("m15", int(DAY.timestamp()), symbol="GBPUSD"),
    ]
    write_jsonl(jsonl_dir / f"cortex_observer_{DAY_STR.replace('-', '')}.jsonl", lines)

    files = digest.get_jsonl_files(jsonl_dir, DAY_STR)
    ctxs, malformed = digest.iter_jsonl_lines(files, "GBPUSD")
    assert malformed == 0
    assert len(ctxs["h1"]) == 1
    assert len(ctxs["m15"]) == 1


def test_format_tf_summary_identity_tf_isolation(jsonl_dir):
    """Chaque TF isolé, pas d'agrégation inter-TF."""
    lines = [
        make_ctx("h1", int(DAY.timestamp()), quantile_mode="hourly_utc"),
        make_ctx("h1", int(DAY.timestamp()) + 3600, quantile_mode="global_fallback"),
        make_ctx("m15", int(DAY.timestamp()), quantile_mode="insufficient"),
        make_ctx("m5", int(DAY.timestamp()), quantile_mode=None, epps_filtered=True, tick_volume=50),
    ]
    write_jsonl(jsonl_dir / f"cortex_observer_{DAY_STR.replace('-', '')}.jsonl", lines)

    files = digest.get_jsonl_files(jsonl_dir, DAY_STR)
    ctxs, _ = digest.iter_jsonl_lines(files, SYMBOL)

    report = digest.build_report(DAY_STR, SYMBOL, ctxs, 0)
    # Vérifier séparation TF - ordre alphabétique des clés
    assert "H1: bars=2 quantile_mode={global_fallback:1, hourly_utc:1}" in report
    assert "M15: bars=1 quantile_mode={insufficient:1}" in report
    assert "M5: bars=1 EPPS" in report
    # M15 a les ILR (TF >= M15)
    assert "ilr_balances_peaks" in report


def test_format_tf_ge_m15_factual_events(jsonl_dir):
    """TF >= M15 : velocity_extreme, tail_persistence, basket_node, ilr, macro_tag."""
    ts = int(DAY.timestamp())
    lines = [
        # velocity_extreme high/low - 2 bars with extremes
        make_ctx("h1", ts, velocity_extreme={"delta_gbp": "high", "delta_usd": "normal", "delta_gu": "low"}),
        make_ctx("h1", ts + 3600, velocity_extreme={"delta_gbp": "high", "delta_usd": "normal", "delta_gu": "normal"}),
        # level_tail_persistence >= 3
        make_ctx("h1", ts + 7200, level_tail_persistence={"gbp": 3, "usd": 1}),
        make_ctx("h1", ts + 10800, level_tail_persistence={"gbp": 5, "usd": 0}),
        # basket_node_ex_usd
        make_ctx("h1", ts + 14400, basket_node_ex_usd=5),
        make_ctx("h1", ts + 18000, basket_node_ex_usd=3),
        # ilr_balances peaks
        make_ctx("h1", ts + 21600, ilr_balances={"usd_vs_g7": 1.5, "gbp_eur_vs_rest": -2.0, "carry_vs_funding": 0.3, "gbp_vs_eur": 0.1}),
        make_ctx("h1", ts + 25200, ilr_balances={"usd_vs_g7": -1.0, "gbp_eur_vs_rest": 0.5, "carry_vs_funding": -1.2, "gbp_vs_eur": 0.2}),
        # macro_tag distribution
        make_ctx("h1", ts + 28800, macro_tag="TIER1"),
        make_ctx("h1", ts + 32400, macro_tag="WMR_FIX"),
        make_ctx("h1", ts + 36000, macro_tag="TIER1"),
    ]
    write_jsonl(jsonl_dir / f"cortex_observer_{DAY_STR.replace('-', '')}.jsonl", lines)

    files = digest.get_jsonl_files(jsonl_dir, DAY_STR)
    ctxs, _ = digest.iter_jsonl_lines(files, SYMBOL)

    report = digest.build_report(DAY_STR, SYMBOL, ctxs, 0)
    assert "velocity_extreme: 2 @01:00Z" in report
    assert "level_tail_persistence>=3: 2 @03:00Z" in report
    assert "basket_node_ex_usd: max=5 (2 bars) @05:00Z" in report
    # Format avec + pour les valeurs positives
    assert "ilr_balances_peaks: carry_vs_funding=-1.20 @07:00Z, gbp_eur_vs_rest=-2.00 @06:00Z, gbp_vs_eur=+0.20 @07:00Z, usd_vs_g7=+1.50 @06:00Z" in report
    assert "macro_tag: {TIER1:2, WMR_FIX:1}" in report


def test_format_tf_m5_m1_epps_boundary_only(jsonl_dir):
    """M5/M1 : seulement volume/spread/plage + macro_tag (respect Epps)."""
    ts = int(DAY.timestamp())
    lines = [
        make_ctx("m5", ts, tick_volume=100, spread=0, bar_close=1.2500, macro_tag="TIER1"),
        make_ctx("m5", ts + 300, tick_volume=200, spread=4, bar_close=1.2510, macro_tag=None),
        make_ctx("m5", ts + 600, tick_volume=150, bar_close=1.2495, macro_tag="WMR_FIX"),
        make_ctx("m1", ts, tick_volume=50, bar_close=1.2502, macro_tag="ROLLOVER"),
    ]
    write_jsonl(jsonl_dir / f"cortex_observer_{DAY_STR.replace('-', '')}.jsonl", lines)

    files = digest.get_jsonl_files(jsonl_dir, DAY_STR)
    ctxs, _ = digest.iter_jsonl_lines(files, SYMBOL)

    report = digest.build_report(DAY_STR, SYMBOL, ctxs, 0)
    # M5
    assert "volume: sum=450 avg=150 max=200" in report
    assert "spread: avg=2 max=4" in report
    assert "spread: N/D" in report
    assert "quantile_mode" not in report
    assert "price_range: min=1.24950 max=1.25100" in report
    assert "macro_tag: {TIER1:1, WMR_FIX:1}" in report
    # M1
    assert "volume: sum=50 avg=50 max=50" in report
    assert "price_range: min=1.25020 max=1.25020" in report
    assert "macro_tag: {ROLLOVER:1}" in report
    # Pas de velocity_extreme, tail_persistence, basket_node, ilr sur M5/M1
    assert "velocity_extreme" not in report
    assert "level_tail_persistence" not in report
    assert "basket_node_ex_usd" not in report
    assert "ilr_balances" not in report


def test_atomic_write(tmp_path):
    """Écriture atomique + fsync."""
    out = tmp_path / "digest.txt"
    digest.atomic_write(out, "test content")
    assert out.read_text(encoding="utf-8") == "test content"
    # Fichier tmp nettoyé
    assert not out.with_name(out.name + ".tmp").exists()


def test_atomic_write_failure_preserves_old(tmp_path, monkeypatch):
    """Échec écriture -> ancien fichier préservé."""
    out = tmp_path / "digest.txt"
    out.write_text("old content", encoding="utf-8")

    def fail_replace(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(digest.os, "replace", fail_replace)
    with pytest.raises(OSError):
        digest.atomic_write(out, "new content")
    assert out.read_text(encoding="utf-8") == "old content"


def test_build_report_line_limit_35(jsonl_dir):
    """Rapport ≤ 35 lignes."""
    # Générer beaucoup de TFs avec beaucoup de données
    lines = []
    ts = int(DAY.timestamp())
    for tf in digest.TF_ORDER:
        for j in range(3):
            lines.append(make_ctx(tf, ts + j * digest.TF_SECONDS[tf],
                                  quantile_mode="hourly_utc",
                                  velocity_extreme={"delta_gbp": "high"},
                                  level_tail_persistence={"gbp": 4},
                                  basket_node_ex_usd=2,
                                  ilr_balances={"usd_vs_g7": 1.0}))
    write_jsonl(jsonl_dir / f"cortex_observer_{DAY_STR.replace('-', '')}.jsonl", lines)

    files = digest.get_jsonl_files(jsonl_dir, DAY_STR)
    ctxs, _ = digest.iter_jsonl_lines(files, SYMBOL)
    report = digest.build_report(DAY_STR, SYMBOL, ctxs, 0)

    line_count = len(report.splitlines())
    assert line_count <= 35, f"Report has {line_count} lines, max 35"
    for tf in digest.TF_LABELS.values():
        assert f"{tf}: bars=3" in report


def test_cli_default_directory_matches_observer(monkeypatch):
    monkeypatch.delenv("V10_CORTEX_OUTPUT_DIR", raising=False)
    monkeypatch.setattr(sys, "argv", ["digest", "--date", DAY_STR])
    assert digest.parse_args().input_dir == observer.observer_output_dir()


def test_cli_empty_dir_no_crash(tmp_path, capsys, monkeypatch):
    """Dossier vide/absent -> pas de crash, message clair."""
    empty = tmp_path / "empty"
    # Ne pas créer le dossier
    monkeypatch.setattr(sys, "argv", ["digest", "--input-dir", str(empty), "--date", DAY_STR, "--symbol", SYMBOL])
    ret = digest.main()
    assert ret == 0
    captured = capsys.readouterr()
    assert "Aucun fichier JSONL trouvé" in captured.out


def test_cli_output_file_atomic(tmp_path, monkeypatch):
    """Option --out écrit fichier atomiquement."""
    jsonl_dir = tmp_path / "cortex_observer"
    jsonl_dir.mkdir()
    lines = [make_ctx("h1", int(DAY.timestamp()))]
    write_jsonl(jsonl_dir / f"cortex_observer_{DAY_STR.replace('-', '')}.jsonl", lines)

    out_file = tmp_path / "out.txt"
    monkeypatch.setattr(sys, "argv", ["digest", "--input-dir", str(jsonl_dir), "--date", DAY_STR, "--symbol", SYMBOL, "--out", str(out_file)])
    ret = digest.main()
    assert ret == 0
    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert "V10 CORTEX DIGEST" in content
    assert "H1:" in content


def test_cli_multiple_files_rotation(jsonl_dir, monkeypatch):
    """Multiples fichiers rotation _001, _002 tous lus."""
    write_jsonl(jsonl_dir / f"cortex_observer_{DAY_STR.replace('-', '')}.jsonl",
                [make_ctx("h1", int(DAY.timestamp()))])
    write_jsonl(jsonl_dir / f"cortex_observer_{DAY_STR.replace('-', '')}_001.jsonl",
                [make_ctx("m15", int(DAY.timestamp()))])
    write_jsonl(jsonl_dir / f"cortex_observer_{DAY_STR.replace('-', '')}_002.jsonl",
                [make_ctx("m5", int(DAY.timestamp()))])

    monkeypatch.setattr(sys, "argv", ["digest", "--input-dir", str(jsonl_dir), "--date", DAY_STR, "--symbol", SYMBOL])
    ret = digest.main()
    assert ret == 0


def test_null_non_numeric_and_non_finite_fields(jsonl_dir):
    stamp = int(DAY.timestamp())
    data = [
        {"symbol": SYMBOL, "timeframe": None},
        make_ctx("h1", None),
        make_ctx("h1", stamp, quantile_mode=[], velocity_extreme=[], basket_node_ex_usd=None,
                 level_tail_persistence={"gbp": "4", "usd": None},
                 ilr_balances={"bad": float("inf"), "worse": float("nan")}, macro_tag={}),
        make_ctx("m1", stamp, tick_volume="100", spread=float("inf"), bar_close=None),
        make_ctx("m1", stamp + 60, tick_volume=float("nan"), spread=None, bar_close="invalid"),
    ]
    path = jsonl_dir / "cortex_observer_20261201.jsonl"
    write_jsonl(path, data)
    ctxs, malformed = digest.iter_jsonl_lines([path], SYMBOL)
    assert malformed == 1
    assert digest.format_tf_summary("h1", ctxs["h1"]) == ["  H1: bars=1 quantile_mode={none}"]
    assert digest.format_tf_summary("m1", ctxs["m1"]) == ["  M1: bars=2 EPPS", "    spread: N/D"]


def test_observer_jsonl_integration_rotation_and_resume(jsonl_dir, tmp_path, monkeypatch, capsys):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return DAY.astimezone(tz) if tz else DAY.replace(tzinfo=None)

    monkeypatch.setattr(observer, "datetime", Clock)
    ledger = tmp_path / "ledger.json"
    ledger.write_text("[]", encoding="utf-8")
    config = observer.ObserverConfig(
        output_dir=str(jsonl_dir), news_ledger_path=str(ledger),
        jsonl_max_size_mb=0.0001, observe_only=True,
    )
    forces = {currency: 50 + index / 4 for index, currency in
              enumerate(("gbp", "usd", "eur", "jpy", "cad", "chf", "aud", "nzd"))}
    stamp = int(DAY.timestamp()) + 12 * 3600

    def log_m5(cortex, close, volume):
        for i in range(15):
            warmup = dict(forces, gbp=45 + i % 3, usd=55 - i % 3)
            assert cortex.process_closed_bar(SYMBOL, "m5", stamp - (15 - i) * 300, 1.30, warmup) is None
        return cortex.process_closed_bar(SYMBOL, "m5", stamp, close, dict(forces, gbp=70), volume)

    first = observer.CortexObserver(config)
    try:
        assert first.process_closed_bar(SYMBOL, "h1", stamp, 1.30, forces, 100, warmup_ok=1)
        assert log_m5(first, 1.30, 30)
    finally:
        first.stop()
    resumed = observer.CortexObserver(config)
    try:
        assert log_m5(resumed, 1.31, 70)
    finally:
        resumed.stop()

    assert [path.name for path in digest.get_jsonl_files(jsonl_dir, DAY_STR)] == [
        "cortex_observer_20261201.jsonl", "cortex_observer_20261201_001.jsonl",
        "cortex_observer_20261201_002.jsonl",
    ]
    monkeypatch.setattr(sys, "argv", ["digest", "--date", DAY_STR, "--symbol", "gbpusd"])
    assert digest.main() == 0
    report = capsys.readouterr().out
    assert "Total closed bars: 2" in report
    assert "basket_node_ex_usd: max=7 (1 bars) @12:00Z" in report
    assert "ilr_balances_peaks" in report
    assert "M5: bars=1 EPPS" in report and "volume: sum=70" in report
    assert "spread: N/D" in report and "price_range: min=1.31000 max=1.31000" in report


def test_clipboard_passes_utf8_text_as_stdin(monkeypatch):
    payload = "Séance\n'@\n$(throw 'données')\n"

    def run(args, **kwargs):
        assert kwargs["input"] == payload.encode("utf-8")
        assert payload not in args[-1]
        assert "Set-Clipboard -Value ([Console]::In.ReadToEnd())" in args[-1]
        assert kwargs["check"] is True

    monkeypatch.setattr(digest.subprocess, "run", run)
    assert digest.copy_to_clipboard(payload)


def test_digest_empty_input_no_tf_output():
    """Aucun contexte -> rapport minimal."""
    report = digest.build_report(DAY_STR, SYMBOL, {}, 0)
    assert "Total closed bars: 0" in report
    assert "Malformed lines / read errors skipped: 0" in report
    # Pas de lignes TF
    for tf in digest.TF_ORDER:
        assert digest.TF_LABELS[tf] not in report
