"""Discover commercially usable vocal-music candidates through the Uncommon Ear API.

The API is a discovery index, not a rights guarantor. This adapter only imports
tracks with a verified CC0/CC BY licence, explicit commercial permission,
no ShareAlike condition, and a same-host public original URL. Everything remains
quarantined for full human listening and recording/composition rights review.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from candidate_evidence import evaluate_candidate_metadata
from discovery_history import DiscoveryHistory
from music_packages import search_routes as music_package_search_routes
from content_preferences import religious_metadata_matches
from fetch_human_tracks import (
    allowed_license,
    download,
    duration_seconds,
    is_public_source_host,
)

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "songs" / "candidates"
MANIFEST = DEST / "candidate_manifest.json"
HISTORY_PATH = ROOT / "discovery_history.json"
API = "https://api.uncommonear.com/v1/search"
USER_AGENT = "AI-Song-Studio/2.0 (https://github.com/hameed2003/ai-song-studio)"
POLICY_VERSION = 1
MAX_NEW_CANDIDATES = 24
MAX_TRACK_CHECKS = 80
MAX_PAGES_PER_QUERY = 1
MAX_CANDIDATES_PER_QUERY = 1
MAX_BYTES = 50 * 1024 * 1024
MIN_SECONDS = 60
MAX_SECONDS = 900
RUN_BUDGET_SECONDS = 5 * 60
REQUEST_TIMEOUT = 20
DOWNLOAD_TIMEOUT = 75
ALLOWED_LICENSE_IDS = {"cc0", "cc-by-3.0", "cc-by-4.0"}
PACKAGE_SEARCH_ROUTES = music_package_search_routes()
PROFILE_QUERY_TERMS = {
    "male": "male vocals",
    "female": "female vocals",
    "mixed_duet": "duet vocals",
    "choir": "choir vocals",
}
GENRE_QUERY_TERMS = {
    "pop": "pop",
    "jazz": "jazz",
    "country_western": "country western cowboy",
    "rock": "rock",
    "blues": "blues",
    "soul_rnb": "soul",
    "folk": "folk",
    "hip_hop": "hip hop",
    "electronic_dance": "electronic",
    "reggae": "reggae",
    "latin": "latin",
    "romantic": "romantic love song",
}
# Only valid, catalog-documented Uncommon Ear genre facet IDs are used.
UNCOMMON_GENRE_FILTERS = {
    "jazz": "jazz",
    "rock": "rock",
    "blues": "blues",
    "folk": "folk",
    "hip_hop": "hip-hop",
    "electronic_dance": "electronic",
}


def uncommon_ear_query_for_route(route: dict) -> str:
    """Use a short query; the API recommends short q strings rather than synonym dumps."""
    genre = GENRE_QUERY_TERMS[route["genre"]]
    profile = PROFILE_QUERY_TERMS[route["vocal_profile"]]
    return f"{genre} {profile}"


SEARCH_ROUTES = tuple(
    (uncommon_ear_query_for_route(route), "any")
    for route in PACKAGE_SEARCH_ROUTES
)
ROUTE_HINTS = {
    uncommon_ear_query_for_route(route): route
    for route in PACKAGE_SEARCH_ROUTES
}
MIN_REQUEST_INTERVAL = 3.1  # Stay below the documented 20 requests/minute free-tier limit.
_LAST_REQUEST_AT = 0.0


def clean(value) -> str:
    if isinstance(value, list):
        value = " ".join(str(part) for part in value)
    return re.sub(r"\s+", " ", str(value or "")).strip()


def load_manifest() -> dict:
    if not MANIFEST.exists():
        return {}
    try:
        value = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"Candidate manifest is unreadable; refusing to overwrite it: {exc}"
        ) from exc
    if not isinstance(value, dict):
        raise RuntimeError("Candidate manifest must be an object; refusing to overwrite it")
    return value


def save_manifest(manifest: dict) -> None:
    if not isinstance(manifest, dict):
        raise ValueError("Candidate manifest must be an object")
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    temporary = MANIFEST.with_suffix(MANIFEST.suffix + ".tmp")
    temporary.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(MANIFEST)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_filename(title: str, identifier: str, extension: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", title).strip("._")[:65]
    safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", identifier)[:30]
    suffix = extension.lower() if extension.lower() in {
        ".mp3", ".ogg", ".oga", ".flac", ".wav", ".m4a", ".aac"
    } else ".mp3"
    return f"uncommon_{safe_id}_{stem or 'recording'}{suffix}"


def api_request(params: dict, api_key: str) -> dict:
    global _LAST_REQUEST_AT
    if _LAST_REQUEST_AT:
        wait = MIN_REQUEST_INTERVAL - (time.monotonic() - _LAST_REQUEST_AT)
        if wait > 0:
            time.sleep(wait)

    url = API + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": "Bearer " + api_key,
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            final = urlparse(response.geturl())
            if final.scheme != "https" or final.hostname != "api.uncommonear.com":
                raise ValueError("Unexpected Uncommon Ear API redirect")
            payload = json.loads(response.read().decode("utf-8"))
            _LAST_REQUEST_AT = time.monotonic()
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            retry_after = clean(exc.headers.get("Retry-After"))
            try:
                seconds = max(1, int(retry_after))
            except (TypeError, ValueError):
                seconds = 60
            if seconds > 60:
                raise RuntimeError(
                    f"Uncommon Ear daily/minute rate limit asks for {seconds}s; "
                    "deferring this source and allowing other sources to continue."
                ) from exc
            print(f"Uncommon Ear rate limited; retrying once after {seconds}s.", flush=True)
            time.sleep(seconds)
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
                final = urlparse(response.geturl())
                if final.scheme != "https" or final.hostname != "api.uncommonear.com":
                    raise ValueError("Unexpected Uncommon Ear API redirect")
                payload = json.loads(response.read().decode("utf-8"))
                _LAST_REQUEST_AT = time.monotonic()
        else:
            raise

    if not isinstance(payload, dict) or not isinstance(payload.get("tracks"), list):
        raise ValueError("Unexpected Uncommon Ear search response")
    return payload


def verified_commercial_license(track: dict) -> bool:
    licence = track.get("license") if isinstance(track.get("license"), dict) else {}
    terms = track.get("terms") if isinstance(track.get("terms"), dict) else {}
    license_id = clean(licence.get("id")).lower()
    return (
        license_id in ALLOWED_LICENSE_IDS
        and clean(licence.get("status")).lower() == "verified"
        and terms.get("commercial") is True
        and terms.get("share_alike") is False
        and allowed_license(
            clean(licence.get("name")),
            clean(licence.get("url")),
        )
    )


def original_audio_url(track: dict) -> tuple[str, str] | None:
    """Require a public original file on the same host as its credited source page."""
    direct = urlparse(clean(track.get("original_url")))
    page = urlparse(clean(track.get("source_page")))
    if direct.scheme != "https" or page.scheme != "https":
        return None
    if not is_public_source_host(direct.hostname) or direct.hostname != page.hostname:
        return None
    return direct.geturl(), page.geturl()


def candidate_tags(track: dict) -> dict:
    tags = track.get("tags")
    return tags if isinstance(tags, dict) else {}


def build_search_params(query: str, quality: str = "any", cursor: str | None = None) -> dict:
    """Build documented Uncommon Ear filters while retaining locally checked guardrails."""
    params = {
        "q": query,
        "kind": "music",
        "length": "s,m,l",
        "instrument": "vocals",
        "loops": "false",
        "quality": quality,
        "commercial": "true",
        "share_alike": "false",
        "sort": "best",
        "limit": "50",
        "fields": (
            "id,title,artist,kind,duration_s,tags,license,terms,attribution,"
            "credit_line,source_page,preview_url,original_url,page_url"
        ),
    }
    route = ROUTE_HINTS.get(query)
    if route:
        genre_filter = UNCOMMON_GENRE_FILTERS.get(route["genre"])
        if genre_filter:
            params["genre"] = genre_filter
    if cursor:
        params["cursor"] = cursor
    return params


def query_routes(api_key: str, query: str, quality: str, deadline: float):
    cursor = None
    for page in range(1, MAX_PAGES_PER_QUERY + 1):
        if time.monotonic() >= deadline:
            return
        params = build_search_params(query, quality, cursor)
        payload = api_request(params, api_key)
        tracks = [item for item in payload["tracks"] if isinstance(item, dict)]
        print(
            f"Uncommon Ear '{query}' page {page}: {len(tracks)} tracks "
            f"of {payload.get('total', 'unknown')} indexed.",
            flush=True,
        )
        yield from tracks
        cursor = payload.get("cursor")
        if not cursor:
            return


def main() -> int:
    api_key = clean(os.environ.get("UNCOMMON_EAR_API_KEY"))
    if not api_key:
        print(
            "Uncommon Ear skipped: add UNCOMMON_EAR_API_KEY from a free account "
            "to enable this independent catalog. Other discovery sources continue.",
            flush=True,
        )
        return 0

    DEST.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()
    history = DiscoveryHistory(HISTORY_PATH)
    seeded = history.seed_approved_manifest(ROOT / "approved.json")
    if seeded:
        print(f"Seeded {seeded} existing approvals into discovery history.", flush=True)
    history.save()

    known_hashes = {
        clean(item.get("sha256")).lower()
        for item in manifest.values() if isinstance(item, dict)
    }
    known_hashes.update(
        clean(item.get("sha256")).lower()
        for item in json.loads((ROOT / "approved.json").read_text(encoding="utf-8")).values()
        if isinstance(item, dict)
    )
    added = 0
    checks = 0
    seen_this_run: set[str] = set()
    started = time.monotonic()
    deadline = started + RUN_BUDGET_SECONDS
    counts = {
        "duplicate": 0,
        "license_rejected": 0,
        "no_original": 0,
        "download_failed": 0,
        "duration_rejected": 0,
        "added": 0,
    }

    print(
        "Uncommon Ear discovery started: commercial=true, share_alike=false, "
        "verified CC0/CC BY only, original-file URLs only, human review required.",
        flush=True,
    )

    for query, quality in SEARCH_ROUTES:
        added_for_query = 0
        if added >= MAX_NEW_CANDIDATES or checks >= MAX_TRACK_CHECKS or time.monotonic() >= deadline:
            break
        try:
            tracks = query_routes(api_key, query, quality, deadline)
            for track in tracks:
                if (added >= MAX_NEW_CANDIDATES or checks >= MAX_TRACK_CHECKS
                        or added_for_query >= MAX_CANDIDATES_PER_QUERY
                        or time.monotonic() >= deadline):
                    break
                identifier = clean(track.get("id"))
                if not identifier or identifier in seen_this_run:
                    continue
                seen_this_run.add(identifier)
                title = clean(track.get("title")) or identifier
                artist = clean(track.get("artist")) or "Performer not listed"
                religious_terms = religious_metadata_matches(
                    title, candidate_tags(track), track.get("description"),
                    track.get("genre"), track.get("album"), track.get("tags"),
                )
                if religious_terms:
                    history.remember(
                        "uncommon_ear", identifier, title=title, creator=artist,
                        status="rejected",
                        reason="Clearly religious metadata excluded: " + ", ".join(religious_terms),
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    continue
                page_url = clean(track.get("source_page"))
                catalog_url = clean(track.get("page_url"))
                preview_url = clean(track.get("preview_url"))
                known = history.find_match(
                    "uncommon_ear", identifier,
                    title=title, creator=artist, page_url=page_url,
                    policy_version=POLICY_VERSION,
                )
                if known:
                    counts["duplicate"] += 1
                    continue

                checks += 1
                history.remember(
                    "uncommon_ear", identifier, title=title, creator=artist,
                    page_url=page_url, query=query, status="processing",
                    reason="Catalog entry indexed; licence and original-file checks pending",
                    policy_version=POLICY_VERSION,
                )
                history.save()

                if not verified_commercial_license(track):
                    counts["license_rejected"] += 1
                    history.remember(
                        "uncommon_ear", identifier, status="rejected",
                        reason="No verified CC0/CC BY record with commercial=true and share_alike=false",
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    continue

                try:
                    seconds = float(track.get("duration_s") or 0)
                except (TypeError, ValueError):
                    seconds = 0
                if not MIN_SECONDS <= seconds <= MAX_SECONDS:
                    history.remember(
                        "uncommon_ear", identifier, status="rejected",
                        reason=f"Duration outside {MIN_SECONDS}-{MAX_SECONDS}s: {seconds:.1f}",
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    continue

                audio_source = original_audio_url(track)
                if not audio_source:
                    counts["no_original"] += 1
                    history.remember(
                        "uncommon_ear", identifier, status="rejected",
                        reason=(
                            "No public original file on the same host as the source page; "
                            "preview-only or cross-host media is not imported."
                        ),
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    continue
                direct_url, page_url = audio_source

                if not catalog_url.startswith("https://uncommonear.com/"):
                    catalog_url = ""

                extension = Path(urlparse(direct_url).path).suffix.lower()
                filename = safe_filename(title, identifier, extension)
                target = DEST / filename
                if target.exists():
                    counts["duplicate"] += 1
                    continue

                try:
                    download(direct_url, target, referer=page_url)
                    actual_seconds = duration_seconds(target)
                    if not MIN_SECONDS <= actual_seconds <= MAX_SECONDS:
                        raise ValueError(f"Downloaded duration outside limits: {actual_seconds:.1f}s")
                    digest = sha256_file(target)
                    duplicate = history.find_match(
                        "uncommon_ear", identifier,
                        sha256=digest, media_url=direct_url,
                        policy_version=POLICY_VERSION,
                    )
                    if duplicate or digest in known_hashes:
                        target.unlink(missing_ok=True)
                        counts["duplicate"] += 1
                        history.remember(
                            "uncommon_ear", identifier, title=title, creator=artist,
                            page_url=page_url, media_url=direct_url, sha256=digest,
                            status="duplicate",
                            reason=f"Original audio already exists as {duplicate or 'current manifest'}",
                            duplicate_of=duplicate or "current_manifest",
                            policy_version=POLICY_VERSION,
                        )
                        history.save()
                        continue

                    licence = track.get("license") if isinstance(track.get("license"), dict) else {}
                    terms = track.get("terms") if isinstance(track.get("terms"), dict) else {}
                    candidate = {
                        "title": title,
                        "artist": artist,
                        "performer_confirmed": artist,
                        "performer_verified": False,
                        "attributed_creator": artist,
                        "discovery_source": "Uncommon Ear",
                        "discovery_query": query,
                        "discovery_lane_hint": {
                            **ROUTE_HINTS.get(query, {}),
                            "classification_confirmed": False,
                        },
                        "discovery_tags": candidate_tags(track),
                        "page_url": page_url,
                        "catalog_page_url": catalog_url,
                        "direct_url": direct_url,
                        "preview_url": preview_url,
                        "license": clean(licence.get("name")),
                        "license_url": clean(licence.get("url")),
                        "license_status": clean(licence.get("status")),
                        "api_terms": {
                            "commercial": terms.get("commercial") is True,
                            "share_alike": terms.get("share_alike") is True,
                            "credit": clean(terms.get("credit")),
                        },
                        "attribution": clean(track.get("attribution")),
                        "attribution_text": clean(track.get("credit_line")),
                        "uncommon_ear_id": identifier,
                        "duration_seconds": round(actual_seconds, 2),
                        "sha256": digest,
                        "audio_screening": {
                            "model": "No automated singer/language verdict",
                            "status": "not_run",
                            "reason": "Catalog vocal tags are discovery clues only; listen to the full recording.",
                            "human_review_still_required": True,
                        },
                        "screening_role": "metadata_triage_only",
                        "human_listening_required": True,
                        "approval_status": "UNREVIEWED - DO NOT PUBLISH",
                    }
                    candidate["metadata_evidence"] = evaluate_candidate_metadata(candidate)
                    manifest[target.name] = candidate
                    save_manifest(manifest)
                    known_hashes.add(digest)
                    history.remember(
                        "uncommon_ear", identifier, title=title, creator=artist,
                        page_url=page_url, media_url=direct_url, sha256=digest,
                        query=query, status="candidate",
                        reason="Downloaded original and quarantined for owner listening and rights review",
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    added += 1
                    added_for_query += 1
                    counts["added"] += 1
                    print(
                        f"Quarantined Uncommon Ear {added}/{MAX_NEW_CANDIDATES}: "
                        f"{title} ({actual_seconds / 60:.2f} min; {candidate['license']}).",
                        flush=True,
                    )
                except Exception as exc:
                    target.unlink(missing_ok=True)
                    counts["download_failed"] += 1
                    history.remember(
                        "uncommon_ear", identifier, title=title, creator=artist,
                        page_url=page_url, media_url=direct_url,
                        status="retryable",
                        reason=f"Original download/processing failure: {type(exc).__name__}: {exc}",
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    print(
                        f"Uncommon Ear track {identifier} deferred: "
                        f"{type(exc).__name__}: {exc}",
                        flush=True,
                    )
        except Exception as exc:
            print(
                f"Uncommon Ear query '{query}' failed; rotating to the next route: "
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )
            if "401" in str(exc) or "invalid_api_key" in str(exc):
                print("The Uncommon Ear API key is invalid; skipping only this source.", flush=True)
                break
            continue

    save_manifest(manifest)
    history.save()
    elapsed = time.monotonic() - started
    print(
        f"Uncommon Ear finished in {elapsed:.1f}s: {added} candidates, "
        f"{checks} records checked, counts={json.dumps(counts, sort_keys=True)}.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
