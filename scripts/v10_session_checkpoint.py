"""Save local code and documentation changes against HEAD, including deletions."""

import hashlib
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from v10_session_brief import ROOT, git

# The checkpoint covers source, tests, documentation and built MT4 EAs.
# Runtime data, private configuration and Git history have separate lifecycles.
SCOPE = (
    ":(top,glob)*.md", ":(glob)core/**/*.py", ":(glob)scripts/**/*.py",
    ":(glob)tests/**/*.py", ":(glob)docs/**/*.md", ":(glob)ea/**/*.mq4",
    ":(glob)ea/**/*.mqh", ":(glob)ea/**/*.ex4",
)


def changed_names(*args):
    raw = subprocess.check_output(["git", "--no-optional-locks", "-C", str(ROOT), *args, "--", *SCOPE])
    return {name.decode("utf-8") for name in raw.split(b"\0") if name}


def main():
    revision = git("rev-parse", "HEAD")
    paths = changed_names("diff", "--no-renames", "--name-only", "-z", revision)
    paths.update(changed_names("ls-files", "--others", "--exclude-standard", "-z"))
    if not paths:
        print("Aucun changement dans le périmètre.")
        return

    created = datetime.now(timezone.utc)
    folder = ROOT / "reports" / "passations"
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / f"reprise-{created:%Y%m%dT%H%M%S%fZ}-{revision[:8]}.zip"
    manifest = {"base_commit": revision, "utc": created.isoformat(), "sha256": {}, "deleted": []}
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        archive = Path(tmp) / "checkpoint.zip"
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
            for name in sorted(paths):
                path = ROOT / name
                if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                    raise ValueError(f"Chemin non pris en charge : {name}")
                try:
                    contents = path.read_bytes()
                except FileNotFoundError:
                    manifest["deleted"].append(name)
                    continue
                bundle.writestr("files/" + name, contents)
                manifest["sha256"][name] = hashlib.sha256(contents).hexdigest()
            bundle.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        with ZipFile(archive) as bundle:
            saved = json.loads(bundle.read("manifest.json"))
            for name, expected in saved["sha256"].items():
                if hashlib.sha256(bundle.read("files/" + name)).hexdigest() != expected:
                    raise ValueError(f"Empreinte incorrecte : {name}")
        archive.rename(destination)
    print(destination)
    print(f"{len(manifest['sha256'])} fichiers vérifiés, {len(manifest['deleted'])} suppressions consignées.")


if __name__ == "__main__":
    main()
