"""Generate a read-only session brief for the current PowerFlow checkout."""

import json
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIMEFRAMES = ("m1", "m5", "m15", "m30", "h1", "h4", "d1", "w1")
KEY_FILES = (
    "STATE.md",
    "GPT_HANDOFF_20261129.md",
    "core/v10/v10_bridge_v11.py",
    "core/v10/v10_cortex_live.py",
    "ea/V10_EA.ex4",
    "scripts/v10_health_check.py",
)


def git(*args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-C", str(ROOT), *args],
        encoding="utf-8", errors="replace",
    ).rstrip("\r\n")


def history_counts():
    database = ROOT / "data" / "v10_closed.db"
    counts = {}
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.execute("BEGIN")
        for timeframe in TIMEFRAMES:
            # Table names come exclusively from the constant above.
            query = f"SELECT COUNT(*) FROM closed_{timeframe} WHERE symbol = ?"
            counts[timeframe] = db.execute(query, ("GBPUSD",)).fetchone()[0]
    return counts


def main():
    revision = git("rev-parse", "HEAD")
    committed = set(git("ls-tree", "-r", "--name-only", revision, "--", *KEY_FILES).splitlines())
    changes = git("status", "--porcelain=v1", "-uall").splitlines()
    report = {
        "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "revision": revision,
        "branch": git("branch", "--show-current") or "(detached HEAD)",
        "remotes": git("remote").splitlines(),
        "changed_tracked_paths": sum(not line.startswith("??") for line in changes),
        "untracked_paths": sum(line.startswith("??") for line in changes),
        "key_files": {
            path: {"on_disk": (ROOT / path).is_file(), "in_commit": path in committed}
            for path in KEY_FILES
        },
    }
    try:
        report["gbpusd_closed_rows"] = history_counts()
    except sqlite3.Error as exc:
        report["history_read_error"] = str(exc)
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return int("history_read_error" in report)


if __name__ == "__main__":
    raise SystemExit(main())
