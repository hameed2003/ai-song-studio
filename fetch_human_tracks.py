"""Discover licensed song candidates and import only owner-approved tracks.

Search results remain quarantined in songs/candidates. A separate approval file
is required before a candidate is downloaded into songs/human and exposed to
the production playlist planner.
"""
from __future__ import annotations

from html import unescape
from pathlib import Path
from html import escape as html_escape
import hashlib
import json
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import urlparse

from audio_screening import screen_audio

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "songs" / "candidates"
MANIFEST = DEST / "candidate_manifest.json"
REVIEW_TEMPLATE = ROOT / "review_template.html"
REVIEW_PAGE = DEST / "review.html"
APPROVED_INPUT = ROOT / "approved.json"
HUMAN_DIR = ROOT / "songs" / "human"
AI_DIR = ROOT / "songs" / "ai"
APPROVED_OUTPUT = ROOT / "songs" / "approved_tracks.json"

API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = (
    "AI-Song-Studio/1.4 "
    "(https://github.com/hameed2003/ai-song-studio; open-source music research)"
)
MAX_TRACKS = 60
MAX_PER_CATEGORY = 20
MAX_PAGES = 5
MAX_BYTES = 50 * 1024 * 1024
MIN_DURATION_SECONDS = 45
MAX_DURATION_SECONDS = 900
AUDIO_EXTENSIONS = {".ogg", ".oga", ".mp3", ".wav", ".flac", ".m4a", ".aac"}

CATEGORIES = [
    "Audio files of songs",
    "Audio files of songs in English",
    "Audio files of vocal music",
    "Audio files of male singing",
    "Audio files of female singing",
]
BLOCK_TERMS = (
    "podcast", "podcaster", "voice intro", "voice sample", "spoken word",
    "interview", "speech", "radio programme", "radio program", "audiobook",
    "oral history", "conversation", "lecture", "pronunciation", "telephone",
    "voicemail", "test recording", "sound check", "announcement",
    "a cappella", "acapella", "without accompaniment", "solo voice",
)


def plain(value: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", value or ""))).strip()


def allowed_license(short_name: str, license_url: str) -> bool:
    short = plain(short_name).lower()
    url = plain(license_url).lower()
    if short == "cc0" or "creativecommons.org/publicdomain/zero/" in url:
        return True
    return (
        short.startswith("cc by ")
        and "creativecommons.org/licenses/by/" in url
        and "/by-sa/" not in url
    )


def api(params: dict) -> dict:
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
                error = payload["error"]
                code = error.get("code", "")
                info = error.get("info", "Wikimedia API error")
                if code not in ("maxlag", "ratelimited"):
                    raise RuntimeError(info)
                last_error = RuntimeError(info)
                wait = 15 * (2 ** attempt)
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


def duration_seconds(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    duration = float(result.stdout.strip())
    if duration <= 0:
        raise ValueError(f"Invalid audio duration: {path.name}")
    return duration


def download(url: str, target: Path, referer: str | None = None) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError("Audio download URL must use HTTPS")
    last_error = None
    for attempt in range(4):
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "audio/*,*/*;q=0.8",
                "Referer": referer or "https://commons.wikimedia.org/",
            },
        )
        try:
            total = 0
            with urllib.request.urlopen(request, timeout=120) as response, target.open("wb") as output:
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise ValueError(f"Audio file exceeds {MAX_BYTES} bytes")
                    output.write(chunk)
            if total == 0:
                raise ValueError("Downloaded file is empty")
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


def candidate_pages(category: str):
    cursor = {}
    for _ in range(MAX_PAGES):
        payload = api({
            **cursor,
            "action": "query",
            "generator": "categorymembers",
            "gcmtitle": "Category:" + category.replace(" ", "_"),
            "gcmtype": "file",
            "gcmnamespace": 6,
            "gcmlimit": 50,
            "prop": "imageinfo|categories",
            "cllimit": 50,
            "iiprop": "url|size|mime|extmetadata",
        })
        yield from payload.get("query", {}).get("pages", [])
        cursor = payload.get("continue") or {}
        if not cursor:
            return


