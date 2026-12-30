"""Ledger of recordings already published, so no video repeats an earlier song."""
from __future__ import annotations

import json
from pathlib import Path

LEDGER_NAME = "used_tracks.json"


def load(root: Path) -> list[dict]:
    path = Path(root) / LEDGER_NAME
    if not path.exists():
        return []
    # A damaged ledger must stop the build rather than allow repeats.
    payload = json.loads(path.read_text(encoding="utf-8"))
    tracks = payload.get("tracks") if isinstance(payload, dict) else None
    if not isinstance(tracks, list):
        raise RuntimeError("used_tracks.json is malformed")
    return tracks


def keys(tracks: list[dict]) -> set[str]:
    return {str(t[f]).lower().rstrip("/") for t in tracks for f in ("sha256", "source_url") if t.get(f)}


def record(root: Path, published: list[dict], used_in: str) -> None:
    tracks = load(root)
    known = keys(tracks)
    for item in published:
        if item["sha256"].lower() not in known:
            tracks.append({"sha256": item["sha256"], "title": item["title"],
                           "source_url": item["source_url"], "used_in": used_in})
    (Path(root) / LEDGER_NAME).write_text(
        json.dumps({"schema_version": 1, "tracks": tracks}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
