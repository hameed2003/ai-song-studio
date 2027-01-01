"""Discover varied, commercially usable ccMixter songs for human review.

Searches are split into genre and vocal-profile lanes using paired tags and text
queries. These are discovery hints only; actual genre and lead-vocal profile must
be confirmed by a human after listening to the complete recording. YAMNet is disabled
after failed positive-control calibration: it never decides whether a candidate is a song.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from html import unescape
from pathlib import Path
from urllib.parse import urlparse

from discovery_history import DiscoveryHistory
from candidate_evidence import evaluate_candidate_metadata
from music_packages import search_routes as music_package_search_routes
from content_preferences import religious_metadata_matches

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "songs" / "candidates"
MANIFEST = DEST / "candidate_manifest.json"
API = "https://ccmixter.org/api/query"
USER_AGENT = "AI-Song-Studio/2.0 (https://github.com/hameed2003/ai-song-studio)"
MAX_NEW_CANDIDATES = int(os.environ.get("DISCOVERY_MAX") or 24)
MAX_TRACK_CHECKS = 80
SEARCH_PAGES_PER_ROUTE = int(os.environ.get("CCMIXTER_SEARCH_PAGES_PER_ROUTE", "2"))
MAX_BYTES = 40 * 1024 * 1024
MIN_SECONDS = 60
MAX_SECONDS = 900
RUN_BUDGET_SECONDS = 8 * 60
REQUEST_TIMEOUT = 25
DOWNLOAD_TIMEOUT = 35
SCREEN_TIMEOUT_SECONDS = 45
DISCOVERY_POLICY_VERSION = 3
CCMIXTER_MIN_REQUEST_INTERVAL = 0.8
_LAST_CCMIXTER_REQUEST_AT = 0.0
AUDIO_EXTENSIONS = {".mp3", ".ogg", ".oga", ".flac", ".wav", ".m4a", ".aac"}

# Every genre/vocal combination has its own tag query and text-search lane.
PACKAGE_SEARCH_ROUTES = music_package_search_routes()
SEARCH_QUERIES = [
    ("tags", route["ccmixter_tag_query"])
    for route in PACKAGE_SEARCH_ROUTES
]
RECENT_SEARCH_QUERIES = [
    ("search", route["query"])
    for route in PACKAGE_SEARCH_ROUTES
]
RECENT_LOOKBACK_SECONDS = 365 * 24 * 60 * 60
RECENT_PAGES_PER_ROUTE = int(os.environ.get("CCMIXTER_RECENT_PAGES", "1"))

BLOCK_TERMS = (
    "a cappella", "a capella", "acapella", "acappella", "accap",
    "without accompaniment", "vocal stem", "lead vox", "back vox",
    "isolated vocal", "isolated vocals", "instrumental only",
    "instrumental version", "instrumental mix", "backing track", "karaoke",
    "drum loop", "bass loop", "guitar loop", "one shot", "sound effect",
    "podcast", "interview", "spoken word", "audiobook",
    "lecture", "radio show", "voice sample", "sample pack",
)


def clean(value) -> str:
    if isinstance(value, list):
        value = " ".join(str(x) for x in value)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", str(value or "")))).strip()


def request_bytes(url: str, timeout: int = REQUEST_TIMEOUT, referer: str | None = None) -> bytes:
    global _LAST_CCMIXTER_REQUEST_AT
    if _LAST_CCMIXTER_REQUEST_AT:
        wait = CCMIXTER_MIN_REQUEST_INTERVAL - (time.monotonic() - _LAST_CCMIXTER_REQUEST_AT)
        if wait > 0:
            time.sleep(wait)
    _LAST_CCMIXTER_REQUEST_AT = time.monotonic()
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json,audio/*,*/*;q=0.8",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def request_json(params: dict) -> object:
    query = urllib.parse.urlencode(params, doseq=True)
    url = API + "?" + query
    return json.loads(request_bytes(url).decode("utf-8", "replace"))


def entries(payload: object) -> list[dict]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in ("uploads", "results", "data", "response"):
            value = payload.get(key)
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
    return []


def _counter_value(records: list[dict], aliases: tuple[str, ...]) -> int | None:
    """Read a non-negative community counter only when the source returns one."""
    for record in records:
        if not isinstance(record, dict):
            continue
        for key in aliases:
            value = record.get(key)
            if isinstance(value, bool) or value is None:
                continue
            try:
                number = int(str(value).replace(",", "").strip())
            except (TypeError, ValueError):
                continue
            if number >= 0:
                return number
    return None


def community_engagement(
    search_row: dict,
    details: dict | None = None,
    *,
    query_rank: int | None = None,
    search_route: str = "",
) -> dict:
    """Preserve ccMixter community signals without treating sort order as stream counts."""
    records = [search_row, details or {}]
    metrics = {}
    definitions = (
        ("ratings_count", ("num_scores", "upload_num_scores", "rating_count", "ratings_count", "num_ratings")),
        ("playlist_inclusions", ("num_playlists", "playlist_count", "playlists_count")),
        ("remix_count", ("num_remixes", "remix_count", "remixes_count")),
        ("downloads_count", ("num_downloads", "download_count", "downloads")),
        ("play_count", ("num_plays", "play_count", "plays", "listen_count", "listens")),
    )
    for output_name, aliases in definitions:
        value = _counter_value(records, aliases)
        if value is not None:
            metrics[output_name] = value

    page_rank = query_rank if isinstance(query_rank, int) and query_rank > 0 else None
    offset_match = re.search(r"(?:^|:)offset=(\d+)(?:$|:)", search_route)
    absolute_rank = page_rank
    if page_rank is not None and offset_match:
        absolute_rank = page_rank + int(offset_match.group(1))

    recent_order = ":sort=date:" in f":{search_route}:"
    return {
        "source": "ccMixter Query API",
        "ranking_method": "upload date descending" if recent_order else "num_scores descending",
        "ranking_basis": "upload_recency" if recent_order else "community_ratings",
        "query_page_rank": page_rank,
        "within_query_rank": absolute_rank if not recent_order else None,
        "search_route": search_route,
        "metrics": metrics,
        "play_count_available": "play_count" in metrics,
        "interpretation": (
            "Community recommendation/rating order is a popularity clue, not a stream count. "
            "Only counters actually returned by the source are recorded."
        ),
    }


def allowed_commercial_license(url: str, name: str) -> bool:
    """Allow plain CC BY 2.0-4.0; exclude NC, SA, ND and Sampling."""
    value = (url or "").strip().lower().rstrip("/")
    label = (name or "").strip().lower()
    if any(term in value or term in label for term in (
        "by-nc", "by-sa", "by-nd", "noncommercial", "sharealike",
        "noderivatives", "sampling",
    )):
        return False
    return (
        value.endswith("/licenses/by/2.0")
        or value.endswith("/licenses/by/2.5")
        or value.endswith("/licenses/by/3.0")
        or value.endswith("/licenses/by/4.0")
        or value.endswith("/licenses/by/2.0/")
        or value.endswith("/licenses/by/2.5/")
        or value.endswith("/licenses/by/3.0/")
        or value.endswith("/licenses/by/4.0/")
    )


def normalize_commercial_license(url: str, name: str) -> tuple[str, str] | None:
    """Return canonical HTTPS CC BY metadata for an explicitly supported licence URL."""
    if not allowed_commercial_license(url, name):
        return None
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        return None
    if (parsed.hostname or "").lower() not in {"creativecommons.org", "www.creativecommons.org"}:
        return None
    match = re.fullmatch(r"/licenses/by/(2\.0|2\.5|3\.0|4\.0)/?", parsed.path.lower())
    if not match or parsed.query or parsed.fragment:
        return None
    version = match.group(1)
    return f"CC BY {version}", f"https://creativecommons.org/licenses/by/{version}/"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def screening_deferred() -> dict:
    """Do not use a model that failed all seven owner-approved positive controls."""
    return {
        "model": "YAMNet retired from automated discovery",
        "status": "not_run",
        "reason": "Positive-control calibration was 0/7; content classification is deferred to human listening.",
        "human_review_still_required": True,
    }


def search_uploads(
    kind: str,
    term: str,
    offset: int = 0,
    *,
    sort_by: str = "num_scores",
    since_unix: int | None = None,
) -> list[dict]:
    """Search licensed vocal-song leads by community ratings or upload recency."""
    if sort_by not in {"num_scores", "date"}:
        raise ValueError(f"Unsupported ccMixter sort field: {sort_by}")
    params = {
        "f": "json",
        "lic": "by",
        "limit": 30,
        "offset": max(0, int(offset)),
        "sort": sort_by,
        "ord": "desc",
    }
    if since_unix is not None:
        params["sinceu"] = max(0, int(since_unix))
    if kind == "tags":
        params.update({"tags": term, "type": "all"})
    else:
        params.update({"search": term, "search_type": "any"})
    return entries(request_json(params))


def fetch_page_tags(page_url: str) -> list[str]:
    """Read ccMixter's visible tag links; API metadata omits tags on some uploads."""
    html = request_bytes(page_url, timeout=15).decode("utf-8", "replace")
    values = re.findall(
        r"""href=["'](?:https?://ccmixter\.org)?/tags/([^"'/?#]+)""",
        html,
        flags=re.IGNORECASE,
    )
    return sorted({
        urllib.parse.unquote(value).replace("_", " ").strip().lower()
        for value in values if value.strip()
    })

