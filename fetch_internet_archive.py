"""Bounded Internet Archive discovery for vocal songs with instrumental backing.

Candidates stay quarantined. This script never grants publication approval.
It uses strict wall-clock, request, download, item-count and per-track screening
limits so a slow external archive cannot hold the Actions job indefinitely.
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
from html import unescape
from pathlib import Path

from audio_screening import screen_audio

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "songs" / "candidates"
MANIFEST = DEST / "candidate_manifest.json"
USER_AGENT = "AI-Song-Studio/1.5 (https://github.com/hameed2003/ai-song-studio)"
MAX_ITEMS = 12
MAX_ATTEMPTS = 24
MAX_BYTES = 50 * 1024 * 1024
MIN_SECONDS = 45
MAX_SECONDS = 900
RUN_BUDGET_SECONDS = 8 * 60
SEARCH_TIMEOUT = 15
METADATA_TIMEOUT = 20
DOWNLOAD_TIMEOUT = 30
SCREEN_TIMEOUT_SECONDS = 75
AUDIO_FORMATS = {"VBR MP3", "MP3", "OGG", "OGG VORBIS", "FLAC", "WAVE", "WAV", "MPEG AUDIO"}
BLOCK = ("podcast", "interview", "speech", "spoken word", "a cappella",
         "acapella", "solo voice", "voice sample", "audiobook", "lecture",
         "karaoke", "instrumental only", "backing track")

LICENSE_QUERY = (
    '(licenseurl:"http://creativecommons.org/publicdomain/zero/1.0/" OR '
    'licenseurl:"https://creativecommons.org/publicdomain/zero/1.0/" OR '
    'licenseurl:"http://creativecommons.org/licenses/by/3.0/" OR '
    'licenseurl:"https://creativecommons.org/licenses/by/3.0/" OR '
    'licenseurl:"http://creativecommons.org/licenses/by/4.0/" OR '
    'licenseurl:"https://creativecommons.org/licenses/by/4.0/")'
)
SEARCHES = [
    f'mediatype:audio AND {LICENSE_QUERY} AND (title:song OR subject:song)',
    f'mediatype:audio AND {LICENSE_QUERY} AND (title:vocal OR subject:vocal OR subject:singing)',
    f'mediatype:audio AND {LICENSE_QUERY} AND (title:folk OR subject:"folk music")',
]


def request_json(url: str, timeout: int) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def clean(value) -> str:
    if isinstance(value, list):
        value = "; ".join(str(x) for x in value)
    return re.sub(r"\\s+", " ", unescape(re.sub(r"<[^>]+>", "", str(value or "")))).strip()


def allowed_license(url: str) -> bool:
    value = url.lower().rstrip("/")
    return (
        "creativecommons.org/publicdomain/zero/1.0" in value
        or "creativecommons.org/licenses/by/3.0" in value
        or "creativecommons.org/licenses/by/4.0" in value
    )


def duration(path: Path) -> float:
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True, timeout=20,
    )
    return float(p.stdout.strip())


def download(url: str, target: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    total = 0
    with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as response, target.open("wb") as out:
        while True:
            chunk = response.read(256 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_BYTES:
                raise ValueError("file exceeds size limit")
            out.write(chunk)
    if total == 0:
        raise ValueError("empty download")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _screen_with_timeout(path: Path) -> dict:
    def expired(_signum, _frame):
        raise TimeoutError(f"audio screening exceeded {SCREEN_TIMEOUT_SECONDS}s")
    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(SCREEN_TIMEOUT_SECONDS)
    try:
        return screen_audio(path)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def main() -> None:
    started = time.monotonic()
    deadline = started + RUN_BUDGET_SECONDS
    DEST.mkdir(parents=True, exist_ok=True)
    try:
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    except (OSError, json.JSONDecodeError):
        manifest = {}
    seen_hashes = {v.get("sha256") for v in manifest.values() if isinstance(v, dict)}
    seen_ids = set()
    added = 0
    attempts = 0

    print(
        f"Internet Archive discovery started: budget={RUN_BUDGET_SECONDS}s, "
        f"max_items={MAX_ITEMS}, max_attempts={MAX_ATTEMPTS}.",
        flush=True,
    )

    for search_number, query in enumerate(SEARCHES, start=1):
        if added >= MAX_ITEMS or attempts >= MAX_ATTEMPTS or time.monotonic() >= deadline:
            break
        params = urllib.parse.urlencode({
            "q": query,
            "fl[]": ["identifier", "title", "creator", "licenseurl"],
            "rows": 30,
            "sort[]": "downloads desc",
            "output": "json",
        }, doseq=True)
        try:
            docs = request_json(
                "https://archive.org/advancedsearch.php?" + params, SEARCH_TIMEOUT
            ).get("response", {}).get("docs", [])
            print(f"Search {search_number}/{len(SEARCHES)} returned {len(docs)} records.", flush=True)
        except Exception as exc:
            print(f"Search {search_number} failed: {type(exc).__name__}: {exc}", flush=True)
            continue

        for doc in docs:
            if added >= MAX_ITEMS or attempts >= MAX_ATTEMPTS or time.monotonic() >= deadline:
                break
            identifier = clean(doc.get("identifier"))
            if not identifier or identifier in seen_ids:
                continue
            seen_ids.add(identifier)
            item_title = clean(doc.get("title"))
            creator = clean(doc.get("creator")) or "Creator not listed"
            license_url = clean(doc.get("licenseurl"))
            searchable = (item_title + " " + creator).lower()
            if any(term in searchable for term in BLOCK) or not allowed_license(license_url):
                continue

            attempts += 1
            print(
                f"Candidate check {attempts}/{MAX_ATTEMPTS}: {identifier} "
                f"({added} accepted so far).",
                flush=True,
            )
            target = None
            try:
                metadata = request_json(
                    "https://archive.org/metadata/" + urllib.parse.quote(identifier, safe=""),
                    METADATA_TIMEOUT,
                )
                meta = metadata.get("metadata", {})
                actual_license = clean(meta.get("licenseurl") or license_url)
                if not allowed_license(actual_license):
                    continue
                playable = []
                for item in metadata.get("files", []):
                    fmt = clean(item.get("format")).upper()
                    name = clean(item.get("name"))
                    size = int(item.get("size") or 0)
                    if fmt in AUDIO_FORMATS and name and 0 < size <= MAX_BYTES:
                        try:
                            seconds = float(item.get("length") or 0)
                        except (TypeError, ValueError):
                            seconds = 0
                        if MIN_SECONDS <= seconds <= MAX_SECONDS:
                            playable.append((seconds, name, size))
                if not playable:
                    print(f"Skipped {identifier}: no eligible audio file.", flush=True)
                    continue

                seconds, filename, _ = max(playable, key=lambda item: item[0])
                safe = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).name)[:90]
                target = DEST / f"ia_{identifier[:45]}_{safe}"
                if target.exists():
                    continue
                server = metadata.get("server")
                directory = metadata.get("dir", "")
                if not server:
                    continue
                direct_url = "https://" + server + directory + "/" + urllib.parse.quote(filename, safe="/")
                download(direct_url, target)
                actual_duration = duration(target)
                if not MIN_SECONDS <= actual_duration <= MAX_SECONDS:
                    target.unlink(missing_ok=True)
                    continue
                digest = sha256_file(target)
                if digest in seen_hashes:
                    target.unlink(missing_ok=True)
                    continue

                screening = _screen_with_timeout(target)
                if screening.get("status") != "likely_vocal_with_instrumental":
                    target.unlink(missing_ok=True)
                    print(
                        f"Rejected {identifier}: {screening.get('reasons', [])}",
                        flush=True,
                    )
                    continue

                seen_hashes.add(digest)
                page_url = "https://archive.org/details/" + urllib.parse.quote(identifier, safe="")
                manifest[target.name] = {
                    "title": item_title or Path(filename).stem,
                    "artist": "Performer not verified",
                    "attributed_creator": creator,
                    "discovery_source": "Internet Archive",
                    "page_url": page_url,
                    "direct_url": direct_url,
                    "license": actual_license,
                    "license_url": actual_license,
                    "duration_seconds": round(actual_duration, 2),
                    "sha256": digest,
                    "audio_screening": screening,
                    "approval_status": "UNREVIEWED - DO NOT PUBLISH",
                }
                added += 1
                print(f"Quarantined candidate {added}/{MAX_ITEMS}: {target.name} ({actual_duration:.0f}s)", flush=True)
            except Exception as exc:
                if target is not None:
                    target.unlink(missing_ok=True)
                print(f"Skipped {identifier}: {type(exc).__name__}: {exc}", flush=True)

    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    elapsed = time.monotonic() - started
    print(
        f"Internet Archive discovery finished in {elapsed:.1f}s. "
        f"New candidates: {added}; checked: {attempts}.",
        flush=True,
    )
    print("All candidates remain unapproved; rights and content review are still required.", flush=True)


if __name__ == "__main__":
    main()
