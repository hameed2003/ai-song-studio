"""Find openly licensed song candidates on Wikimedia Commons.
Candidates are quarantined. A human must listen to and approve each track.
"""
from pathlib import Path
from html import unescape
import hashlib
import json
import re
import subprocess
import time
import urllib.parse
import urllib.request

from review_page import write_review_page

ROOT = Path(__file__).parent
DEST = ROOT / "songs" / "candidates"
MANIFEST = DEST / "candidate_manifest.json"
APPROVED_DEST = ROOT / "songs" / "human"
DECISIONS = ROOT / "songs" / "approved.json"
API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "AI-Song-Studio/1.3 (https://github.com/hameed2003/ai-song-studio; open-source music research)"
MAX_TRACKS = 40
MAX_PAGES_PER_CATEGORY = 4
MAX_BYTES = 50 * 1024 * 1024
MIN_DURATION_SECONDS = 45
MAX_DURATION_SECONDS = 900
CATEGORIES = [
    "Audio files of songs",
    "Audio files of songs in English",
    "Audio files of vocal music",
    "Audio files of male singing",
    "Audio files of female singing",
]
AUDIO_EXTENSIONS = {".ogg", ".oga", ".mp3", ".wav", ".flac", ".m4a", ".aac"}
BLOCK_TERMS = (
    "podcast", "podcaster", "voice intro", "voice sample", "spoken word",
    "interview", "speech", "radio programme", "radio program", "audiobook",
    "oral history", "conversation", "lecture", "pronunciation", "telephone",
    "voicemail", "test recording", "sound check", "announcement",
)

def plain(value):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", value or ""))).strip()

