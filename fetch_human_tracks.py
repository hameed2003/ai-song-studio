"""Discover licensed song candidates and import only owner-approved tracks.

Search results remain quarantined in songs/candidates. A separate approval file
is required before a candidate is downloaded into songs/human and exposed to
the production playlist planner.
"""
from __future__ import annotations

from html import unescape
from pathlib import Path
import hashlib
import ipaddress
import json
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import urlparse

from discovery_history import DiscoveryHistory
from candidate_evidence import evaluate_candidate_metadata
from review_page import render as render_review
from music_packages import package_id_for
from content_preferences import has_religious_metadata, religious_metadata_matches

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "songs" / "candidates"
MANIFEST = DEST / "candidate_manifest.json"
REVIEW_TEMPLATE = ROOT / "review_template.html"
REVIEW_PAGE = DEST / "review.html"
APPROVED_INPUT = ROOT / "approved.json"
HUMAN_DIR = ROOT / "songs" / "human"
APPROVED_OUTPUT = ROOT / "songs" / "approved_tracks.json"

API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = (
    "AI-Song-Studio/1.4 "
    "(https://github.com/hameed2003/ai-song-studio; open-source music research)"
)
MAX_TRACKS = 12
MAX_PER_CATEGORY = 6
MAX_PAGES = 4
MAX_BYTES = 50 * 1024 * 1024
MIN_DURATION_SECONDS = 60
MAX_DURATION_SECONDS = 900
DISCOVERY_POLICY_VERSION = 3
AUDIO_EXTENSIONS = {".ogg", ".oga", ".mp3", ".wav", ".flac", ".m4a", ".aac"}

