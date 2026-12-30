"""Add another restored quarantine bundle into the current queue."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path


def merge(source: Path, target: Path) -> int:
    def load(directory: Path) -> dict:
        path = directory / "candidate_manifest.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    manifest = load(target)
    hashes = {item.get("sha256") for item in manifest.values()}
    added = 0
    for name, item in load(source).items():
        audio = source / name
        if Path(name).name != name or item.get("sha256") in hashes or not audio.is_file():
            continue
        shutil.copyfile(audio, target / name)
        manifest[name] = item
        hashes.add(item.get("sha256"))
        added += 1
    (target / "candidate_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return added


if __name__ == "__main__":
    print(f"Merged extra candidates: {merge(Path(sys.argv[1]), Path(sys.argv[2]))}")
