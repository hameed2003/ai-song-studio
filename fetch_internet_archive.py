"""Bounded Internet Archive discovery for music with singing and backing instruments.

Internet Archive search results are never publication approvals. Every accepted
recording is downloaded to quarantine for listening and rights review. YAMNet is
triage metadata only; a negative or failed model result never deletes a file.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from discovery_history import DiscoveryHistory
from license_labels import canonical_license_name, normalize_license_url
from music_packages import GENRES, VOCAL_PROFILES, search_routes as music_package_search_routes
from content_preferences import has_religious_metadata

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "songs" / "candidates"
MANIFEST = DEST / "candidate_manifest.json"
USER_AGENT = "AI-Song-Studio/2.0 (https://github.com/hameed2003/ai-song-studio)"
POLICY_VERSION = 2
MAX_NEW_CANDIDATES = 24
MAX_ITEMS = 60
MAX_FILES_PER_ITEM = 5
MAX_ATTEMPTS = 45
MAX_BYTES = 50 * 1024 * 1024
MIN_SECONDS = 60
MAX_SECONDS = 900
RUN_BUDGET_SECONDS = 8 * 60
SEARCH_TIMEOUT = 18
METADATA_TIMEOUT = 25
DOWNLOAD_TIMEOUT = 40
SCREEN_TIMEOUT_SECONDS = 55
AUDIO_EXTENSIONS = {".mp3", ".ogg", ".oga", ".flac", ".wav", ".m4a", ".aac"}
AUDIO_FORMATS = {
    "VBR MP3", "MP3", "OGG", "OGG VORBIS", "FLAC", "WAVE", "WAV",
    "MPEG AUDIO", "M4A", "AAC", "AUDIO",
}
FORMAT_RANK = {
    ".mp3": 0, ".flac": 1, ".ogg": 2, ".oga": 3,
    ".wav": 4, ".m4a": 5, ".aac": 6,
}

LICENSE_URLS = {
    f"https://creativecommons.org/licenses/by/{version}/"
    for version in ("2.0", "2.5", "3.0", "4.0")
} | {
    "https://creativecommons.org/publicdomain/zero/1.0/",
    "https://creativecommons.org/publicdomain/mark/1.0/",
}

LICENSE_QUERY = "(" + " OR ".join(
    f'licenseurl:"{url}" OR licenseurl:"{url[:-1]}"'
    for url in sorted(LICENSE_URLS)
) + ")"

# IA hosts many user-uploaded playlists, speeches and third-party music mirrors.
# Exclude obvious non-song classes at query level, then validate title/creator/file locally.
ARCHIVE_QUERY_EXCLUSIONS = (
    'NOT title:discourse NOT title:lecture NOT title:sermon '
    'NOT title:pravachan NOT title:osho NOT title:rajneesh '
    'NOT creator:rajneesh NOT title:mashup NOT title:karaoke '
    'NOT title:playlist NOT title:audiobook'
)

def _archive_field_query(terms: list[str]) -> str:
    """Search title/subject fields with quoted phrases, not loose single tokens."""
    unique = list(dict.fromkeys(str(term).strip() for term in terms if str(term).strip()))
    if not unique:
        raise ValueError("Archive package query needs at least one search term")
    return "(" + " OR ".join(
        f'title:"{term}" OR subject:"{term}"' for term in unique
    ) + ")"


PACKAGE_SEARCH_ROUTES = music_package_search_routes()
SEARCH_ROUTES = []
for _route in PACKAGE_SEARCH_ROUTES:
    _genre_terms = GENRES[_route["genre"]]["archive_terms"]
    _vocal_terms = VOCAL_PROFILES[_route["vocal_profile"]]["archive_terms"]
    SEARCH_ROUTES.append({
        **_route,
        "query": (
            f"mediatype:audio AND {LICENSE_QUERY} AND "
            f"{_archive_field_query(_vocal_terms)} AND "
            f"{_archive_field_query(_genre_terms)} AND {ARCHIVE_QUERY_EXCLUSIONS}"
        ),
    })
SEARCHES = [route["query"] for route in SEARCH_ROUTES]


ARCHIVE_BLOCKED_TERMS = {
    "discourse", "discourses", "lecture", "lectures", "sermon", "sermons",
    "pravachan", "audiobook", "audio book", "podcast", "talk show",
    "mashup", "cover", "karaoke", "lyrics", "lyric video", "playlist",
    "rocknmob", "youtube", "official topic", "topic channel",
}
ARCHIVE_BLOCKED_CREATORS = {"osho", "rajneesh", "bhagwan rajneesh"}


def has_blocked_archive_metadata(*values) -> bool:
    text = " ".join(clean(value) for value in values if value is not None).casefold()
    if not text:
        return False
    if has_religious_metadata(*values):
        return True
    if any(term in ARCHIVE_BLOCKED_CREATORS for term in (clean(v).casefold() for v in values if v is not None)):
        return True
    for term in ARCHIVE_BLOCKED_TERMS:
        if re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text):
            return True
    return False


def clean(value) -> str:
    if isinstance(value, list):
        value = "; ".join(str(x) for x in value)
    return re.sub(r"\s+", " ", str(value or "")).strip()


def allowed_license(url: str) -> bool:
    value = clean(url).lower().rstrip("/")
    if value.startswith("http://"):
        value = "https://" + value[len("http://"):]
    return value in {item.rstrip("/") for item in LICENSE_URLS}


ARCHIVE_MIN_REQUEST_INTERVAL = 0.8
_LAST_ARCHIVE_REQUEST_AT = 0.0


def pace_archive_request() -> None:
    global _LAST_ARCHIVE_REQUEST_AT
    if _LAST_ARCHIVE_REQUEST_AT:
        wait = ARCHIVE_MIN_REQUEST_INTERVAL - (time.monotonic() - _LAST_ARCHIVE_REQUEST_AT)
        if wait > 0:
            time.sleep(wait)
    _LAST_ARCHIVE_REQUEST_AT = time.monotonic()


def request_json(url: str, timeout: int) -> dict:
    pace_archive_request()
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Internet Archive API URL must use HTTPS")
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        final = urlparse(response.geturl())
        if final.scheme != "https" or not (final.hostname == "archive.org" or final.hostname.endswith(".archive.org")):
            raise ValueError("Unexpected API redirect host")
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Unexpected Internet Archive JSON response")
    return payload


def parse_duration(value) -> float:
    """Accept seconds or common M:SS / H:MM:SS metadata representations."""
    if value is None or value == "":
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    parts = str(value).strip().split(":")
    if not 2 <= len(parts) <= 3:
        return 0.0
    try:
        nums = [float(part) for part in parts]
    except ValueError:
        return 0.0
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    return nums[0] * 3600 + nums[1] * 60 + nums[2]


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
        raise ValueError("Invalid or empty audio duration")
    return seconds


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def screening_deferred() -> dict:
    """Do not use a model that failed all seven owner-approved positive controls."""
    return {
        "model": "YAMNet retired from automated discovery",
        "status": "not_run",
        "reason": "Positive-control calibration was 0/7; content classification is deferred to human listening.",
        "human_review_still_required": True,
    }


def safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", Path(value).name).strip("._")[:100] or "recording.mp3"


def download_url(identifier: str, filename: str) -> str:
    encoded_id = urllib.parse.quote(identifier, safe="")
    encoded_file = urllib.parse.quote(filename, safe="/")
    return f"https://archive.org/download/{encoded_id}/{encoded_file}"


def download(url: str, target: Path) -> None:
    pace_archive_request()
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"archive.org", "ia800.us.archive.org", "ia801.us.archive.org", "ia802.us.archive.org", "ia803.us.archive.org"} and not (parsed.hostname or "").endswith(".archive.org"):
        raise ValueError("Audio URL is not a trusted HTTPS Internet Archive host")
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "audio/*,*/*;q=0.5"}
    )
    total = 0
    with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response, target.open("wb") as output:
        final = urlparse(response.geturl())
        if final.scheme != "https" or not ((final.hostname or "").endswith(".archive.org") or final.hostname == "archive.org"):
            raise ValueError("Unexpected audio download redirect host")
        while True:
            chunk = response.read(256 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_BYTES:
                raise ValueError(f"Audio exceeds {MAX_BYTES} byte limit")
            output.write(chunk)
    if total == 0:
        raise ValueError("Downloaded audio file is empty")


def _track_group(name: str) -> str:
    stem = Path(name).stem.casefold()
    stem = re.sub(r"(?i)(?:[_ .-](?:vbr|64|96|128|160|192|224|256|320)k?bps?)$", "", stem)
    return re.sub(r"\s+", " ", stem)


def eligible_audio_files(files: list[dict]) -> list[dict]:
    """Choose one best encoding per track name, not multiple copies of one song."""
    grouped: dict[str, dict] = {}
    for item in files:
        if not isinstance(item, dict) or item.get("private") is True:
            continue
        name = clean(item.get("name"))
        if not name:
            continue
        extension = Path(name).suffix.lower()
        fmt = clean(item.get("format")).upper()
        if extension not in AUDIO_EXTENSIONS or (fmt and fmt not in AUDIO_FORMATS and "MP3" not in fmt):
            continue
        try:
            size = int(item.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        if size < 0 or size > MAX_BYTES:
            continue
        seconds = parse_duration(item.get("length"))
        if seconds and not MIN_SECONDS <= seconds <= MAX_SECONDS:
            continue
        group = _track_group(name)
        candidate = dict(item)
        candidate["name"] = name
        candidate["duration_seconds"] = seconds
        candidate["extension"] = extension
        previous = grouped.get(group)
        rank = FORMAT_RANK[extension]
        if previous is None or rank < FORMAT_RANK[previous["extension"]]:
            grouped[group] = candidate
    return sorted(
        grouped.values(),
        key=lambda item: (
            item["duration_seconds"] <= 0,
            -item["duration_seconds"],
            FORMAT_RANK[item["extension"]],
            item["name"].casefold(),
        ),
    )


def load_manifest() -> dict:
    if not MANIFEST.exists():
        return {}
    try:
        value = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Candidate manifest is unreadable; refusing to overwrite it: {exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError("Candidate manifest must be an object; refusing to overwrite it")
    return value


def save_manifest(manifest: dict) -> None:
    """Atomically merge and persist this source's candidates in the shared review manifest."""
    if not isinstance(manifest, dict):
        raise ValueError("Candidate manifest must be a JSON object")
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    temporary = MANIFEST.with_suffix(MANIFEST.suffix + ".tmp")
    temporary.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(MANIFEST)