CATEGORIES = [
    "Audio files of songs in English",
    "Audio files of songs",
    "Audio files of vocal music",
    "Audio files of male singing",
    "Audio files of female singing",
    "Audio files of male vocalists",
    "Audio files of female vocalists",
    "Audio files of folk music",
    "Audio files of traditional music",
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


def supported_audio_mime(mime: str, suffix: str) -> bool:
    normalized = plain(mime).lower()
    extension = str(suffix or "").lower()
    return normalized != "audio/midi" and (
        normalized.startswith("audio/")
        or (
            normalized in {"application/ogg", "application/x-ogg"}
            and extension in {".ogg", ".oga"}
        )
    )


def is_public_source_host(host: str | None) -> bool:
    """Reject localhost, private/link-local IP literals and local-only hostnames."""
    value = str(host or "").strip().lower().rstrip(".")
    if not value or value in {"localhost", "localhost.localdomain"}:
        return False
    if value.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        return ipaddress.ip_address(value).is_global
    except ValueError:
        return "." in value


def allowed_license(short_name: str, license_url: str) -> bool:
    short = plain(short_name).lower()
    url = plain(license_url).lower()
    if (
        short == "cc0"
        or "creativecommons.org/publicdomain/zero/" in url
        or "creativecommons.org/publicdomain/mark/1.0/" in url
    ):
        return True
    # Commons says "CC BY 4.0"; Openverse records say "by 4.0".
    return bool(
        re.match(r"(cc )?by \d", short)
        and re.search(r"creativecommons\.org/licenses/by/\d", url)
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
        capture_output=True, text=True, check=True, timeout=20,
    )
    duration = float(result.stdout.strip())
    if duration <= 0:
        raise ValueError(f"Invalid audio duration: {path.name}")
    return duration


def screening_deferred() -> dict:
    """Do not use a model that failed all seven owner-approved positive controls."""
    return {
        "model": "YAMNet retired from automated discovery",
        "status": "not_run",
        "reason": "Positive-control calibration was 0/7; content classification is deferred to human listening.",
        "human_review_still_required": True,
    }


def allowed_download_redirect(source_url: str, redirected_url: str) -> bool:
    """Allow only HTTPS redirects within the already-validated source domain."""
    source = urlparse(source_url)
    redirected = urlparse(redirected_url)
    if source.scheme != "https" or redirected.scheme != "https":
        return False
    source_host = (source.hostname or "").lower()
    target_host = (redirected.hostname or "").lower()

    def is_ccmixter(host: str) -> bool:
        return host == "ccmixter.org" or host.endswith(".ccmixter.org")

    def is_jamendo(host: str) -> bool:
        return host == "jamendo.com" or host.endswith(".jamendo.com")

    def is_archive(host: str) -> bool:
        return host == "archive.org" or host.endswith(".archive.org")

    if source_host == "upload.wikimedia.org":
        return target_host == "upload.wikimedia.org"
    if is_ccmixter(source_host):
        return is_ccmixter(target_host)
    if is_jamendo(source_host):
        return is_jamendo(target_host)
    if is_archive(source_host):
        return is_archive(target_host)
    # Uncommon Ear candidates are admitted only when the original file and
    # credited source page share the same public hostname. Keep redirects there.
    return bool(
        source_host == target_host
        and is_public_source_host(source_host)
    )


def download(url: str, target: Path, referer: str | None = None) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError("Audio download URL must use HTTPS")
    known_source = (
        parsed.hostname == "upload.wikimedia.org"
        or parsed.hostname == "ccmixter.org"
        or (parsed.hostname and parsed.hostname.endswith(".ccmixter.org"))
        or parsed.hostname == "jamendo.com"
        or (parsed.hostname and parsed.hostname.endswith(".jamendo.com"))
        or parsed.hostname == "archive.org"
        or (parsed.hostname and parsed.hostname.endswith(".archive.org"))
    )
    referer_host = (urlparse(referer or "").hostname or "").lower()
    same_host_source = bool(
        referer_host
        and parsed.hostname
        and parsed.hostname.lower() == referer_host
        and is_public_source_host(referer_host)
    )
    if not (known_source or same_host_source):
        raise ValueError("Audio download URL host is not an approved source or same-host original")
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
                final_url = response.geturl()
                if not allowed_download_redirect(url, final_url):
                    raise ValueError("Audio redirect left the approved source domain")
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


class UnsupportedSource(ValueError):
    """The recording is hosted somewhere production cannot import from."""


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
        "rights_reviewed",
    ):
        if item.get(field) is not True:
            raise ValueError(f"Required owner confirmation is missing: {field}")
    if not str(item.get("rights_review_basis", "")).strip():
        raise ValueError("A written recording/composition rights-review basis is required")
    if item.get("content_type") != "vocal_with_instrumental":
        raise ValueError("Only vocal songs with instrumental backing are accepted")
    if item.get("english_vocals_confirmed") is not True:
        raise ValueError("English lyrics/vocals were not explicitly confirmed by listening")
    if item.get("non_religious_content_confirmed") is not True:
        raise ValueError("Non-religious content was not explicitly confirmed by listening")
    if has_religious_metadata(
        item.get("title"), item.get("lyrics"), item.get("description"),
        item.get("album"), item.get("genre"), item.get("genres"),
        item.get("music_genre"), item.get("vocal_profile"),
        item.get("discovery_tags"), item.get("source_page_tags"),
        item.get("source_category"), item.get("discovery_category"),
        item.get("categories"), item.get("archive_item_title"),
    ):
        raise ValueError("Clearly religious title/tag/category metadata is excluded")

    # Style and vocal profile must be selected by the reviewer after listening.
    # Discovery query hints are never copied into these owner-confirmed fields.
    try:
        expected_package = package_id_for(
            str(item.get("music_genre", "")),
            str(item.get("vocal_profile", "")),
        )
    except ValueError as exc:
        raise ValueError(f"Human music-package classification is required: {exc}") from exc
    if item.get("package_classification_confirmed_by_owner") is not True:
        raise ValueError("Music package classification was not explicitly confirmed by the owner")
    if str(item.get("package_id", "")).strip() != expected_package:
        raise ValueError("Package ID does not match the owner-confirmed genre and vocal profile")

    direct_url = urlparse(str(item.get("direct_url", "")))
    page_url = urlparse(str(item.get("page_url", "")))

    # Keep source-specific URL allowlists strict for every supported adapter.
    valid_wikimedia_download = (
        direct_url.scheme == "https"
        and direct_url.hostname == "upload.wikimedia.org"
    )
    valid_ccmixter_download = (
        direct_url.scheme == "https"
        and direct_url.hostname == "ccmixter.org"
        and direct_url.path.startswith("/content/")
    )
    valid_jamendo_download = (
        direct_url.scheme == "https"
        and direct_url.hostname is not None
        and (direct_url.hostname == "jamendo.com" or direct_url.hostname.endswith(".jamendo.com"))
        and direct_url.path.startswith("/download/track/")
    )
    valid_archive_download = (
        direct_url.scheme == "https"
        and bool(direct_url.hostname)
        and (direct_url.hostname == "archive.org" or direct_url.hostname.endswith(".archive.org"))
        and direct_url.path.startswith("/download/")
    )
    valid_uncommon_ear_download = (
        str(item.get("discovery_source", "")).strip().casefold() == "uncommon ear"
        and direct_url.scheme == "https"
        and bool(direct_url.hostname)
        and direct_url.hostname == page_url.hostname
        and is_public_source_host(page_url.hostname)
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
    valid_jamendo_page = (
        page_url.scheme == "https"
        and page_url.hostname == "www.jamendo.com"
        and page_url.path.startswith("/track/")
    )
    valid_archive_page = (
        page_url.scheme == "https"
        and bool(page_url.hostname)
        and (page_url.hostname == "archive.org" or page_url.hostname.endswith(".archive.org"))
        and page_url.path.startswith("/details/")
    )
    valid_uncommon_ear_page = (
        str(item.get("discovery_source", "")).strip().casefold() == "uncommon ear"
        and direct_url.scheme == "https"
        and page_url.scheme == "https"
        and bool(page_url.hostname)
        and direct_url.hostname == page_url.hostname
        and is_public_source_host(page_url.hostname)
    )
    if not (valid_wikimedia_download or valid_ccmixter_download or valid_jamendo_download or valid_archive_download or valid_uncommon_ear_download):
        raise UnsupportedSource("Direct audio URL is not an approved source URL")
    if not (valid_wikimedia_page or valid_ccmixter_page or valid_jamendo_page or valid_archive_page or valid_uncommon_ear_page):
        raise UnsupportedSource("Source page is not an approved source page")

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
    """Import each valid owner approval independently; one stale row cannot block the rest.

    The approval file itself must remain valid JSON, but candidate-level failures
    (missing English confirmation, unsupported source, network error, bad hash or
    invalid duration) are logged and skipped. Nothing here edits approved.json.
    """
    all_entries = load_approved_input()
    entries = production_approval_entries(all_entries)
    skipped_examples = len(all_entries) - len(entries)
    if skipped_examples:
        print(f"Reference-only examples excluded from production: {skipped_examples}")
    HUMAN_DIR.mkdir(parents=True, exist_ok=True)

    human_records = []
    seen_hashes = set()
    for name, item in entries.items():
        if not isinstance(item, dict):
            print(f"WARNING: skipped {name}: approval entry must be an object", flush=True)
            continue
        try:
            validate_approval(name, item)
        except (UnsupportedSource, ValueError) as exc:
            print(f"WARNING: skipped {name}: {exc}", flush=True)
            continue

        expected_hash = item["sha256"].lower()
        if expected_hash in seen_hashes:
            print(f"WARNING: skipped duplicate approved recording: {name}", flush=True)
            continue

        target = HUMAN_DIR / name
        downloaded = False
        try:
            if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == expected_hash:
                print(f"Approved recording already verified: {name}")
            else:
                target.unlink(missing_ok=True)
                download(item["direct_url"], target, referer=item["page_url"])
                downloaded = True

            actual_hash = hashlib.sha256(target.read_bytes()).hexdigest()
            if actual_hash != expected_hash:
                raise ValueError("Downloaded audio SHA-256 differs from the reviewed file")

            duration = duration_seconds(target)
            if not MIN_DURATION_SECONDS <= duration <= MAX_DURATION_SECONDS:
                raise ValueError(
                    f"Approved audio duration {duration:.1f}s is outside "
                    f"{MIN_DURATION_SECONDS}-{MAX_DURATION_SECONDS}s"
                )
        except Exception as exc:
            if downloaded:
                target.unlink(missing_ok=True)
            print(
                f"WARNING: could not import {name}; continuing with the other approvals: "
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )
            continue

        human_records.append({
            "id": expected_hash[:16],
            "path": f"songs/human/{name}",
            "title": item["title"],
            "artist": item.get("performer_confirmed", "") or item.get("artist", "") or "Performer not verified",
            "attributed_creator": item.get("artist", ""),
            "source_url": item["page_url"],
            "license": item["license"],
            "license_url": item["license_url"],
            "approved": True,
            "human_reviewed": item.get("human_reviewed") is True,
            "english_vocals_confirmed": item.get("english_vocals_confirmed") is True,
            "non_religious_content_confirmed": item.get("non_religious_content_confirmed") is True,
            "source_curated_song_category": item.get("source_curated_song_category") is True,
            "source_category": item.get("source_category", ""),
            "source_category_url": item.get("source_category_url", ""),
            "rights_verified": item.get("rights_verified") is True,
            "commercial_use_allowed": item.get("commercial_use_allowed") is True,
            "compilation_redistribution_allowed": item.get("compilation_redistribution_allowed") is True,
            "rights_reviewed": item.get("rights_reviewed") is True,
            "rights_review_basis": item.get("rights_review_basis", ""),
            "content_type": "vocal_with_instrumental",
            "music_genre": item["music_genre"],
            "vocal_profile": item["vocal_profile"],
            "package_id": item["package_id"],
            "package_classification_confirmed_by_owner": True,
            "user_approved_example": item.get("user_approved_example") is True,
            "user_confirmed_content_type": item.get("user_confirmed_content_type") is True,
            "human_feedback": item.get("human_feedback", ""),
            "reference_scope": item.get("reference_scope", "content_type_only"),
            "style_matching": item.get("style_matching") is True,
            "audio_screening": item.get("audio_screening", {}),
            "audio_screening_override": item.get("audio_screening_override", {}),
            "attribution_text": item.get("attribution_text", ""),
        })
        seen_hashes.add(expected_hash)
        time.sleep(1)

    APPROVED_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    APPROVED_OUTPUT.write_text(
        json.dumps({"schema_version": 1, "tracks": human_records}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"Owner-approved recordings imported for production: {len(human_records)} "
        f"of {len(entries)} eligible approval entries.",
        flush=True,
    )
    return human_records


def write_review_page(manifest: dict) -> None:
    if not REVIEW_TEMPLATE.exists():
        raise FileNotFoundError(f"Missing review template: {REVIEW_TEMPLATE}")
    render_review(manifest, REVIEW_TEMPLATE, REVIEW_PAGE, APPROVED_INPUT)


def load_candidate_manifest() -> dict:
    """Load the shared candidate queue without removing entries from other sources."""
    if not MANIFEST.exists():
        return {}
    try:
        value = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Candidate manifest is unreadable; refusing to overwrite it: {exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError("Candidate manifest must be an object; refusing to overwrite it")
    return value


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)

    # Discovery must be independent from production imports. Older owner approvals
    # may need a listening-field update; that must never block new Commons searches.
    manifest = load_candidate_manifest()
    history = DiscoveryHistory(ROOT / "discovery_history.json")
    seeded = history.seed_approved_manifest(APPROVED_INPUT)
    if seeded:
        print(f"Seeded {seeded} owner-approved recordings into discovery history.", flush=True)
    history.save()

    seen_titles = set()
    seen_hashes = {
        str(item.get("sha256", "")).lower()
        for item in manifest.values() if isinstance(item, dict)
    }
    seen_hashes.update(
        str(item.get("sha256", "")).lower()
        for item in load_approved_input().values() if isinstance(item, dict)
    )
    added = 0
    checks = 0
    started = time.monotonic()
    deadline = started + 9 * 60

    def remember(page_id, title, creator, page_url, media_url, category, status, reason, sha256=""):
        history.remember(
            "wikimedia_commons", page_id, title=title, creator=creator,
            page_url=page_url, media_url=media_url, sha256=sha256,
            query=category, status=status, reason=reason,
            policy_version=DISCOVERY_POLICY_VERSION,
        )
        history.save()

    print(
        "Wikimedia Commons discovery started. Shared candidate files are preserved; "
        "Automated vocal classification is disabled; every candidate requires human listening.",
        flush=True,
    )

    for category in CATEGORIES:
        if added >= MAX_TRACKS or time.monotonic() >= deadline:
            break
        category_count = 0
        try:
            for page in candidate_pages(category):
                if added >= MAX_TRACKS or category_count >= MAX_PER_CATEGORY or time.monotonic() >= deadline:
                    break

                raw_title = str(page.get("title") or "")
                title = raw_title.removeprefix("File:")
                if not title or title in seen_titles:
                    continue
                seen_titles.add(title)
                page_id = str(page.get("pageid") or raw_title).strip()

                info = (page.get("imageinfo") or [{}])[0]
                metadata = info.get("extmetadata") or {}
                categories = [
                    item.get("title", "").removeprefix("Category:")
                    for item in page.get("categories", []) if isinstance(item, dict)
                ]
                creator = plain(metadata.get("Artist", {}).get("value", "")) or "Creator not listed"
                page_url = "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(
                    raw_title.replace(" ", "_"), safe=":/"
                )
                media_url = str(info.get("url") or "").strip()

                known = history.find_match(
                    "wikimedia_commons", page_id, title=title, creator=creator,
                    page_url=page_url, media_url=media_url,
                    policy_version=DISCOVERY_POLICY_VERSION,
                )
                if known:
                    continue

                checks += 1
                remember(
                    page_id, title, creator, page_url, media_url, category,
                    "processing", "Commons file indexed; metadata, license and audio checked next",
                )

                religious_terms = religious_metadata_matches(
                    title, categories,
                    metadata.get("ImageDescription", {}).get("value", ""),
                    metadata.get("ObjectName", {}).get("value", ""),
                    metadata.get("Genre", {}).get("value", ""),
                    metadata.get("Album", {}).get("value", ""),
                )
                if religious_terms:
                    remember(
                        page_id, title, creator, page_url, media_url, category,
                        "rejected", "Clearly religious metadata excluded: " + ", ".join(religious_terms),
                    )
                    continue

                searchable = " ".join([title, *categories]).casefold()
                if any(term in searchable for term in BLOCK_TERMS):
                    remember(
                        page_id, title, creator, page_url, media_url, category,
                        "rejected", "Title/category indicates speech, a cappella or isolated voice",
                    )
                    continue

                mime = str(info.get("mime") or "").lower()
                try:
                    size = int(info.get("size") or 0)
                except (TypeError, ValueError):
                    size = 0
                suffix = Path(title).suffix.lower()

                if not media_url.startswith("https://upload.wikimedia.org/"):
                    remember(page_id, title, creator, page_url, media_url, category,
                             "rejected", "Missing or non-HTTPS Wikimedia upload URL")
                    continue
                if not supported_audio_mime(mime, suffix):
                    remember(page_id, title, creator, page_url, media_url, category,
                             "rejected", f"Unsupported media MIME type: {mime or 'missing'}")
                    continue
                if suffix not in AUDIO_EXTENSIONS:
                    remember(page_id, title, creator, page_url, media_url, category,
                             "rejected", f"Unsupported audio extension: {suffix or 'missing'}")
                    continue
                if size <= 0 or size > MAX_BYTES:
                    remember(page_id, title, creator, page_url, media_url, category,
                             "rejected", f"Missing or excessive source file size: {size}")
                    continue

                license_name = plain(metadata.get("LicenseShortName", {}).get("value", ""))
                license_url = plain(metadata.get("LicenseUrl", {}).get("value", ""))
                if not allowed_license(license_name, license_url):
                    remember(page_id, title, creator, page_url, media_url, category,
                             "rejected", f"License is not an allowed CC BY/CC0 variant: {license_url or 'missing'}")
                    continue

                safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(title).stem).strip("._")[:70]
                target = DEST / f"wikimedia_{page_id}_{safe_stem or 'song'}{suffix}"
                if target.exists():
                    remember(page_id, title, creator, page_url, media_url, category,
                             "retryable", "Target filename already exists but is not tracked in the shared manifest")
                    continue

                try:
                    download(media_url, target, referer=page_url)
                    seconds = duration_seconds(target)
                    if not MIN_DURATION_SECONDS <= seconds <= MAX_DURATION_SECONDS:
                        target.unlink(missing_ok=True)
                        remember(
                            page_id, title, creator, page_url, media_url, category,
                            "rejected", f"Downloaded duration outside {MIN_DURATION_SECONDS}-{MAX_DURATION_SECONDS}s: {seconds:.1f}s",
                        )
                        continue

                    digest = hashlib.sha256(target.read_bytes()).hexdigest()
                    duplicate = history.find_match(sha256=digest)
                    if duplicate or digest in seen_hashes:
                        target.unlink(missing_ok=True)
                        history.remember(
                            "wikimedia_commons", page_id, title=title, creator=creator,
                            page_url=page_url, media_url=media_url, sha256=digest,
                            query=category, status="duplicate",
                            reason=f"Audio hash already exists in discovery history ({duplicate or 'shared manifest'})",
                            duplicate_of=duplicate or "shared_manifest",
                            policy_version=DISCOVERY_POLICY_VERSION,
                        )
                        history.save()
                        continue

                    try:
                        screening = screening_deferred()
                    except Exception as exc:
                        screening = {
                            "model": "Google YAMNet / AudioSet",
                            "status": "screening_error",
                            "error": f"{type(exc).__name__}: {exc}",
                            "human_review_still_required": True,
                        }

                except (urllib.error.URLError, TimeoutError, OSError, subprocess.TimeoutExpired) as exc:
                    target.unlink(missing_ok=True)
                    remember(
                        page_id, title, creator, page_url, media_url, category,
                        "retryable", f"Temporary download/processing failure: {type(exc).__name__}: {exc}",
                    )
                    print(f"Retryable Wikimedia failure for {title}: {exc}", flush=True)
                    continue
                except Exception as exc:
                    target.unlink(missing_ok=True)
                    remember(
                        page_id, title, creator, page_url, media_url, category,
                        "rejected", f"Audio processing failed: {type(exc).__name__}: {exc}",
                    )
                    print(f"Rejected Wikimedia file {title}: {type(exc).__name__}: {exc}", flush=True)
                    continue

                display_title = plain(metadata.get("ObjectName", {}).get("value", "")) or Path(title).stem
                candidate = {
                    "title": display_title,
                    "artist": "Performer not verified",
                    "performer_verified": False,
                    "attributed_creator": creator,
                    "discovery_source": "Wikimedia Commons",
                    "discovery_query": category,
                    "discovery_category": category,
                    "audio_screening": screening,
                    "screening_role": "triage_only_not_an_approval_decision",
                    "human_listening_required": True,
                    "page_url": page_url,
                    "direct_url": media_url,
                    "license": license_name,
                    "license_url": license_url,
                    "duration_seconds": round(seconds, 2),
                    "categories": categories,
                    "sha256": digest,
                    "approval_status": "UNREVIEWED - DO NOT PUBLISH",
                }
                candidate["metadata_evidence"] = evaluate_candidate_metadata(candidate)
                manifest[target.name] = candidate
                # Persist now so a timeout cannot orphan an already-ledgered file.
                temporary_manifest = MANIFEST.with_suffix(MANIFEST.suffix + ".tmp")
                temporary_manifest.write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
                temporary_manifest.replace(MANIFEST)
                seen_hashes.add(digest)
                remember(
                    page_id, display_title, creator, page_url, media_url, category,
                    "candidate", "Downloaded and quarantined; listening and rights review required",
                    sha256=digest,
                )
                category_count += 1
                added += 1
                print(
                    f"Quarantined Wikimedia candidate {added}/{MAX_TRACKS}: "
                    f"{display_title} ({seconds:.0f}s; audio-check={screening.get('status')}).",
                    flush=True,
                )
                time.sleep(1)

            print(f"{category}: {category_count} new candidates added", flush=True)
        except Exception as exc:
            print(f"Wikimedia category route failed ({category}): {type(exc).__name__}: {exc}", flush=True)
            continue

    MANIFEST.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    write_review_page(manifest)
    history.save()
    print(
        f"Wikimedia discovery finished: {added} candidates quarantined from {checks} "
        f"new page checks; shared manifest now has {len(manifest)} items and persistent "
        f"history stores {len(history.records)} source records.",
        flush=True,
    )
    print("YAMNet was disabled after 0/7 positive controls passed; listening and rights review remain mandatory.", flush=True)


if __name__ == "__main__":
    main()
