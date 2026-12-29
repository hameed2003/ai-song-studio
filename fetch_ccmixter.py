"""Fetch one curated ccMixter vocal-with-instrumental track for review.

This seed test deliberately fetches one known CC BY remix. It never auto-approves
or publishes the recording; audio and rights remain in the quarantine manifest.
"""
from __future__ import annotations

import hashlib
import json
import re
import signal
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path
from urllib.error import HTTPError

from audio_screening import screen_audio

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "songs" / "candidates"
MANIFEST = DEST / "candidate_manifest.json"

UPLOAD_ID = "64191"
ARTIST_SLUG = "zep_hurme"
TITLE = "Traveling Lights"
ARTIST = "Zep Hurme feat. DeBenedictis (Lisa DeBenedictis)"
PAGE_URL = f"https://ccmixter.org/files/{ARTIST_SLUG}/{UPLOAD_ID}"
EXPECTED_LICENSE = "https://creativecommons.org/licenses/by/3.0/"
USER_AGENT = "AI-Song-Studio/1.0 (open-source educational music discovery)"
MAX_BYTES = 50 * 1024 * 1024
MAX_SECONDS = 600
DOWNLOAD_TIMEOUT = 35
SCREEN_TIMEOUT = 75


def request_bytes(url: str, timeout: int = 25, referer: str | None = None) -> bytes:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json,audio/*,*/*;q=0.8",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def request_json(url: str) -> object:
    return json.loads(request_bytes(url).decode("utf-8"))