def search_page(query: str, page: int) -> list[dict]:
    params = urllib.parse.urlencode({
        "q": query,
        "fl[]": ["identifier", "title", "creator", "licenseurl"],
        "rows": 30,
        "page": page,
        "sort[]": "downloads desc",
        "output": "json",
    }, doseq=True)
    payload = request_json("https://archive.org/advancedsearch.php?" + params, SEARCH_TIMEOUT)
    response = payload.get("response") or {}
    docs = response.get("docs") or []
    return [doc for doc in docs if isinstance(doc, dict)]


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()
    history = DiscoveryHistory(ROOT / "discovery_history.json")
    seeded = history.seed_approved_manifest(ROOT / "approved.json")
    if seeded:
        print(f"Seeded {seeded} approved recordings into persistent discovery history.", flush=True)
    history.save()

    started = time.monotonic()
    deadline = started + RUN_BUDGET_SECONDS
    item_checks = 0
    file_checks = 0
    added = 0
    counts = {
        "duplicate_items": 0, "bad_license": 0, "no_audio": 0,
        "download_failures": 0, "rejected_metadata": 0, "retryable_items": 0,
    }
    seen_in_run: set[str] = set()
    print(
        "Internet Archive package-lane discovery started: persistent history, cross-source "
        "deduplication, bounded download and human-listening-only review.",
        flush=True,
    )

    stop = False
    for query_index, route in enumerate(SEARCH_ROUTES, start=1):
        query = route["query"]
        added_for_route = 0
        if stop or added >= MAX_NEW_CANDIDATES or item_checks >= MAX_ITEMS or time.monotonic() >= deadline:
            break
        for page in (1, 2):
            if added >= MAX_NEW_CANDIDATES or item_checks >= MAX_ITEMS or added_for_route >= 1 or time.monotonic() >= deadline:
                break
            try:
                docs = search_page(query, page)
                print(
                    f"Internet Archive route {query_index}/{len(SEARCHES)} page {page}: "
                    f"{len(docs)} indexed items.",
                    flush=True,
                )
            except Exception as exc:
                print(f"Internet Archive search failed: {type(exc).__name__}: {exc}", flush=True)
                continue
            if not docs:
                break

            for doc in docs:
                if added >= MAX_NEW_CANDIDATES or item_checks >= MAX_ITEMS or added_for_route >= 1 or time.monotonic() >= deadline:
                    break
                identifier = clean(doc.get("identifier"))
                if not identifier or identifier in seen_in_run:
                    continue
                seen_in_run.add(identifier)

                matched = history.find_match(
                    "internet_archive", identifier, policy_version=POLICY_VERSION
                )
                if matched:
                    counts["duplicate_items"] += 1
                    continue

                item_checks += 1
                history.remember(
                    "internet_archive", identifier,
                    query=f"route={query_index}:page={page}",
                    status="processing",
                    reason="Archive item indexed; metadata and eligible audio files not yet reviewed",
                    policy_version=POLICY_VERSION,
                )

                doc_license = clean(doc.get("licenseurl"))
                if not allowed_license(doc_license):
                    counts["bad_license"] += 1
                    history.remember(
                        "internet_archive", identifier, status="rejected",
                        reason="Search result did not expose an allowed CC BY/CC0/PDM license URL",
                        policy_version=POLICY_VERSION,
                    )
                    continue

                retry_item = False
                try:
                    metadata_url = "https://archive.org/metadata/" + urllib.parse.quote(identifier, safe="")
                    metadata_payload = request_json(metadata_url, METADATA_TIMEOUT)
                    meta = metadata_payload.get("metadata") or {}
                    actual_license = clean(meta.get("licenseurl") or doc_license)
                    if not allowed_license(actual_license):
                        counts["bad_license"] += 1
                        history.remember(
                            "internet_archive", identifier, status="rejected",
                            reason="Item metadata did not confirm an allowed CC BY/CC0/PDM license",
                            policy_version=POLICY_VERSION,
                        )
                        continue

                    subjects = meta.get("subject") or []
                    if has_blocked_archive_metadata(
                        meta.get("title"), meta.get("creator"), subjects,
                    ):
                        counts["rejected_metadata"] += 1
                        history.remember(
                            "internet_archive", identifier, status="rejected",
                            reason="Item title/creator/subjects identify speech, covers, lyrics or a known third-party mirror",
                            policy_version=POLICY_VERSION,
                        )
                        continue

                    canonical_license_url = normalize_license_url(actual_license)
                    license_name = canonical_license_name(canonical_license_url)
                    if not license_name:
                        counts["bad_license"] += 1
                        history.remember(
                            "internet_archive", identifier, status="rejected",
                            reason="Creative Commons licence URL could not be normalized to a supported name",
                            policy_version=POLICY_VERSION,
                        )
                        continue

                    audio_files = eligible_audio_files(metadata_payload.get("files") or [])
                    if not audio_files:
                        counts["no_audio"] += 1
                        history.remember(
                            "internet_archive", identifier, status="rejected",
                            reason="No complete supported audio track in the duration and size limits",
                            policy_version=POLICY_VERSION,
                        )
                        continue

                    page_url = "https://archive.org/details/" + urllib.parse.quote(identifier, safe="")
                    item_title = clean(meta.get("title") or doc.get("title")) or identifier
                    creators = meta.get("creator") or doc.get("creator") or []
                    creator = clean(creators) or "Creator not listed"
                    for audio in audio_files[:MAX_FILES_PER_ITEM]:
                        if added >= MAX_NEW_CANDIDATES or file_checks >= MAX_ATTEMPTS or time.monotonic() >= deadline:
                            break
                        filename = audio["name"]
                        if has_blocked_archive_metadata(
                            item_title, creator, audio.get("title"), filename,
                        ):
                            history.remember(
                                "internet_archive", identifier + "::" + filename,
                                title=clean(audio.get("title")) or Path(filename).stem,
                                creator=creator, status="rejected",
                                reason="Audio filename/title identifies a cover, mashup, lyrics video or non-song recording",
                                policy_version=POLICY_VERSION,
                            )
                            continue
                        source_id = identifier + "::" + filename
                        known = history.find_match(
                            "internet_archive", source_id,
                            media_url=download_url(identifier, filename),
                            policy_version=POLICY_VERSION,
                        )
                        if known:
                            counts["duplicate_items"] += 1
                            continue

                        file_checks += 1
                        direct_url = download_url(identifier, filename)
                        target = DEST / (
                            "ia_" + safe_name(identifier)[:45] + "_" + safe_name(filename)
                        )
                        if target.exists():
                            counts["duplicate_items"] += 1
                            continue
                        try:
                            download(direct_url, target)
                            actual_seconds = duration_seconds(target)
                            if not MIN_SECONDS <= actual_seconds <= MAX_SECONDS:
                                raise ValueError(
                                    f"Downloaded duration {actual_seconds:.1f}s outside "
                                    f"{MIN_SECONDS}-{MAX_SECONDS}s"
                                )
                            digest = sha256_file(target)
                            duplicate = history.find_match(
                                "internet_archive", source_id,
                                sha256=digest, media_url=direct_url,
                                policy_version=POLICY_VERSION,
                            )
                            if duplicate:
                                target.unlink(missing_ok=True)
                                history.remember(
                                    "internet_archive", source_id,
                                    title=item_title, creator=creator, page_url=page_url,
                                    media_url=direct_url, sha256=digest,
                                    status="duplicate",
                                    reason=f"Audio hash or stable source URL already exists as {duplicate}",
                                    policy_version=POLICY_VERSION,
                                )
                                counts["duplicate_items"] += 1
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

                            track_title = clean(audio.get("title") or Path(filename).stem)
                            manifest[target.name] = {
                                "title": track_title,
                                "artist": "Performer not verified",
                                "attributed_creator": creator,
                                "archive_item_title": item_title,
                                "discovery_source": "Internet Archive",
                                "discovery_query": f"route={query_index}:page={page}",
                                "discovery_lane_hint": {
                                    key: route.get(key) for key in (
                                        "package_id", "genre", "vocal_profile",
                                        "keyword_expansion",
                                    )
                                } | {"classification_confirmed": False},
                                "archive_identifier": identifier,
                                "archive_file": filename,
                                "page_url": page_url,
                                "direct_url": direct_url,
                                "license": license_name,
                                "license_url": canonical_license_url,
                                "duration_seconds": round(actual_seconds, 2),
                                "sha256": digest,
                                "audio_screening": screening,
                                "screening_role": "triage_only_not_an_approval_decision",
                                "human_listening_required": True,
                                "approval_status": "UNREVIEWED - DO NOT PUBLISH",
                            }
                            # Checkpoint after every successful download so a later
                            # timeout cannot orphan the audio or lose its manifest row.
                            save_manifest(manifest)
                            history.remember(
                                "internet_archive", source_id,
                                title=track_title, creator=creator,
                                page_url=page_url, media_url=direct_url, sha256=digest,
                                query=f"route={query_index}:page={page}",
                                status="candidate",
                                reason="Downloaded and quarantined; owner listening and rights review required",
                                policy_version=POLICY_VERSION,
                            )
                            history.save()
                            added += 1
                            added_for_route += 1
                            print(
                                f"Quarantined Internet Archive candidate {added}/"
                                f"{MAX_NEW_CANDIDATES}: {track_title} "
                                f"({actual_seconds / 60:.2f} min; "
                                f"audio-check={screening.get('status')}).",
                                flush=True,
                            )
                        except (urllib.error.URLError, TimeoutError, OSError) as exc:
                            target.unlink(missing_ok=True)
                            retry_item = True
                            counts["download_failures"] += 1
                            history.remember(
                                "internet_archive", source_id,
                                title=Path(filename).stem, creator=creator,
                                page_url=page_url, media_url=direct_url,
                                status="retryable",
                                reason=f"Temporary download/IO failure: {type(exc).__name__}: {exc}",
                                policy_version=POLICY_VERSION,
                            )
                            history.save()
                            print(
                                f"Temporary failure for {identifier}/{filename}: "
                                f"{type(exc).__name__}: {exc}; will retry later.",
                                flush=True,
                            )
                        except Exception as exc:
                            target.unlink(missing_ok=True)
                            retry_item = True
                            counts["download_failures"] += 1
                            history.remember(
                                "internet_archive", source_id,
                                title=Path(filename).stem, creator=creator,
                                page_url=page_url, media_url=direct_url,
                                status="retryable",
                                reason=f"Track processing failed and is retryable: {type(exc).__name__}: {exc}",
                                policy_version=POLICY_VERSION,
                            )
                            history.save()
                            print(
                                f"Could not process {identifier}/{filename}: "
                                f"{type(exc).__name__}: {exc}; recorded for retry.",
                                flush=True,
                            )
                except (urllib.error.URLError, TimeoutError, OSError) as exc:
                    retry_item = True
                    counts["retryable_items"] += 1
                    history.remember(
                        "internet_archive", identifier, status="retryable",
                        reason=f"Temporary metadata/API failure: {type(exc).__name__}: {exc}",
                        policy_version=POLICY_VERSION,
                    )
                    print(
                        f"Temporary metadata failure for {identifier}: "
                        f"{type(exc).__name__}: {exc}; will retry later.",
                        flush=True,
                    )
                except Exception as exc:
                    counts["rejected_metadata"] += 1
                    history.remember(
                        "internet_archive", identifier, status="rejected",
                        reason=f"Metadata could not be used: {type(exc).__name__}: {exc}",
                        policy_version=POLICY_VERSION,
                    )
                    print(
                        f"Skipped archive item {identifier}: {type(exc).__name__}: {exc}",
                        flush=True,
                    )

                history.remember(
                    "internet_archive", identifier,
                    status="retryable" if retry_item else "seen",
                    reason="Item processed; individual files have their own candidate/duplicate/retry records",
                    policy_version=POLICY_VERSION,
                )
                history.save()

    # This was previously missing: files were downloaded and hashed, but
    # their metadata never reached the shared review manifest.
    save_manifest(manifest)
    history.save()
    elapsed = time.monotonic() - started
    print(
        f"Internet Archive finished in {elapsed:.1f}s: {added} candidates quarantined; "
        f"{item_checks} item records checked; {file_checks} audio files checked; "
        f"history={len(history.records)}; filters={json.dumps(counts, sort_keys=True)}.",
        flush=True,
    )
    print("YAMNet results are advisory only; all candidates remain unapproved.", flush=True)


if __name__ == "__main__":
    main()