def load_approved_input() -> dict:
    if not APPROVED_INPUT.exists():
        APPROVED_INPUT.write_text("{}\n", encoding="utf-8")
        return {}
    try:
        payload = json.loads(APPROVED_INPUT.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"approved.json is invalid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("approved.json must be an object keyed by candidate filename")
    return payload


def validate_approval(name: str, item: dict) -> None:
    if Path(name).name != name or name in ("", ".", ".."):
        raise ValueError("Unsafe candidate filename")
    if Path(name).suffix.lower() not in AUDIO_EXTENSIONS:
        raise ValueError("Unsupported approved audio extension")
    if item.get("approval_status") != "APPROVED BY OWNER":
        raise ValueError("Owner approval status is missing")
    for field in (
        "approved", "human_reviewed", "rights_verified",
        "commercial_use_allowed", "compilation_redistribution_allowed",
    ):
        if item.get(field) is not True:
            raise ValueError(f"Required owner confirmation is missing: {field}")
    if item.get("content_type") != "vocal_with_instrumental":
        raise ValueError("Only vocal songs with instrumental backing are accepted")

    direct_url = urlparse(str(item.get("direct_url", "")))
    page_url = urlparse(str(item.get("page_url", "")))

    # Keep source-specific URL allowlists strict while supporting reviewed ccMixter
    # recordings as well as Wikimedia Commons.
    valid_wikimedia_download = (
        direct_url.scheme == "https"
        and direct_url.hostname == "upload.wikimedia.org"
    )
    valid_ccmixter_download = (
        direct_url.scheme == "https"
        and direct_url.hostname == "ccmixter.org"
        and direct_url.path.startswith("/content/")
    )
    valid_wikimedia_page = (
        page_url.scheme == "https"
        and page_url.hostname == "commons.wikimedia.org"
    )
    valid_ccmixter_page = (
        page_url.scheme == "https"
        and page_url.hostname == "ccmixter.org"
        and page_url.path.startswith("/files/")
    )
    if not (valid_wikimedia_download or valid_ccmixter_download):
        raise ValueError("Direct audio URL is not an approved Wikimedia or ccMixter audio URL")
    if not (valid_wikimedia_page or valid_ccmixter_page):
        raise ValueError("Source page is not an approved Wikimedia Commons or ccMixter page")

    expected_hash = str(item.get("sha256", "")).lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
        raise ValueError("Missing or invalid SHA-256 from the review manifest")
    if not allowed_license(str(item.get("license", "")), str(item.get("license_url", ""))):
        raise ValueError("The recording does not have an allowed CC0/CC BY license")
    for field in ("title", "artist", "license_url"):
        if not str(item.get(field, "")).strip():
            raise ValueError(f"Missing approval metadata: {field}")


def production_approval_entries(entries: dict) -> dict:
    """Exclude content-type reference examples that were not approved as production songs."""
    if not isinstance(entries, dict):
        raise RuntimeError("approved.json must be an object keyed by candidate filename")
    return {
        name: item
        for name, item in entries.items()
        if not (
            isinstance(item, dict)
            and item.get("user_approved_example") is True
            and item.get("user_confirmed_content_type") is not True
        )
    }


def fetch_approved() -> list[dict]:
    all_entries = load_approved_input()
    entries = production_approval_entries(all_entries)
    skipped_examples = len(all_entries) - len(entries)
    if skipped_examples:
        print(f"Reference-only examples excluded from production: {skipped_examples}")
    HUMAN_DIR.mkdir(parents=True, exist_ok=True)
    AI_DIR.mkdir(parents=True, exist_ok=True)

    # Retain explicitly declared AI records, if an owner has added them separately.
    ai_records = []
    if APPROVED_OUTPUT.exists():
        try:
            old_manifest = json.loads(APPROVED_OUTPUT.read_text(encoding="utf-8"))
            ai_records = [
                record for record in old_manifest.get("tracks", [])
                if str(record.get("path", "")).startswith("songs/ai/")
            ]
        except (OSError, json.JSONDecodeError, AttributeError):
            ai_records = []

    human_records = []
    seen_hashes = set()
    for name, item in entries.items():
        if not isinstance(item, dict):
            raise RuntimeError(f"Approval entry must be an object: {name}")
        validate_approval(name, item)
        expected_hash = item["sha256"].lower()
        if expected_hash in seen_hashes:
            raise RuntimeError(f"Duplicate approved recording in approved.json: {name}")
        seen_hashes.add(expected_hash)

        target = HUMAN_DIR / name
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == expected_hash:
            print(f"Approved recording already verified: {name}")
        else:
            target.unlink(missing_ok=True)
            download(item["direct_url"], target, referer=item["page_url"])

        actual_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual_hash != expected_hash:
            target.unlink(missing_ok=True)
            raise RuntimeError(f"Approved file changed since review: {name}")

        duration = duration_seconds(target)
        if not MIN_DURATION_SECONDS <= duration <= MAX_DURATION_SECONDS:
            raise RuntimeError(f"Approved audio duration is outside limits: {name}")

        human_records.append({
            "id": expected_hash[:16],
            "path": f"songs/human/{name}",
            "title": item["title"],
            "artist": item.get("performer_confirmed", "") or "Performer not verified",
            "attributed_creator": item.get("artist", ""),
            "source_url": item["page_url"],
            "license": item["license"],
            "license_url": item["license_url"],
            "approved": True,
            "human_reviewed": item.get("human_reviewed") is True,
            "source_curated_song_category": item.get("source_curated_song_category") is True,
            "source_category": item.get("source_category", ""),
            "source_category_url": item.get("source_category_url", ""),
            "rights_verified": True,
            "commercial_use_allowed": True,
            "compilation_redistribution_allowed": True,
            "content_type": "vocal_with_instrumental",
            "user_approved_example": item.get("user_approved_example") is True,
            "user_confirmed_content_type": item.get("user_confirmed_content_type") is True,
            "human_feedback": item.get("human_feedback", ""),
            "reference_scope": item.get("reference_scope", "content_type_only"),
            "style_matching": item.get("style_matching") is True,
            "rights_reviewed": item.get("rights_reviewed") is True,
            "rights_review_basis": item.get("rights_review_basis", ""),
            "audio_screening": item.get("audio_screening", {}),
            "audio_screening_override": item.get("audio_screening_override", {}),
            "attribution_text": item.get("attribution_text", ""),
        })
        time.sleep(1)

    combined = ai_records + human_records
    APPROVED_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    APPROVED_OUTPUT.write_text(
        json.dumps({"schema_version": 1, "tracks": combined}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Approved human recordings imported: {len(human_records)}")
    print(f"Approved AI recordings retained: {len(ai_records)}")
    return human_records


def write_review_page(manifest: dict) -> None:
    if not REVIEW_TEMPLATE.exists():
        raise FileNotFoundError(f"Missing review template: {REVIEW_TEMPLATE}")
    data = json.dumps(manifest, ensure_ascii=False).replace("<", "\\u003c")
    page = REVIEW_TEMPLATE.read_text(encoding="utf-8")
    REVIEW_PAGE.write_text(page.replace("__DATA__", data), encoding="utf-8")


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    fetch_approved()

    # Candidate cache is always rebuilt; approved files live in songs/human instead.
    for old in DEST.iterdir():
        if old.is_file():
            old.unlink()

    manifest = {}
    seen_titles = set()
    seen_hashes = {
        record.get("sha256")
        for record in load_approved_input().values()
        if isinstance(record, dict)
    }

    for category in CATEGORIES:
        if len(manifest) >= MAX_TRACKS:
            break
        category_count = 0
        try:
            pages = candidate_pages(category)
            seen_in_category = 0
            for page in pages:
                if len(manifest) >= MAX_TRACKS or category_count >= MAX_PER_CATEGORY:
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
                    print(f"Rejected obvious speech/acapella candidate: {title}")
                    continue

                url = info.get("url", "")
                mime = info.get("mime", "")
                size = info.get("size", MAX_BYTES + 1)
                suffix = Path(title).suffix.lower()
                if not url or not mime.startswith("audio/") or mime == "audio/midi":
                    continue
                if suffix not in AUDIO_EXTENSIONS or size > MAX_BYTES:
                    continue
                license_name = plain(metadata.get("LicenseShortName", {}).get("value", ""))
                license_url = plain(metadata.get("LicenseUrl", {}).get("value", ""))
                if not allowed_license(license_name, license_url):
                    continue

                stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(title).stem).strip("._")[:90]
                target = DEST / ((stem or f"candidate_{len(manifest)+1}") + suffix)
                if target.exists():
                    target = DEST / f"{stem}_{len(manifest)+1}{suffix}"

                try:
                    download(url, target)
                    seconds = duration_seconds(target)
                    if seconds < MIN_DURATION_SECONDS or seconds > MAX_DURATION_SECONDS:
                        target.unlink(missing_ok=True)
                        continue
                    screening = screen_audio(target)
                    if screening.get("status") != "likely_vocal_with_instrumental":
                        target.unlink(missing_ok=True)
                        print(f"Rejected by acoustic screen: {title}: {screening.get('reasons', [])}")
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

                page_title = page.get("title", "").replace(" ", "_")
                page_url = "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(page_title)
                manifest[target.name] = {
                    "title": plain(metadata.get("ObjectName", {}).get("value", "")) or Path(title).stem,
                    "artist": "Performer not verified",
                    "attributed_creator": plain(metadata.get("Artist", {}).get("value", "")) or "Creator not listed",
                    "discovery_category": category,
                    "audio_screening": screening,
                    "page_url": page_url,
                    "direct_url": url,
                    "license": license_name,
                    "license_url": license_url,
                    "duration_seconds": round(seconds, 2),
                    "categories": categories,
                    "sha256": digest,
                    "approval_status": "UNREVIEWED - DO NOT PUBLISH",
                }
                category_count += 1
                print(f"Candidate quarantined for listening review: {target.name} ({seconds:.0f}s)")
                time.sleep(2)
            print(f"{category}: {category_count} candidates added")
        except Exception as exc:
            print(f"Category lookup failed ({category}): {exc}")
            continue

    MANIFEST.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_review_page(manifest)
    print(f"Unreviewed music candidates found: {len(manifest)}")
    print("Only candidates with YAMNet singing + instrument co-occurrence reached review. Human review and rights verification remain mandatory.")


if __name__ == "__main__":
    main()
