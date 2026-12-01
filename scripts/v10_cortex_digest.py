#!/usr/bin/env python3
"""
v10_cortex_digest.py — Compresseur de logs Cortex V2 (lecture seule)
Parcourt les fichiers JSONL générés par Cortex Observateur V2 et produit un rapport texte compact
(≤ 35 lignes) lisible en < 5s pour la Tour de Contrôle et le Hub Drive.
Structure par TF isolé (IDENTITÉ TF) — zéro agrégation inter-TF.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import mean


TF_ORDER = ["w1", "d1", "h4", "h1", "m30", "m15", "m5", "m1"]
TF_LABELS = {"w1": "W1", "d1": "D1", "h4": "H4", "h1": "H1", "m30": "M30", "m15": "M15", "m5": "M5", "m1": "M1"}
TF_SECONDS = {"w1": 604800, "d1": 86400, "h4": 14400, "h1": 3600, "m30": 1800, "m15": 900, "m5": 300, "m1": 60}
EPPS_TFS = {"m1", "m5"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="V10 Cortex Digest — compact report from JSONL logs")
    default_dir = Path(__file__).resolve().parents[1] / "exports" / "cortex_observer"
    parser.add_argument("--input-dir", default=os.environ.get("V10_CORTEX_OUTPUT_DIR") or str(default_dir),
                        help="Dossier JSONL (défaut : V10_CORTEX_OUTPUT_DIR ou exports/cortex_observer)")
    parser.add_argument("--date", type=str, required=True, help="Date UTC YYYY-MM-DD (ex: 2026-12-01)")
    parser.add_argument("--symbol", type=str, default="GBPUSD", help="Symbole (défaut: GBPUSD)")
    parser.add_argument("--out", type=str, help="Fichier de sortie (écriture atomique). Si absent: stdout.")
    parser.add_argument("--copy", action="store_true", help="Copie aussi dans le presse-papiers (Windows)")
    return parser.parse_args()


def get_jsonl_files(input_dir: Path, target_date: str) -> list[Path]:
    """Sélectionne la base datée de l'Observer et ses segments numériques."""
    day = re.escape(target_date.replace("-", ""))
    pattern = re.compile(rf"cortex_observer_{day}(?:_([0-9]+))?\.jsonl")
    try:
        files = []
        for path in input_dir.iterdir():
            match = pattern.fullmatch(path.name)
            if match and path.is_file():
                suffix = match[1]
                files.append((-1 if suffix is None else int(suffix), path.name, path))
    except FileNotFoundError:
        return []
    return [path for _, _, path in sorted(files)]


def finite_number(value) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def bar_utc(value) -> datetime | None:
    if not finite_number(value) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def iter_jsonl_lines(files: list[Path], symbol: str) -> tuple[dict[str, list[dict]], int]:
    """Lit le JSONL UTF-8 et retourne les barres closes ainsi que le nombre d'erreurs."""
    bars_by_tf = defaultdict(dict)
    skipped = 0
    symbol = symbol.casefold()
    for path in files:
        try:
            with path.open("rb") as stream:
                for line_no, raw in enumerate(stream, 1):
                    try:
                        line = raw.decode("utf-8-sig" if line_no == 1 else "utf-8").strip()
                        if not line:
                            continue
                        ctx = json.loads(line)
                    except UnicodeError as exc:
                        print(f"[Digest] {path}:{line_no}: {exc}", file=sys.stderr)
                        skipped += 1
                        continue
                    except (ValueError, RecursionError):
                        skipped += 1
                        continue
                    if not isinstance(ctx, dict):
                        skipped += 1
                        continue
                    logged_symbol = ctx.get("symbol")
                    if not isinstance(logged_symbol, str) or logged_symbol.casefold() != symbol:
                        continue
                    mode = ctx.get("mode")
                    topic = ctx.get("topic")
                    if (ctx.get("forming") is True or ctx.get("is_forming") is True
                            or ctx.get("closed") is False
                            or (isinstance(mode, str) and mode.casefold() == "forming")
                            or (isinstance(topic, str) and topic.casefold().startswith("forming."))):
                        continue
                    tf = ctx.get("timeframe")
                    tf = tf.lower() if isinstance(tf, str) else ""
                    if tf not in TF_LABELS:
                        continue
                    stamp = ctx.get("bar_time")
                    if bar_utc(stamp) is None:
                        skipped += 1
                        continue
                    bars_by_tf[tf][stamp] = ctx
        except OSError as exc:
            print(f"[Digest] {path}: {exc}", file=sys.stderr)
            skipped += 1

    return {tf: list(bars.values()) for tf, bars in bars_by_tf.items()}, skipped


def field_counts(ctxs: list[dict], field: str) -> str:
    counts = Counter(
        " ".join(value.split())
        for ctx in ctxs if isinstance(value := ctx.get(field), str) and value.strip()
    )
    return ", ".join(f"{key}:{count}" for key, count in sorted(counts.items()))


def mapping(ctx: dict, field: str) -> dict:
    value = ctx.get(field)
    return value if isinstance(value, dict) else {}


def latest_bar_time(ctxs: list[dict]) -> str:
    stamps = [stamp for ctx in ctxs if (stamp := bar_utc(ctx.get("bar_time"))) is not None]
    return f" @{max(stamps):%H:%M}Z" if stamps else ""


