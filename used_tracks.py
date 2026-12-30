"""Fail-closed ledger of recordings already used in previous videos.

Backward compatible with SHA-256/source-URL records. New entries also retain
normalized title/performer identity and Chromaprint fingerprints when available.
"""
from __future__ import annotations
import json
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path

LEDGER_NAME = "used_tracks.json"

def load(root: Path) -> list[dict]:
    path = Path(root) / LEDGER_NAME
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    tracks = payload.get("tracks") if isinstance(payload, dict) else None
    if not isinstance(tracks, list) or any(not isinstance(x, dict) for x in tracks):
        raise RuntimeError("used_tracks.json is malformed")
    return tracks

def _normal_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return " ".join(re.findall(r"[\w]+", value, flags=re.UNICODE))

def identity_key(title: str, artist: str) -> str:
    title_key, artist_key = _normal_text(title), _normal_text(artist)
    if not title_key or not artist_key or artist_key in {"unknown", "artist not listed", "creator not listed"}:
        return ""
    return f"identity:{title_key}|{artist_key}"

def fingerprint_key(value: str) -> str:
    value = str(value or "").strip()
    return f"fingerprint:{value}" if value else ""

def audio_fingerprint(path: Path) -> str:
    """Return Chromaprint when fpcalc exists; otherwise return empty."""
    executable = shutil.which("fpcalc")
    if not executable:
        return ""
    try:
        result = subprocess.run(
            [executable, "-json", "-length", "0", str(path)],
            check=True, capture_output=True, text=True, timeout=90,
        )
        return str(json.loads(result.stdout).get("fingerprint") or "").strip()
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
        return ""

def keys(tracks: list[dict]) -> set[str]:
    result = set()
    for item in tracks:
        values = (
            str(item.get("sha256", "")).strip().lower(),
            str(item.get("source_url", "")).strip().lower().rstrip("/"),
            identity_key(str(item.get("title", "")), str(item.get("artist", ""))),
            fingerprint_key(str(item.get("audio_fingerprint", ""))),
        )
        result.update(x for x in values if x)
    return result

def record(root: Path, published: list[dict], used_in: str) -> None:
    tracks = load(root)
    known = keys(tracks)
    for item in published:
        sha = str(item.get("sha256", "")).strip().lower()
        source = str(item.get("source_url", "")).strip()
        title = str(item.get("title", "")).strip()
        artist = str(item.get("artist", "")).strip()
        fingerprint = str(item.get("audio_fingerprint", "")).strip()
        if not fingerprint and item.get("path"):
            candidate = (Path(root) / str(item["path"])).resolve()
            if candidate.is_file():
                fingerprint = audio_fingerprint(candidate)
        new_keys = {x for x in (
            sha, source.lower().rstrip("/"), identity_key(title, artist), fingerprint_key(fingerprint)
        ) if x}
        if new_keys & known:
            continue
        entry = {"sha256": sha, "title": title, "artist": artist,
                 "source_url": source, "used_in": used_in}
        if fingerprint:
            entry["audio_fingerprint"] = fingerprint
        if item.get("source_id"):
            entry["source_id"] = str(item["source_id"])
        tracks.append(entry)
        known.update(new_keys)
    (Path(root) / LEDGER_NAME).write_text(
        json.dumps({"schema_version": 1, "tracks": tracks}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
