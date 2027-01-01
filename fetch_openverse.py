"""Discover openly licensed vocal-plus-instrumental music via the Openverse API.

Openverse is an index, not a rights certifier. Only CC BY, CC0 and Public
Domain Mark records are considered. Every file is quarantined; metadata tags
and YAMNet are triage signals, never proof that a song is safe to publish.
The positive reference means vocal + instrumental content only, not style match.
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
from pathlib import Path
from urllib.parse import urlparse

from discovery_history import DiscoveryHistory
from license_labels import canonical_license_name, normalize_license_url
from candidate_evidence import evaluate_candidate_metadata
from music_packages import GENRES, VOCAL_PROFILES, search_routes as music_package_search_routes
from content_preferences import religious_metadata_matches

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "songs" / "candidates"
MANIFEST = DEST / "candidate_manifest.json"
API = "https://api.openverse.org/v1/audio/"
USER_AGENT = "AI-Song-Studio/2.0 (https://github.com/hameed2003/ai-song-studio)"
MAX_NEW_CANDIDATES = 24
MAX_PER_SEARCH_ROUTE = 1
MAX_PAGES_PER_QUERY = int(os.environ.get("OPENVERSE_MAX_PAGES_PER_QUERY", "12"))
MAX_DUPLICATE_STREAK = 10
MAX_EMPTY_QUERIES = 48
MAX_BYTES = 50 * 1024 * 1024
MIN_SECONDS = 60
MAX_SECONDS = 900
RUN_BUDGET_SECONDS = 7 * 60
REQUEST_TIMEOUT = 25
DOWNLOAD_TIMEOUT = 40
SCREEN_TIMEOUT_SECONDS = 45
DISCOVERY_POLICY_VERSION = 3
SUPPORTED_FORMATS = {"mp3", "ogg", "oga", "flac", "wav", "m4a", "aac"}

# Independent package-oriented routes. Query terms prioritize a style and a
# lead-vocal profile, but they remain hints only until a person listens.
PACKAGE_SEARCH_ROUTES = music_package_search_routes()


def openverse_query_for_route(route: dict) -> str:
    """Keep Openverse full-text queries short; long synonym strings over-constrain results."""
    profile_terms = {
        "male": "male vocals",
        "female": "female vocals",
        "mixed_duet": "duet vocals",
        "choir": "choir vocals",
    }
    voice = profile_terms[route["vocal_profile"]]
    genre = {"romantic": "romantic love song", "country_western": "country western cowboy"}.get(
        route["genre"], GENRES[route["genre"]]["ccmixter_tag"].replace("_", " ")
    )
    return " ".join((voice, genre))


SEARCH_ROUTES = [
    ("q", openverse_query_for_route(route))
    for route in PACKAGE_SEARCH_ROUTES
]
MAX_SEARCHES = len(SEARCH_ROUTES)
ROUTE_HINTS = {
    openverse_query_for_route(route): route
    for route in PACKAGE_SEARCH_ROUTES
}
VOCAL_TAGS = {
    "vocal", "vocals", "singing", "singer",
    "female vocal", "male vocal", "female vocals", "male vocals",
    "choir", "chorus",
}
INSTRUMENT_TAGS = {
    "guitar", "electric guitar", "acoustic guitar", "bass", "bass guitar",
    "drums", "drum", "piano", "keyboard", "synth", "synthesizer",
    "strings", "violin", "cello", "percussion", "trumpet", "saxophone",
    "harmonica", "banjo", "accordion", "ukulele", "flute", "organ",
    "orchestra",
}
BLOCK_TAGS = {
    "a cappella", "acapella", "acappella", "solo voice", "solo vocals",
    "isolated vocals", "vocal stem", "stems", "instrumental only",
    "instrumental-only", "backing track", "karaoke", "podcast",
    "interview", "spoken word", "speech", "audiobook", "sound effect",
    "sample pack", "loop",
}


def clean(value) -> str:
    if isinstance(value, list):
        value = " ".join(str(x) for x in value)
    return re.sub(r"\s+", " ", str(value or "")).strip()


def tag_names(value) -> list[str]:
    found = []
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                name = clean(item.get("name"))
            else:
                name = clean(item)
            if name:
                found.append(name.lower())
    elif isinstance(value, str):
        found = [x.strip().lower() for x in re.split(r"[,;|]", value) if x.strip()]
    return sorted(set(found))


def request_bytes(url: str, timeout: int, referer: str | None = None) -> bytes:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json,audio/*,*/*;q=0.8",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        final_url = response.geturl()
        if urlparse(final_url).scheme != "https":
            raise ValueError("Refusing non-HTTPS Openverse result or redirect")
        return response.read()


OPENVERSE_MIN_REQUEST_INTERVAL = 2.0
OPENVERSE_MAX_RETRIES = 4
_LAST_SEARCH_REQUEST_AT = 0.0


class OpenverseRateLimited(RuntimeError):
    """Raised when Openverse asks the client to wait too long before retrying."""


def request_json(params: dict) -> dict:
    """Request Openverse JSON with pacing and Retry-After-aware 429 handling."""
    global _LAST_SEARCH_REQUEST_AT
    query = urllib.parse.urlencode(params)
    url = API + "?" + query

    for attempt in range(OPENVERSE_MAX_RETRIES):
        if _LAST_SEARCH_REQUEST_AT:
            wait = OPENVERSE_MIN_REQUEST_INTERVAL - (time.monotonic() - _LAST_SEARCH_REQUEST_AT)
            if wait > 0:
                time.sleep(wait)
        try:
            raw = request_bytes(url, REQUEST_TIMEOUT)
            _LAST_SEARCH_REQUEST_AT = time.monotonic()
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Unexpected Openverse API response")
            return payload
        except urllib.error.HTTPError as exc:
            retryable = exc.code == 429 or exc.code in {500, 502, 503, 504}
            if not retryable or attempt == OPENVERSE_MAX_RETRIES - 1:
                raise

            retry_after = None
            headers = getattr(exc, "headers", None)
            if headers:
                retry_after = headers.get("Retry-After")
            try:
                requested_delay = float(retry_after) if retry_after else 0.0
            except (TypeError, ValueError):
                requested_delay = 0.0
            if exc.code == 429 and requested_delay > 60:
                raise OpenverseRateLimited(
                    f"Openverse requested Retry-After={requested_delay:.0f}s; "
                    "deferring this source instead of sleeping through the workflow."
                ) from exc
            delay = min(
                30.0,
                max(1.0, requested_delay) if requested_delay else min(20.0, 5.0 * (2 ** attempt)),
            )
            print(
                f"Openverse returned HTTP {exc.code}; retry {attempt + 1}/"
                f"{OPENVERSE_MAX_RETRIES - 1} after {delay:.1f}s.",
                flush=True,
            )
            time.sleep(delay)

    raise RuntimeError("Openverse request retries were exhausted")


def allowed_license(item: dict) -> bool:
    code = clean(item.get("license")).lower()
    url = clean(item.get("license_url")).lower().rstrip("/")
    if code == "cc0":
        return "creativecommons.org/publicdomain/zero/1.0" in url
    if code == "pdm":
        return "creativecommons.org/publicdomain/mark/1.0" in url
    if code == "by":
        return (
            url.endswith("/licenses/by/2.0")
            or url.endswith("/licenses/by/2.5")
            or url.endswith("/licenses/by/3.0")
            or url.endswith("/licenses/by/4.0")
        )
    return False


def has_vocal_and_instrument_tags(tags: list[str]) -> tuple[bool, bool]:
    vocal = any(
        tag in VOCAL_TAGS
        or "vocal" in tag
        or "sing" in tag
        or tag.endswith("singer")
        for tag in tags
    )
    instrument = any(
        tag in INSTRUMENT_TAGS
        or any(token in tag for token in (
            "guitar", "piano", "drum", "bass", "violin", "strings",
            "keyboard", "synth", "percussion", "trumpet", "saxophone",
        ))
        for tag in tags
    )
    blocked = any(
        tag in BLOCK_TAGS
        or any(term in tag for term in (
            "a cappella", "acapella", "acappella", "isolated vocal",
            "vocal stem", "instrumental only", "spoken word", "podcast",
            "interview", "audiobook", "karaoke", "sample pack",
        ))
        for tag in tags
    )
    return vocal and not blocked, instrument and not blocked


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


def safe_filename(title: str, extension: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", title).strip("._")[:70]
    return f"{stem or 'openverse_song'}.{extension}"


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


def search_results(
    query: str,
    page: int = 1,
    search_field: str = "tags",
    category_music: bool = True,
) -> tuple[int, int, list[dict]]:
    """Search a dedicated field (tags/title/creator) or general q, without mixing modes."""
    if search_field not in {"tags", "title", "creator", "q"}:
        raise ValueError(f"Unsupported Openverse search field: {search_field}")

    params = {
        "filter_dead": "true",
        "mature": "false",
        "page_size": "20",
        "page": str(max(1, int(page))),
    }
    params[search_field] = query
    if category_music:
        params["category"] = "music"

    payload = request_json(params)
    results = payload.get("results", [])
    items = [item for item in results if isinstance(item, dict)]
    return (
        int(payload.get("result_count") or len(items)),
        max(1, int(payload.get("page_count") or 1)),
        items,
    )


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
    added = 0
    checks = 0
    seen_this_run: set[str] = set()
    started = time.monotonic()
    deadline = started + RUN_BUDGET_SECONDS

    print(
        "Openverse discovery started. Search routes rotate across distinct music "
        "terms. A query stops after repeated old results; the source checks up to "
        "48 independent package routes (within its time budget) before stopping.",
        flush=True,
    )
    empty_queries = 0

    for search_field, query in SEARCH_ROUTES[:MAX_SEARCHES]:
        added_in_route = 0
        if added >= MAX_NEW_CANDIDATES or time.monotonic() >= deadline:
            break
        try:
            category_music = True
            total_count, page_count, first_page = search_results(
                query, page=1, search_field=search_field, category_music=True
            )
            if not first_page:
                # Some providers have incomplete category metadata. Fall back to a
                # broader field search, but still enforce category='music' locally.
                total_count, page_count, first_page = search_results(
                    query, page=1, search_field=search_field, category_music=False
                )
                category_music = False
            print(
                f"Openverse {search_field} search '{query}' returned {len(first_page)} of "
                f"{total_count} indexed results across {page_count} pages "
                f"(category filter={'on' if category_music else 'local-only'}).",
                flush=True,
            )
        except Exception as exc:
            print(f"Openverse search '{query}' failed: {type(exc).__name__}: {exc}", flush=True)
            if isinstance(exc, OpenverseRateLimited):
                print("Openverse is deferring requests; stopping this source and preserving the ledger.", flush=True)
                break
            continue

        pages_to_scan = min(page_count, MAX_PAGES_PER_QUERY)
        duplicate_streak = 0
        new_in_query = 0
        stop_query = False
        stop_source = False
        page_signatures = set()
        for page in range(1, pages_to_scan + 1):
            if added >= MAX_NEW_CANDIDATES or added_in_route >= MAX_PER_SEARCH_ROUTE or time.monotonic() >= deadline:
                break
            if page == 1:
                results = first_page
            else:
                try:
                    _, _, results = search_results(query, page=page, search_field=search_field, category_music=category_music)
                    print(f"Openverse search '{query}' page {page} returned {len(results)} records.", flush=True)
                except Exception as exc:
                    print(f"Openverse search '{query}' page {page} failed: {type(exc).__name__}: {exc}", flush=True)
                    if isinstance(exc, OpenverseRateLimited):
                        stop_query = True
                        stop_source = True
                        break
                    continue

            page_ids = tuple(sorted(
                clean(item.get("id")) for item in results if clean(item.get("id"))
            ))
            if page_ids in page_signatures:
                print(
                    f"Openverse query '{query}' repeated an identical page at page {page}; "
                    "stopping this query and rotating to another search term.",
                    flush=True,
                )
                break
            page_signatures.add(page_ids)

            for item in results:
                if added >= MAX_NEW_CANDIDATES or time.monotonic() >= deadline or stop_query:
                    break
                identifier = clean(item.get("id"))
                if not identifier or identifier in seen_this_run:
                    continue
                seen_this_run.add(identifier)

                title = clean(item.get("title")) or f"Openverse {identifier[:8]}"
                creator = clean(item.get("creator")) or "Creator not listed"
                landing_url = clean(item.get("foreign_landing_url"))
                direct_url = clean(item.get("url"))
                query_label = f"{search_field}={query}:page={page}"
                match = history.find_match(
                    "openverse", identifier, title=title, creator=creator,
                    page_url=landing_url, media_url=direct_url,
                    policy_version=DISCOVERY_POLICY_VERSION,
                )
                if match:
                    current_key = history.key("openverse", identifier)
                    if match != current_key:
                        history.remember(
                            "openverse", identifier, title=title, creator=creator,
                            page_url=landing_url, media_url=direct_url,
                            query=query_label, status="duplicate",
                            reason="Previously searched or matched to a known recording",
                            duplicate_of=match,
                            policy_version=DISCOVERY_POLICY_VERSION,
                        )
                        history.save()
                    duplicate_streak += 1
                    print(f"Skipped previously-seen Openverse result {identifier} (matched {match}; duplicate streak {duplicate_streak}/{MAX_DUPLICATE_STREAK}).", flush=True)
                    if duplicate_streak >= MAX_DUPLICATE_STREAK:
                        print(
                            f"Openverse {search_field} route '{query}' hit {MAX_DUPLICATE_STREAK} "
                            "consecutive previously-seen results; stopping this query.",
                            flush=True,
                        )
                        stop_query = True
                    continue

                duplicate_streak = 0
                new_in_query += 1
                history.remember(
                    "openverse", identifier, title=title, creator=creator,
                    page_url=landing_url, media_url=direct_url,
                    query=query_label, status="processing",
                    reason="Search result recorded before metadata/audio screening",
                    policy_version=DISCOVERY_POLICY_VERSION,
                )
                history.save()
                checks += 1

                license_code = clean(item.get("license")).lower()
                license_url = clean(item.get("license_url"))
                if not allowed_license(item):
                    history.remember(
                        "openverse", identifier, title=title, creator=creator,
                        page_url=landing_url, media_url=direct_url, query=query_label,
                        status="rejected", reason="License is not an approved CC BY/CC0/PDM variant",
                        policy_version=DISCOVERY_POLICY_VERSION,
                    )
                    history.save()
                    continue

                license_url = normalize_license_url(license_url)
                license_name = canonical_license_name(license_url)
                if not license_name:
                    history.remember(
                        "openverse", identifier, title=title, creator=creator,
                        page_url=landing_url, media_url=direct_url, query=query_label,
                        status="rejected",
                        reason="Openverse licence URL could not be normalized to a supported canonical name",
                        policy_version=DISCOVERY_POLICY_VERSION,
                    )
                    history.save()
                    continue

                if (
                    urlparse(landing_url).scheme != "https"
                    or urlparse(direct_url).scheme != "https"
                ):
                    print(f"Skipped Openverse {identifier}: missing HTTPS source or media URL.", flush=True)
                    history.remember(
                        "openverse", identifier, status="rejected",
                        reason="Source page or media URL is not HTTPS",
                        policy_version=DISCOVERY_POLICY_VERSION,
                    )
                    history.save()
                    continue

                if clean(item.get("category")).lower() != "music":
                    history.remember(
                        "openverse", identifier, status="rejected",
                        reason="Indexed category is not music",
                        policy_version=DISCOVERY_POLICY_VERSION,
                    )
                    history.save()
                    continue
                filetype = clean(item.get("filetype")).lower().lstrip(".")
                if filetype not in SUPPORTED_FORMATS:
                    history.remember(
                        "openverse", identifier, status="rejected",
                        reason=f"Unsupported audio filetype: {filetype or 'missing'}",
                        policy_version=DISCOVERY_POLICY_VERSION,
                    )
                    history.save()
                    continue
                try:
                    duration_ms = int(item.get("duration") or 0)
                except (TypeError, ValueError):
                    duration_ms = 0
                seconds = duration_ms / 1000.0
                if not MIN_SECONDS <= seconds <= MAX_SECONDS:
                    history.remember(
                        "openverse", identifier, status="rejected",
                        reason=f"Indexed duration outside {MIN_SECONDS}-{MAX_SECONDS}s: {seconds:.1f}s",
                        policy_version=DISCOVERY_POLICY_VERSION,
                    )
                    history.save()
                    continue
                try:
                    size = int(item.get("filesize") or 0)
                except (TypeError, ValueError):
                    size = 0
                if size > MAX_BYTES:
                    history.remember(
                        "openverse", identifier, status="rejected",
                        reason=f"Indexed file size exceeds {MAX_BYTES} bytes",
                        policy_version=DISCOVERY_POLICY_VERSION,
                    )
                    history.save()
                    continue

                tags = tag_names(item.get("tags"))
                religious_terms = religious_metadata_matches(
                    title, creator, tags, item.get("genres"),
                    item.get("description"), item.get("attribution"),
                )
                if religious_terms:
                    history.remember(
                        "openverse", identifier, title=title, creator=creator,
                        page_url=landing_url, media_url=direct_url, query=query_label,
                        status="rejected",
                        reason="Clearly religious metadata excluded: " + ", ".join(religious_terms),
                        policy_version=DISCOVERY_POLICY_VERSION,
                    )
                    history.save()
                    continue
                has_vocal, has_instrument = has_vocal_and_instrument_tags(tags)
                if not has_vocal:
                    history.remember(
                        "openverse", identifier, status="rejected",
                        reason="No vocal/singing metadata signal; not downloaded as a song candidate",
                        policy_version=DISCOVERY_POLICY_VERSION,
                    )
                    history.save()
                    continue
                if not has_instrument:
                    print(
                        f"Openverse {identifier}: vocal metadata found but no instrument tags; "
                        "retaining for audio triage and human listening instead of a false-negative hard reject.",
                        flush=True,
                    )

                filename = safe_filename(title, filetype)
                target = DEST / f"openverse_{identifier[:12]}_{filename}"
                if target.exists():
                    continue

                try:
                    data = request_bytes(direct_url, DOWNLOAD_TIMEOUT, referer=landing_url)
                    if not data or len(data) > MAX_BYTES:
                        raise ValueError("Audio download empty or exceeds size limit")
                    target.write_bytes(data)
                    actual_duration = duration_seconds(target)
                    if not MIN_SECONDS <= actual_duration <= MAX_SECONDS:
                        raise ValueError(f"Downloaded duration outside limits: {actual_duration:.1f}s")
                    digest = sha256_file(target)
                    digest_match = history.find_match(
                        "openverse", identifier, sha256=digest,
                        policy_version=DISCOVERY_POLICY_VERSION,
                    )
                    if digest_match:
                        target.unlink(missing_ok=True)
                        history.remember(
                            "openverse", identifier, title=title, creator=creator,
                            page_url=landing_url, media_url=direct_url, sha256=digest,
                            query=query, status="duplicate",
                            reason="Audio bytes match a recording already discovered from another source or run",
                            duplicate_of=digest_match,
                            policy_version=DISCOVERY_POLICY_VERSION,
                        )
                        history.save()
                        print(f"Skipped Openverse {identifier}: audio hash already exists as {digest_match}.", flush=True)
                        continue
                    if digest in seen_hashes:
                        target.unlink(missing_ok=True)
                        history.remember(
                            "openverse", identifier, title=title, creator=creator,
                            page_url=landing_url, media_url=direct_url, sha256=digest,
                            query=query, status="duplicate",
                            reason="Duplicate SHA-256 in the current candidate manifest",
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

                    candidate = {
                        "title": title,
                        "artist": creator,
                        "performer_verified": False,
                        "attributed_creator": creator,
                        "discovery_source": "Openverse",
                        "discovery_query": query,
                        "discovery_lane_hint": {
                            **ROUTE_HINTS.get(query, {}),
                            "classification_confirmed": False,
                        },
                        "discovery_tags": tags,
                        "page_url": landing_url,
                        "direct_url": direct_url,
                        "license": license_name,
                        "license_url": license_url,
                        "duration_seconds": round(actual_duration, 2),
                        "sha256": digest,
                        "openverse_id": identifier,
                        "openverse_provider": clean(item.get("provider")),
                        "openverse_attribution": clean(item.get("attribution")),
                        "genres": item.get("genres", []),
                        "audio_screening": screening,
                        "screening_role": "triage_only_not_an_approval_decision",
                        "human_listening_required": True,
                        "reference_matching": "package_query_lane_only; genre and vocal profile require human confirmation after listening",
                        "approval_status": "UNREVIEWED - DO NOT PUBLISH",
                    }
                    candidate["metadata_evidence"] = evaluate_candidate_metadata(candidate)
                    manifest[target.name] = candidate
                    save_manifest(manifest)
                    seen_hashes.add(digest)
                    history.remember(
                        "openverse", identifier, title=title, creator=creator,
                        page_url=landing_url, media_url=direct_url, sha256=digest,
                        query=query_label, status="candidate",
                        reason="Downloaded and quarantined for owner listening review",
                        policy_version=DISCOVERY_POLICY_VERSION,
                    )
                    history.save()
                    added += 1
                    added_in_route += 1
                    print(
                        f"Quarantined Openverse {added}/{MAX_NEW_CANDIDATES}: {title} "
                        f"({actual_duration / 60:.2f} min; license={license_code}; "
                        f"audio-check={screening.get('status')}).",
                        flush=True,
                    )
                except Exception as exc:
                    target.unlink(missing_ok=True)
                    history.remember(
                        "openverse", identifier, title=title, creator=creator,
                        page_url=landing_url, media_url=direct_url, query=query,
                        status="retryable" if isinstance(exc, (urllib.error.URLError, TimeoutError, OSError, subprocess.TimeoutExpired)) else "rejected",
                        reason=f"Download/processing failure: {type(exc).__name__}: {exc}",
                        policy_version=DISCOVERY_POLICY_VERSION,
                    )
                    history.save()
                    print(f"Skipped Openverse {identifier}: {type(exc).__name__}: {exc}", flush=True)

            if stop_source:
                print("Openverse rate limit reached; ending this source and continuing to the fallback source.", flush=True)
                break
            if stop_query:
                break

        if stop_source:
            break

        if new_in_query == 0:
            empty_queries += 1
            print(
                f"Openverse {search_field} route '{query}' produced no unseen IDs "
                f"({empty_queries}/{MAX_EMPTY_QUERIES} empty queries in a row).",
                flush=True,
            )
            if empty_queries >= MAX_EMPTY_QUERIES:
                print(
                    "Openverse has no fresh results across consecutive search routes; "
                    "stopping this source so the workflow can continue to ccMixter.",
                    flush=True,
                )
                break
        else:
            empty_queries = 0
            print(
                f"Openverse query '{query}' found {new_in_query} unseen source IDs "
                f"and quarantined {added} candidate(s) so far.",
                flush=True,
            )

    save_manifest(manifest)
    history.save()
    elapsed = time.monotonic() - started
    print(
        f"Openverse discovery finished in {elapsed:.1f}s: {added} new candidates "
        f"from {checks} previously-unseen API results; empty query routes={empty_queries}. "
        f"Persistent history now stores "
        f"{len(history.records)} unique source records. All candidates remain unapproved; "
        "verify original source license and the exact recording before publication.",
        flush=True,
    )


if __name__ == "__main__":
    main()