def format_tf_summary(tf: str, ctxs: list[dict]) -> list[str]:
    """Résume un TF en une ou deux lignes, selon la frontière EPPS."""
    if not ctxs:
        return []

    header = f"  {TF_LABELS[tf]}: bars={len(ctxs)}"
    details = []
    if tf in EPPS_TFS:
        header += " EPPS"
        volumes = [v for ctx in ctxs if finite_number(v := ctx.get("tick_volume")) and v >= 0]
        if volumes:
            total = sum(volumes)
            total_text = f"{total:g}" if finite_number(total) else "N/D"
            details.append(f"volume: sum={total_text} avg={mean(volumes):g} max={max(volumes):g}")
        spreads = [v for ctx in ctxs if finite_number(v := ctx.get("spread")) and v >= 0]
        details.append(f"spread: avg={mean(spreads):g} max={max(spreads):g}" if spreads else "spread: N/D")
        closes = [v for ctx in ctxs if finite_number(v := ctx.get("bar_close"))]
        if closes:
            details.append(f"price_range: min={min(closes):.5f} max={max(closes):.5f}")
    else:
        modes = field_counts(ctxs, "quantile_mode") or "none"
        header += f" quantile_mode={{{modes}}}"
        events = {
            field: [ctx for ctx in ctxs if mapping(ctx, field)]
            for field in ("dynamic_extreme", "domino_oceanic", "basket_node")
        }
        events["velocity_extreme"] = [
            ctx for ctx in ctxs
            if any(v in ("high", "low") for v in mapping(ctx, "velocity_extreme").values())
        ]
        events["level_tail_persistence>=3"] = [
            ctx for ctx in ctxs
            if any(finite_number(v) and v >= 3 for v in mapping(ctx, "level_tail_persistence").values())
        ]
        for label, bars in events.items():
            if bars:
                details.append(f"{label}: {len(bars)}{latest_bar_time(bars)}")

        nodes = [ctx for ctx in ctxs if finite_number(v := ctx.get("basket_node_ex_usd")) and v > 0]
        if nodes:
            peak = max(ctx["basket_node_ex_usd"] for ctx in nodes)
            details.append(f"basket_node_ex_usd: max={peak:g} ({len(nodes)} bars){latest_bar_time(nodes)}")

        peaks = {}
        for ctx in ctxs:
            for name, value in mapping(ctx, "ilr_balances").items():
                if finite_number(value) and (name not in peaks or abs(value) >= abs(peaks[name][0])):
                    peaks[name] = (value, ctx)
        if peaks:
            values = ", ".join(
                f"{' '.join(name.split())}={value:+.2f}{latest_bar_time([ctx])}"
                for name, (value, ctx) in sorted(peaks.items())
            )
            details.append(f"ilr_balances_peaks: {values}")

    tags = field_counts(ctxs, "macro_tag")
    if tags:
        latest = ""
        if tf not in EPPS_TFS:
            latest = latest_bar_time([
                ctx for ctx in ctxs if isinstance(tag := ctx.get("macro_tag"), str) and tag.strip()
            ])
        details.append(f"macro_tag: {{{tags}}}{latest}")
    return [header, "    " + " | ".join(details)] if details else [header]


def build_report(target_date: str, symbol: str, contexts_by_tf: dict[str, list[dict]], malformed: int) -> str:
    """Construit le rapport sans tronquer de TF."""
    lines = [f"=== V10 CORTEX DIGEST {target_date} {symbol} ==="]
    total_bars = sum(len(contexts_by_tf.get(tf, ())) for tf in TF_ORDER)
    lines.append(f"Total closed bars: {total_bars} | Malformed lines / read errors skipped: {malformed}")
    for tf in TF_ORDER:
        lines.extend(format_tf_summary(tf, contexts_by_tf.get(tf, [])))
    return "\n".join(lines)


def atomic_write(path: Path, content: str) -> None:
    """Écriture atomique avec fsync."""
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


def copy_to_clipboard(text: str) -> bool:
    """Copie dans le presse-papiers Windows (PowerShell)."""
    command = (
        "[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false); "
        "$ErrorActionPreference = 'Stop'; "
        "Set-Clipboard -Value ([Console]::In.ReadToEnd())"
    )
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                       input=text.encode("utf-8"), check=True, capture_output=True, timeout=3)
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return False
    return True


def main() -> int:
    args = parse_args()

    # Valider la date
    try:
        target_date = date.fromisoformat(args.date).isoformat()
        if target_date != args.date:
            raise ValueError("Format YYYY-MM-DD requis")
    except ValueError:
        print(f"[Digest] Format date invalide: {args.date} (attendu YYYY-MM-DD)", file=sys.stderr)
        return 1

    input_dir = Path(args.input_dir)
    symbol = " ".join(args.symbol.upper().split())

    # Trouver les fichiers JSONL
    try:
        jsonl_files = get_jsonl_files(input_dir, target_date)
    except OSError as exc:
        print(f"[Digest] {input_dir}: {exc}", file=sys.stderr)
        return 1
    if not jsonl_files:
        report = f"=== V10 CORTEX DIGEST {args.date} {symbol} ===\nAucun fichier JSONL trouvé dans {input_dir}"
    else:
        contexts_by_tf, malformed = iter_jsonl_lines(jsonl_files, symbol)
        report = build_report(args.date, symbol, contexts_by_tf, malformed)

    # Sortie
    if args.out:
        out_path = Path(args.out)
        atomic_write(out_path, report)
        print(f"[Digest] Écrit: {out_path}")
    else:
        print(report)

    # Copie presse-papiers
    if args.copy:
        if copy_to_clipboard(report):
            print("[Digest] Copié dans le presse-papiers", file=sys.stderr)
        else:
            print("[Digest] Échec copie presse-papiers", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())