def api(params):
    last_error = None
    for attempt in range(5):
        query = urllib.parse.urlencode({
            "format": "json", "formatversion": 2, "maxlag": 5, **params
        })
        request = urllib.request.Request(
            API + "?" + query,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if "error" in payload:
                info = payload["error"].get("info", "Wikimedia API error")
                code = payload["error"].get("code", "")
                if code not in ("maxlag", "ratelimited"):
                    raise RuntimeError(info)
                last_error = RuntimeError(info)
            else:
                return payload
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in (429, 500, 502, 503, 504):
                raise
            retry_after = exc.headers.get("Retry-After")
            try:
                wait = min(180, max(15, int(retry_after))) if retry_after else 15 * (2 ** attempt)
            except (TypeError, ValueError):
                wait = 15 * (2 ** attempt)
        except Exception as exc:
            last_error = exc
            wait = 10 * (2 ** attempt)
        if attempt < 4:
            print(f"Wikimedia rate/lag response; retrying in {wait}s")
            time.sleep(wait)
    raise last_error or RuntimeError("Wikimedia API failed after retries")

def allowed_license(metadata):
    short = plain(metadata.get("LicenseShortName", {}).get("value", "")).lower()
    url = plain(metadata.get("LicenseUrl", {}).get("value", "")).lower()
    if short == "cc0" or "creativecommons.org/publicdomain/zero/" in url:
        return True
    return (
        short.startswith("cc by ")
        and "creativecommons.org/licenses/by/" in url
        and "/by-sa/" not in url
    )

def duration_seconds(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(result.stdout.strip())

def download(url, target):
    last_error = None
    for attempt in range(4):
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "audio/*,*/*;q=0.8",
                "Referer": "https://commons.wikimedia.org/",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response, target.open("wb") as output:
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
            return
        except urllib.error.HTTPError as exc:
            last_error = exc
            target.unlink(missing_ok=True)
            if exc.code != 429 and exc.code < 500:
                raise
            retry_after = exc.headers.get("Retry-After")
            try:
                wait = min(180, max(15, int(retry_after))) if retry_after else 20 * (2 ** attempt)
            except (TypeError, ValueError):
                wait = 20 * (2 ** attempt)
            if attempt == 3:
                break
            print(f"Temporary download limit; retrying in {wait}s")
            time.sleep(wait)
        except Exception:
            target.unlink(missing_ok=True)
            raise
    raise last_error or RuntimeError("Download failed after retries")

def candidate_pages(category):
    """Yield the files in a category, following the API's pagination."""
    params = {
        "action": "query",
        "generator": "categorymembers",
        "gcmtitle": "Category:" + category.replace(" ", "_"),
        "gcmtype": "file",
        "gcmnamespace": 6,
        "gcmlimit": 50,
        "prop": "imageinfo|categories",
        "cllimit": "max",
        "iiprop": "url|size|mime|extmetadata",
    }
    for _ in range(MAX_PAGES_PER_CATEGORY):
        payload = api(params)
        yield from payload.get("query", {}).get("pages", [])
        next_page = payload.get("continue", {}).get("gcmcontinue")
        if not next_page:
            return
        params = {**params, "gcmcontinue": next_page, "continue": "gcmcontinue||"}

def load_decisions():
    """Read the listener's decisions. A broken file must stop the run, not be ignored."""
    if not DECISIONS.exists():
        return {"approved": [], "rejected": []}
    data = json.loads(DECISIONS.read_text(encoding="utf-8"))
    return {"approved": data.get("approved", []), "rejected": data.get("rejected", [])}

def file_name(title, suffix, folder, number):
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(title).stem).strip("._")[:90]
    target = folder / ((stem or f"track_{number}") + suffix)
    if target.exists():
        target = folder / f"{stem}_{number}{suffix}"
    return target

def track_record(page, info, metadata, seconds, digest):
    title = page.get("title", "")
    return {
        "file": title,
        "title": plain(metadata.get("ObjectName", {}).get("value", "")) or Path(title.removeprefix("File:")).stem,
        "artist": plain(metadata.get("Artist", {}).get("value", "")) or "Artist not listed",
        "page_url": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
        "direct_url": info.get("url", ""),
        "license": plain(metadata.get("LicenseShortName", {}).get("value", "")),
        "license_url": plain(metadata.get("LicenseUrl", {}).get("value", "")),
        "duration_seconds": round(seconds, 2),
        "sha256": digest,
    }

def fetch_approved(approved):
    """Download exactly the recordings the listener approved into songs/human."""
    if not approved:
        return
    APPROVED_DEST.mkdir(parents=True, exist_ok=True)
    manifest_path = APPROVED_DEST / "license_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    for number, entry in enumerate(approved, start=1):
        title = entry["file"]
        payload = api({
            "action": "query", "titles": title,
            "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
        })
        page = (payload.get("query", {}).get("pages") or [{}])[0]
        info = (page.get("imageinfo") or [{}])[0]
        metadata = info.get("extmetadata") or {}
        if not info.get("url"):
            raise RuntimeError(f"Approved file is no longer available: {title}")
        if not allowed_license(metadata):
            raise RuntimeError(f"License of approved file is no longer CC BY/CC0: {title}")
        target = file_name(title.removeprefix("File:"), Path(title).suffix.lower(), APPROVED_DEST, number)
        download(info["url"], target)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        if digest != entry["sha256"]:
            target.unlink()
            raise RuntimeError(f"Approved file changed since you listened to it; review it again: {title}")
        manifest[target.name] = track_record(page, info, metadata, duration_seconds(target), digest)
        print(f"Approved track downloaded: {target.name}")
        time.sleep(3)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

def main():
    DEST.mkdir(parents=True, exist_ok=True)
    # Never reuse a previous candidate cache; all files here are unreviewed.
    for old in DEST.iterdir():
        if old.is_file():
            old.unlink()

    decisions = load_decisions()
    fetch_approved(decisions["approved"])

    manifest = {}
    decided = [entry["file"] for entry in decisions["approved"]] + decisions["rejected"]
    seen_titles = {title.removeprefix("File:") for title in decided}
    seen_hashes = {entry["sha256"] for entry in decisions["approved"]}
    for category in CATEGORIES:
        if len(manifest) >= MAX_TRACKS:
            break
        try:
            pages = list(candidate_pages(category))
            print(f"{category}: {len(pages)} file entries returned")
        except Exception as exc:
            print(f"Category lookup failed ({category}): {exc}")
            continue

        for page in pages:
            if len(manifest) >= MAX_TRACKS:
                break
            title = page.get("title", "").removeprefix("File:")
            if not title or title in seen_titles:
                continue
            seen_titles.add(title)

            info = (page.get("imageinfo") or [{}])[0]
            metadata = info.get("extmetadata") or {}
            categories = [
                item.get("title", "").removeprefix("Category:")
                for item in page.get("categories", [])
            ]
            searchable = " ".join([title, *categories]).lower()
            if any(term in searchable for term in BLOCK_TERMS):
                print(f"Rejected obvious speech/podcast candidate: {title}")
                continue

            url = info.get("url", "")
            mime = info.get("mime", "")
            size = info.get("size", MAX_BYTES + 1)
            suffix = Path(title).suffix.lower()
            if not url or not mime.startswith("audio/") or mime == "audio/midi":
                continue
            if suffix not in AUDIO_EXTENSIONS or size > MAX_BYTES:
                continue
            if not allowed_license(metadata):
                continue

            target = file_name(title, suffix, DEST, len(manifest) + 1)

            try:
                download(url, target)
                seconds = duration_seconds(target)
                if seconds < MIN_DURATION_SECONDS or seconds > MAX_DURATION_SECONDS:
                    target.unlink(missing_ok=True)
                    continue
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
                if digest in seen_hashes:
                    target.unlink(missing_ok=True)
                    continue
                seen_hashes.add(digest)
            except Exception as exc:
                target.unlink(missing_ok=True)
                print(f"Skipped {title}: {exc}")
                continue

            manifest[target.name] = {
                **track_record(page, info, metadata, seconds, digest),
                "categories": categories,
                "approval_status": "UNREVIEWED - DO NOT PUBLISH",
            }
            print(f"Candidate quarantined for listening review: {target.name} ({seconds:.0f}s)")
            time.sleep(3)

    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    write_review_page(DEST / "review.html", manifest, decisions)
    print(f"Unreviewed music candidates found: {len(manifest)}")
    print("Category membership is not proof of song content. Listen to every candidate before approval.")

if __name__ == "__main__":
    main()
