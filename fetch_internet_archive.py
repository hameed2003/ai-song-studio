"""Discover Creative Commons vocal-song candidates from Internet Archive.

All files remain quarantined in songs/candidates. This discovery script never
adds anything to the production approval manifest.
"""
from __future__ import annotations

import hashlib
import json
import re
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
USER_AGENT = "AI-Song-Studio/1.4 (https://github.com/hameed2003/ai-song-studio)"
MAX_ITEMS = 80
MAX_BYTES = 50 * 1024 * 1024
MIN_SECONDS = 45
MAX_SECONDS = 900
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

def request_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=45) as response:
        return json.loads(response.read().decode("utf-8"))

def clean(value) -> str:
    if isinstance(value, list):
        value = "; ".join(str(x) for x in value)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", str(value or "")))).strip()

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
        capture_output=True, text=True, check=True,
    )
    return float(p.stdout.strip())

def download(url: str, target: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    total = 0
    with urllib.request.urlopen(req, timeout=120) as response, target.open("wb") as out:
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

def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    manifest_path = MANIFEST
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    except (OSError, json.JSONDecodeError):
        manifest = {}
    seen_hashes = {v.get("sha256") for v in manifest.values() if isinstance(v, dict)}
    seen_ids = set()
    added = 0

    for query in SEARCHES:
        if added >= MAX_ITEMS:
            break
        params = urllib.parse.urlencode({
            "q": query,
            "fl[]": ["identifier", "title", "creator", "licenseurl"],
            "rows": 100,
            "sort[]": "downloads desc",
            "output": "json",
        }, doseq=True)
        try:
            docs = request_json("https://archive.org/advancedsearch.php?" + params).get("response", {}).get("docs", [])
        except Exception as exc:
            print(f"Internet Archive search failed: {exc}")
            continue

        for doc in docs:
            if added >= MAX_ITEMS:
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

            try:
                metadata = request_json("https://archive.org/metadata/" + urllib.parse.quote(identifier, safe=""))
                meta = metadata.get("metadata", {})
                actual_license = clean(meta.get("licenseurl") or license_url)
                if not allowed_license(actual_license):
                    continue
                files = metadata.get("files", [])
                playable = []
                for f in files:
                    fmt = clean(f.get("format")).upper()
                    name = clean(f.get("name"))
                    size = int(f.get("size") or 0)
                    if fmt in AUDIO_FORMATS and name and 0 < size <= MAX_BYTES:
                        try:
                            seconds = float(f.get("length") or 0)
                        except (TypeError, ValueError):
                            seconds = 0
                        if MIN_SECONDS <= seconds <= MAX_SECONDS:
                            playable.append((seconds, name, size))
                if not playable:
                    continue
                seconds, filename, _ = max(playable, key=lambda x: x[0])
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
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
                if digest in seen_hashes:
                    target.unlink(missing_ok=True)
                    continue
                screening = screen_audio(target)
                if screening.get("status") != "likely_vocal_with_instrumental":
                    target.unlink(missing_ok=True)
                    print(f"Rejected IA candidate {identifier}: {screening.get('reasons', [])}")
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
                print(f"IA candidate quarantined: {target.name} ({actual_duration:.0f}s)")
                time.sleep(0.5)
            except Exception as exc:
                (DEST / f"ia_{identifier[:45]}_{Path(item_title or 'candidate').stem[:20]}.tmp").unlink(missing_ok=True)
                print(f"Skipped IA item {identifier}: {exc}")

    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Internet Archive candidates added: {added}")
    print("All candidates remain unapproved; rights and content review are still required.")

if __name__ == "__main__":
    main()