def fetch_upload_details(upload_id: str, fallback: dict) -> tuple[dict, list[dict]]:
    info_payload = request_json({
        "f": "json", "dataview": "info", "ids": upload_id,
    })
    file_payload = request_json({
        "f": "json", "dataview": "files", "ids": upload_id,
    })
    info_rows = entries(info_payload)
    info = info_rows[0] if info_rows else dict(fallback)
    files: list[dict] = []
    for row in entries(file_payload):
        nested = row.get("files")
        if isinstance(nested, list):
            files.extend(x for x in nested if isinstance(x, dict))
        elif row.get("download_url") or row.get("file_url"):
            files.append(row)
    return info, files


def is_obvious_non_song(title: str, tags: str, filenames: str) -> bool:
    text = " ".join((title, tags, filenames)).casefold()
    # Phrase/token matching avoids false positives from generic words such as
    # "stem" or "instrumental" appearing in an unrelated descriptive tag.
    return any(
        re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text)
        for term in BLOCK_TERMS
    )


def explicit_non_song_reason(title: str, api_tags: str, page_tags: list[str], filename: str) -> str | None:
    """Reject only unambiguous a-cappella or isolated-stem declarations."""
    combined = " ".join((title, api_tags, " ".join(page_tags), filename)).casefold()
    explicit_terms = (
        "a cappella", "a capella", "acapella", "acappella",
        "ccplus stem", "vocal stem", "isolated vocal", "isolated vocals",
        "instrumental only", "instrumental-only", "backing track", "karaoke",
        "full stems", "full stem", "stems", "stem",
    )
    for term in explicit_terms:
        if re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", combined):
            return f"Explicit source metadata identifies a cappella/isolated-stem content: {term}"
    return None