def first_entries(payload: object) -> list[dict]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in ("response", "results", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
    return []


def allowed_by_license(url: str, name: str) -> bool:
    u = (url or "").strip().lower().rstrip("/")
    n = (name or "").strip().lower()
    return (
        "creativecommons.org/licenses/by/3.0" in u
        or "creativecommons.org/licenses/by/4.0" in u
    ) and not any(term in u or term in n for term in ("by-nc", "by-sa", "by-nd", "noncommercial", "sharealike", "noderivatives"))


def safe_filename(value: str) -> str:
    name = Path(value).name
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return (name or "ccmixter_track.mp3")[:100]


def duration_seconds(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        capture_output=True, text=True, check=True, timeout=20,
    )
    seconds = float(result.stdout.strip())
    if seconds <= 0:
        raise ValueError("Invalid audio duration")
    return seconds


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def screen_with_timeout(path: Path) -> dict:
    def expired(_signum, _frame):
        raise TimeoutError(f"audio screening exceeded {SCREEN_TIMEOUT}s")
    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(SCREEN_TIMEOUT)
    try:
        return screen_audio(path)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def discover_downloads() -> tuple[list[dict], dict]:
    base = "https://ccmixter.org/api/query"
    files_url = base + "?" + urllib.parse.urlencode(
        {"f": "json", "dataview": "files", "ids": UPLOAD_ID}
    )
    info_url = base + "?" + urllib.parse.urlencode(
        {"f": "json", "dataview": "info", "ids": UPLOAD_ID}
    )
    files_payload = request_json(files_url)
    info_payload = request_json(info_url)

    file_entries = first_entries(files_payload)
    info_entries = first_entries(info_payload)
    info = info_entries[0] if info_entries else {}

    files: list[dict] = []
    for entry in file_entries:
        nested = entry.get("files")
        if isinstance(nested, list):
            files.extend(x for x in nested if isinstance(x, dict))
        elif entry.get("download_url") or entry.get("file_url"):
            files.append(entry)

    # The legacy m3u response is a fallback when the structured file view is empty.
    if not files:
        m3u_url = base + "?" + urllib.parse.urlencode({"f": "m3u", "ids": UPLOAD_ID})
        lines = request_bytes(m3u_url).decode("utf-8", "replace").splitlines()
        for line in lines:
            value = line.strip()
            if value and not value.startswith("#"):
                files.append({"download_url": value, "file_name": value.rsplit("/", 1)[-1]})

    return files, info


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    manifest = {}
    if MANIFEST.exists():
        try:
            manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                manifest = {}
        except (OSError, json.JSONDecodeError):
            manifest = {}

    print(f"ccMixter one-song discovery: {TITLE} ({UPLOAD_ID})", flush=True)
    files, info = discover_downloads()
    license_url = str(info.get("license_url") or EXPECTED_LICENSE)
    license_name = str(info.get("license_name") or "Creative Commons Attribution 3.0")
    print(
        f"ccMixter metadata: files={len(files)}, license={license_name}, "
        f"license_url={license_url}",
        flush=True,
    )
    if not allowed_by_license(license_url, license_name):
        raise RuntimeError(f"Refusing non-commercial or incompatible license: {license_url}")

    candidates = []
    for entry in files:
        url = str(entry.get("download_url") or entry.get("file_url") or "").strip()
        file_name = str(
            entry.get("file_name") or entry.get("filename") or
            entry.get("file_nicname") or url.rsplit("/", 1)[-1]
        )
        if not url or not re.search(r"\.(mp3|ogg|oga|flac|wav|m4a)(?:$|[?#])", file_name, re.I):
            continue
        size = int(entry.get("file_rawsize") or entry.get("filesize") or 0)
        if size and size > MAX_BYTES:
            continue
        candidates.append((0 if file_name.lower().endswith(".mp3") else 1, file_name, url))

    if not candidates:
        raise RuntimeError("ccMixter API returned no supported audio download for the selected track")

    _, file_name, direct_url = sorted(candidates)[0]
    target = DEST / f"ccmixter_{UPLOAD_ID}_{safe_filename(file_name)}"
    if target.exists():
        target.unlink()

    try:
        data = request_bytes(direct_url, timeout=DOWNLOAD_TIMEOUT, referer=PAGE_URL)
        if not data:
            raise RuntimeError("ccMixter returned an empty audio download")
        if len(data) > MAX_BYTES:
            raise RuntimeError("ccMixter audio exceeds the configured size limit")
        target.write_bytes(data)

        seconds = duration_seconds(target)
        if seconds > MAX_SECONDS:
            raise RuntimeError(f"Unexpectedly long one-song file: {seconds:.1f}s")

        screening = screen_with_timeout(target)
        print(f"Audio duration: {seconds:.1f}s", flush=True)
        print(f"Audio screening: {json.dumps(screening, ensure_ascii=False)}", flush=True)
        # YAMNet is a screening aid, not an authority on song identity.
        # Keep the downloaded file for human listening even if the model is uncertain.
        digest = sha256_file(target)
        manifest[target.name] = {
            "title": TITLE,
            "artist": ARTIST,
            "attributed_creator": "Zep Hurme",
            "featured_vocalist": "Lisa DeBenedictis (DeBenedictis)",
            "discovery_source": "ccMixter",
            "page_url": PAGE_URL,
            "direct_url": direct_url,
            "license": license_name,
            "license_url": license_url,
            "duration_seconds": round(seconds, 2),
            "sha256": digest,
            "audio_screening": screening,
            "human_listening_required": True,
            "attribution_text": (
                '“Traveling Lights” by Zep Hurme, featuring vocals by Lisa DeBenedictis '
                '(DeBenedictis), available at ' + PAGE_URL + '. '
                'The vocal source “Traveling Lights” by DeBenedictis is at '
                'https://ccmixter.org/files/lisadb/56847. '
                'Licensed under Creative Commons Attribution 3.0 (CC BY 3.0): '
                'https://creativecommons.org/licenses/by/3.0/.'
            ),
            "approval_status": "UNREVIEWED - DO NOT PUBLISH",
        }
        MANIFEST.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(
            f"SUCCESS: one unreviewed song candidate saved: {target.name} "
            f"({seconds / 60:.2f} minutes). Model result: {screening.get('status')}. It remains unapproved.",
            flush=True,
        )
    except Exception:
        target.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    main()