def best_audio_file(files: list[dict]) -> tuple[str, str] | None:
    candidates = []
    for item in files:
        url = clean(item.get("download_url") or item.get("file_url"))
        filename = clean(
            item.get("file_name") or item.get("filename")
            or item.get("file_nicname") or urlparse(url).path.rsplit("/", 1)[-1]
        )
        if not url:
            continue
        extension = Path(urlparse(filename).path).suffix.lower()
        if extension not in AUDIO_EXTENSIONS:
            continue
        try:
            size = int(item.get("file_rawsize") or item.get("filesize") or 0)
        except (TypeError, ValueError):
            size = 0
        if size > MAX_BYTES:
            continue
        # Prefer complete MP3/FLAC/OGG mixes over stems or compressed previews.
        rank = {".mp3": 0, ".flac": 1, ".ogg": 2, ".oga": 3, ".wav": 4, ".m4a": 5, ".aac": 6}[extension]
        candidates.append((rank, filename, url))
    if not candidates:
        return None
    _, filename, url = sorted(candidates)[0]
    return filename, url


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
    """Atomically persist this source's candidates in the shared review manifest."""
    if not isinstance(manifest, dict):
        raise ValueError("Candidate manifest must be a JSON object")
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    temporary = MANIFEST.with_suffix(MANIFEST.suffix + ".tmp")
    temporary.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(MANIFEST)


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    history = DiscoveryHistory(ROOT / "discovery_history.json")
    seeded = history.seed_approved_manifest(ROOT / "approved.json")
    if seeded:
        print(f"Seeded {seeded} already-approved recordings into the permanent discovery ledger.", flush=True)
    history.save()

    manifest = load_manifest()
    seen_hashes = {
        str(value.get("sha256", "")).lower()
        for value in manifest.values() if isinstance(value, dict)
    }
    started = time.monotonic()
    deadline = started + RUN_BUDGET_SECONDS
    checks = 0
    added = 0
    seen_this_run: set[str] = set()

    print(
        "ccMixter package-lane discovery started. Required content: clear singing "
        "with instrumental accompaniment; style and voice search terms are hints only. Previously searched IDs "
        "and known recordings are skipped using the persistent ledger.",
        flush=True,
    )

    # Page through each route so old, already-seen top results do not block newer
    # records. Interleave routes to keep discovery diversified.
    result_groups: list[tuple[str, list[dict]]] = []
    for kind, term in SEARCH_QUERIES:
        for page_index in range(SEARCH_PAGES_PER_ROUTE):
            if time.monotonic() >= deadline:
                break
            offset = page_index * 30
            try:
                results = search_uploads(kind, term, offset=offset)
                print(
                    f"Search {kind}='{term}' offset={offset} returned {len(results)} records.",
                    flush=True,
                )
                if not results:
                    break
                result_groups.append((f"{kind}:{term}:sort=num_scores:offset={offset}", results))
            except Exception as exc:
                print(f"Search {kind}='{term}' offset={offset} failed: {type(exc).__name__}: {exc}", flush=True)
                break

    # A separate date-ordered search ensures new uploads are not buried under
    # long-established tracks with many historical ratings.
    recent_since = int(time.time() - RECENT_LOOKBACK_SECONDS)
    for kind, term in RECENT_SEARCH_QUERIES:
        for page_index in range(RECENT_PAGES_PER_ROUTE):
            if time.monotonic() >= deadline:
                break
            offset = page_index * 30
            try:
                results = search_uploads(
                    kind, term, offset=offset,
                    sort_by="date", since_unix=recent_since,
                )
                print(
                    f"Recent search {kind}='{term}' offset={offset} returned {len(results)} records.",
                    flush=True,
                )
                if not results:
                    break
                result_groups.append(
                    (f"recent:{kind}:{term}:sort=date:offset={offset}", results)
                )
            except Exception as exc:
                print(
                    f"Recent search {kind}='{term}' failed: {type(exc).__name__}: {exc}",
                    flush=True,
                )
                break

    ordered_rows: list[tuple[str, dict]] = []
    for index in range(max((len(rows) for _, rows in result_groups), default=0)):
        for label, rows in result_groups:
            if index < len(rows):
                ordered_rows.append((label, {**rows[index], "_query_rank": index + 1}))

    for term, row in ordered_rows:
        if added >= MAX_NEW_CANDIDATES or checks >= MAX_TRACK_CHECKS or time.monotonic() >= deadline:
            break
        upload_id = clean(row.get("upload_id") or row.get("id"))
        if not upload_id.isdigit() or upload_id in seen_this_run:
            continue
        seen_this_run.add(upload_id)

        fallback_title = clean(row.get("upload_name") or row.get("title"))
        fallback_user = clean(row.get("user_name"))
        page_url = (
            f"https://ccmixter.org/files/{urllib.parse.quote(fallback_user)}/{upload_id}"
            if fallback_user else ""
        )
        match = history.find_match(
            "ccmixter", upload_id,
            title=fallback_title, creator=fallback_user, page_url=page_url,
            policy_version=DISCOVERY_POLICY_VERSION,
        )
        if match:
            current_key = history.key("ccmixter", upload_id)
            if match != current_key:
                history.remember(
                    "ccmixter", upload_id, title=fallback_title, creator=fallback_user,
                    page_url=page_url, query=term, status="duplicate",
                    reason="Previously searched or matched to a known recording",
                    duplicate_of=match,
                    policy_version=DISCOVERY_POLICY_VERSION,
                )
                history.save()
            print(f"Skipped previously-seen ccMixter upload {upload_id} (matched {match}).", flush=True)
            continue

        history.remember(
            "ccmixter", upload_id, title=fallback_title, creator=fallback_user,
            page_url=page_url, query=term, status="processing",
            reason="Search result recorded before metadata/audio screening",
            policy_version=DISCOVERY_POLICY_VERSION,
        )
        history.save()

        title_tags = " ".join([
            fallback_title,
            clean(row.get("usertags")),
            clean(row.get("tags")),
        ])
        if is_obvious_non_song(title_tags, "", ""):
            history.remember(
                "ccmixter", upload_id, status="rejected",
                reason="Title or API search metadata identifies a stem, a cappella or non-song result",
                policy_version=DISCOVERY_POLICY_VERSION,
            )
            history.save()
            print(f"Skipped ccMixter upload {upload_id}: obvious non-song metadata.", flush=True)
            continue

        checks += 1
        print(f"Checking ccMixter upload {upload_id}: {fallback_title} (route={term})", flush=True)
        target: Path | None = None
        try:
            info, files = fetch_upload_details(upload_id, row)
            title = clean(info.get("upload_name") or info.get("title") or fallback_title)
            user = clean(info.get("user_name") or fallback_user)
            artist = clean(info.get("user_real_name") or user) or "Performer not verified"
            raw_license_url = clean(info.get("license_url") or row.get("license_url"))
            raw_license_name = clean(info.get("license_name") or row.get("license_name") or "CC BY")
            normalized_license = normalize_commercial_license(raw_license_url, raw_license_name)
            if not normalized_license:
                history.remember(
                    "ccmixter", upload_id, title=title, creator=artist,
                    page_url=page_url, status="rejected",
                    reason=f"Incompatible or unverified license: {raw_license_url or 'missing'}",
                    policy_version=DISCOVERY_POLICY_VERSION,
                )
                history.save()
                print(f"Skipped {upload_id}: incompatible license {raw_license_url}", flush=True)
                continue
            license_name, license_url = normalized_license

            if user:
                page_url = f"https://ccmixter.org/files/{urllib.parse.quote(user)}/{upload_id}"
            if not page_url:
                history.remember(
                    "ccmixter", upload_id, status="rejected",
                    reason="No attributable source page was available",
                    policy_version=DISCOVERY_POLICY_VERSION,
                )
                history.save()
                print(f"Skipped {upload_id}: no attributable source page.", flush=True)
                continue

            history.remember(
                "ccmixter", upload_id, title=title, creator=artist,
                page_url=page_url, query=term, status="processing",
                reason="Source metadata inspected",
                policy_version=DISCOVERY_POLICY_VERSION,
            )
            history.save()

            chosen = best_audio_file(files)
            if not chosen:
                history.remember(
                    "ccmixter", upload_id, status="rejected",
                    reason="No complete supported audio file was available",
                    policy_version=DISCOVERY_POLICY_VERSION,
                )
                history.save()
                print(f"Skipped {upload_id}: no complete supported audio file.", flush=True)
                continue
            filename, direct_url = chosen

            api_tags = clean(info.get("usertags") or info.get("tags") or row.get("usertags") or row.get("tags"))
            # Page tags may be noisy, so reject only high-confidence explicit
            # a-cappella/stem declarations there; broad spoken-word flags still
            # use the API metadata path above.
            page_tags = fetch_page_tags(page_url)
            tags = " ".join(filter(None, [api_tags, " ".join(page_tags)]))
            religious_terms = religious_metadata_matches(
                title, api_tags, page_tags, info.get("description"),
                info.get("genre"), info.get("album"), row.get("title"),
            )
            if religious_terms:
                history.remember(
                    "ccmixter", upload_id, title=title, creator=artist,
                    page_url=page_url, media_url=direct_url, query=term,
                    status="rejected",
                    reason="Clearly religious metadata excluded: " + ", ".join(religious_terms),
                    policy_version=DISCOVERY_POLICY_VERSION,
                )
                history.save()
                print(f"Skipped ccMixter upload {upload_id}: religious metadata {religious_terms}.", flush=True)
                continue

            explicit_reason = explicit_non_song_reason(title, api_tags, page_tags, filename)
            if explicit_reason:
                history.remember(
                    "ccmixter", upload_id, title=title, creator=artist,
                    page_url=page_url, media_url=direct_url, query=term,
                    status="rejected", reason=explicit_reason,
                    policy_version=DISCOVERY_POLICY_VERSION,
                )
                history.save()
                print(f"Skipped ccMixter upload {upload_id}: {explicit_reason}.", flush=True)
                continue

            if is_obvious_non_song(title, api_tags, filename):
                history.remember(
                    "ccmixter", upload_id, title=title, creator=artist,
                    page_url=page_url, media_url=direct_url, query=term,
                    status="rejected",
                    reason="Title, API tags or filename explicitly identifies a stem, a cappella or non-song file",
                    policy_version=DISCOVERY_POLICY_VERSION,
                )
                history.save()
                print(f"Skipped {upload_id}: explicit title/API/file metadata identifies a non-song.", flush=True)
                continue

            target = DEST / f"ccmixter_{upload_id}_{re.sub(r'[^A-Za-z0-9._-]+', '_', Path(filename).name).strip('._')[:90] or 'track.mp3'}"
            if target.exists():
                history.remember(
                    "ccmixter", upload_id, title=title, creator=artist,
                    page_url=page_url, media_url=direct_url, query=term,
                    status="candidate", reason="Candidate file already exists in this discovery run",
                    policy_version=DISCOVERY_POLICY_VERSION,
                )
                history.save()
                continue

            data = request_bytes(direct_url, timeout=DOWNLOAD_TIMEOUT, referer=page_url)
            if not data or len(data) > MAX_BYTES:
                raise ValueError("Audio download is empty or exceeds size limit")
            target.write_bytes(data)

            seconds = duration_seconds(target)
            if not MIN_SECONDS <= seconds <= MAX_SECONDS:
                raise ValueError(f"Duration outside {MIN_SECONDS}-{MAX_SECONDS} seconds: {seconds:.1f}")
            digest = sha256_file(target)
            digest_match = history.find_match(sha256=digest)
            if digest_match:
                target.unlink(missing_ok=True)
                history.remember(
                    "ccmixter", upload_id, title=title, creator=artist,
                    page_url=page_url, media_url=direct_url, sha256=digest,
                    query=term, status="duplicate",
                    reason="Audio bytes match a recording already discovered from another source or run",
                    duplicate_of=digest_match,
                    policy_version=DISCOVERY_POLICY_VERSION,
                )
                history.save()
                print(f"Skipped ccMixter upload {upload_id}: audio hash already exists as {digest_match}.", flush=True)
                continue
            if digest in seen_hashes:
                target.unlink(missing_ok=True)
                history.remember(
                    "ccmixter", upload_id, title=title, creator=artist,
                    page_url=page_url, media_url=direct_url, sha256=digest,
                    query=term, status="duplicate", reason="Duplicate SHA-256 in the current candidate manifest",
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

            safe_title = title or Path(filename).stem
            candidate = {
                "title": safe_title,
                "artist": artist,
                "performer_verified": False,
                "attributed_creator": artist,
                "discovery_source": "ccMixter",
                "discovery_query": term,
                "discovery_lane_hint": next((
                    route for route in PACKAGE_SEARCH_ROUTES
                    if route["ccmixter_tag_query"] in term or route["query"] in term
                ), {"classification_confirmed": False}),
                "discovery_search_route": term,
                "discovery_sort_basis": "upload_recency" if ":sort=date:" in f":{term}:" else "community_ratings",
                "discovery_tags": tags,
                "community_engagement": community_engagement(
                    row, info, query_rank=row.get("_query_rank"), search_route=term
                ),
                "source_page_tags": page_tags,
                "page_url": page_url,
                "direct_url": direct_url,
                "license": license_name,
                "license_url": license_url,
                "duration_seconds": round(seconds, 2),
                "sha256": digest,
                "audio_screening": screening,
                "screening_role": "triage_only_not_an_approval_decision",
                "human_listening_required": True,
                "reference_matching": "content_type_only; no genre, tempo, rhythm, language, singer or arrangement matching",
                "approval_status": "UNREVIEWED - DO NOT PUBLISH",
            }
            candidate["metadata_evidence"] = evaluate_candidate_metadata(candidate)
            manifest[target.name] = candidate
            save_manifest(manifest)
            seen_hashes.add(digest)
            history.remember(
                "ccmixter", upload_id, title=safe_title, creator=artist,
                page_url=page_url, media_url=direct_url, sha256=digest,
                query=term, status="candidate",
                reason="Downloaded and quarantined for owner listening review",
                policy_version=DISCOVERY_POLICY_VERSION,
            )
            history.save()
            added += 1
            print(
                f"Quarantined {added}/{MAX_NEW_CANDIDATES}: {safe_title} "
                f"({seconds / 60:.2f} min; audio-check={screening.get('status')}).",
                flush=True,
            )
        except Exception as exc:
            if target is not None:
                target.unlink(missing_ok=True)
            history.remember(
                "ccmixter", upload_id, title=fallback_title, creator=fallback_user,
                page_url=page_url, query=term,
                status="retryable" if isinstance(exc, (urllib.error.URLError, TimeoutError, OSError, subprocess.TimeoutExpired)) else "rejected",
                reason=f"Download/processing failure: {type(exc).__name__}: {exc}",
                policy_version=DISCOVERY_POLICY_VERSION,
            )
            history.save()
            print(f"Skipped ccMixter upload {upload_id}: {type(exc).__name__}: {exc}", flush=True)

    save_manifest(manifest)
    history.save()
    elapsed = time.monotonic() - started
    print(
        f"ccMixter discovery finished in {elapsed:.1f}s: {added} new candidates "
        f"from {checks} previously-unseen upload checks. Persistent history now stores "
        f"{len(history.records)} unique source records. All candidates remain unapproved.",
        flush=True,
    )


if __name__ == "__main__":
    main()
