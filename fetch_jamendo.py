"""Optional Jamendo API discovery, disabled unless commercial API use is authorized.

Jamendo states that its API is free for non-commercial use; commercial API use,
including use directed toward advertising revenue, requires separate permission.
A track-level Creative Commons license does not override the API terms. The source
therefore stays disabled until JAMENDO_COMMERCIAL_API_AUTHORIZED is explicitly true.
All downloaded tracks remain quarantined for listening and rights review.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from audio_screening import screen_audio
from discovery_history import DiscoveryHistory
from license_labels import canonical_license_name, normalize_license_url
from music_packages import search_routes as music_package_search_routes
from content_preferences import religious_metadata_matches

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "songs" / "candidates"
MANIFEST = DEST / "candidate_manifest.json"
API = "https://api.jamendo.com/v3.0/tracks/"
USER_AGENT = "AI-Song-Studio/2.0 (https://github.com/hameed2003/ai-song-studio)"
POLICY_VERSION = 2
MAX_CANDIDATES = 24
MAX_CHECKS = 80
MAX_PER_SEARCH_ROUTE = 1
MAX_BYTES = 50 * 1024 * 1024
MIN_SECONDS = 60
MAX_SECONDS = 900
RUN_BUDGET_SECONDS = 7 * 60
REQUEST_TIMEOUT = 25
DOWNLOAD_TIMEOUT = 40
SCREEN_TIMEOUT_SECONDS = 55
PACKAGE_SEARCH_ROUTES = music_package_search_routes()
SEARCH_TERMS = tuple(route["query"] for route in PACKAGE_SEARCH_ROUTES)
ROUTE_HINTS = {route["query"]: route for route in PACKAGE_SEARCH_ROUTES}


def clean(value) -> str:
    if isinstance(value, list):
        value = " ".join(str(x) for x in value)
    return re.sub(r"\s+", " ", str(value or "")).strip()


def explicitly_false(value) -> bool:
    """Accept only an explicit API false value; missing flags fail closed."""
    if value is False or value == 0:
        return True
    return isinstance(value, str) and value.strip().casefold() in {"false", "0"}


def allowed_license(track: dict) -> bool:
    url = clean(track.get("license_ccurl") or track.get("license_url")).lower().rstrip("/")
    normalized = url.replace("http://", "https://", 1) if url.startswith("http://") else url
    allowed_urls = {
        f"https://creativecommons.org/licenses/by/{version}"
        for version in ("2.0", "2.5", "3.0", "4.0")
    }
    if normalized not in allowed_urls:
        return False
    # All three exclusions must be explicitly false; missing metadata is not enough.
    return all(
        explicitly_false(track.get(field))
        for field in ("license_ccnc", "license_ccsa", "license_ccnd")
    )


def commercial_api_authorized(value: str | None) -> bool:
    """Require an explicit owner-set authorization after permission from Jamendo."""
    return str(value or "").strip().casefold() in {"true", "1", "yes"}


def build_search_params(client_id: str, term: str, offset: int) -> dict:
    """Build a documented vocal-track query; use boost, not order, to retain relevance."""
    return {
        "client_id": client_id,
        "format": "json",
        "limit": 100,
        "offset": max(0, int(offset)),
        "search": term,
        "vocalinstrumental": "vocal",
        "durationbetween": f"{MIN_SECONDS}_{MAX_SECONDS}",
        "ccnc": "false",
        "ccsa": "false",
        "ccnd": "false",
        "audiodlformat": "mp32",
        "boost": "popularity_total",
        "include": "licenses,musicinfo",
    }


def request_json(params: dict) -> dict:
    query = urllib.parse.urlencode(params)
    request = urllib.request.Request(
        API + "?" + query,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
        final = urlparse(response.geturl())
        if final.scheme != "https" or final.hostname not in {"api.jamendo.com"}:
            raise ValueError("Unexpected Jamendo API redirect")
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise ValueError("Unexpected Jamendo API response")
    headers = payload.get("headers") if isinstance(payload.get("headers"), dict) else {}
    if headers:
        try:
            api_code = int(headers.get("code", -1))
        except (TypeError, ValueError):
            api_code = -1
        if headers.get("status") != "success" or api_code != 0:
            raise RuntimeError(
                f"Jamendo API error {headers.get('code')}: "
                f"{headers.get('error_message') or 'request was not successful'}"
            )
    return payload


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


def download(url: str, target: Path) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or not (
        parsed.hostname == "jamendo.com" or parsed.hostname.endswith(".jamendo.com")
    ):
        raise ValueError("Audio download URL is not an HTTPS Jamendo host")
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "audio/*,*/*;q=0.5"}
    )
    total = 0
    with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response, target.open("wb") as output:
        final = urlparse(response.geturl())
        if final.scheme != "https" or not (
            final.hostname == "jamendo.com" or (final.hostname or "").endswith(".jamendo.com")
        ):
            raise ValueError("Unexpected Jamendo audio redirect host")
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


def screen_with_timeout(path: Path) -> dict:
    def expired(_signum, _frame):
        raise TimeoutError(f"YAMNet screening exceeded {SCREEN_TIMEOUT_SECONDS}s")
    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(SCREEN_TIMEOUT_SECONDS)
    try:
        return screen_audio(path)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def load_manifest() -> dict:
    if not MANIFEST.exists():
        return {}
    try:
        payload = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Candidate manifest is unreadable; refusing to overwrite: {exc}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("Candidate manifest must be an object")
    return payload


def main() -> None:
    if not commercial_api_authorized(os.environ.get("JAMENDO_COMMERCIAL_API_AUTHORIZED")):
        print(
            "Jamendo source safely skipped: the official API terms allow free API use "
            "for non-commercial purposes; this project may support monetized publishing. "
            "Do not enable this source until Jamendo grants explicit commercial API permission. "
            "A track's CC license does not replace permission to use the API commercially.",
            flush=True,
        )
        return

    client_id = clean(os.environ.get("JAMENDO_CLIENT_ID"))
    if not client_id:
        print(
            "Jamendo source skipped: commercial API authorization is enabled, but "
            "the developer client ID secret JAMENDO_CLIENT_ID is missing.",
            flush=True,
        )
        return

    DEST.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()
    history = DiscoveryHistory(ROOT / "discovery_history.json")
    history.seed_approved_manifest(ROOT / "approved.json")
    history.save()
    started = time.monotonic()
    deadline = started + RUN_BUDGET_SECONDS
    checks = 0
    added = 0
    counts = {"duplicate": 0, "license_reject": 0, "download_disabled": 0, "retryable": 0}
    seen_this_run: set[str] = set()

    print("Jamendo package-lane discovery started using the configured read-only developer client ID.", flush=True)
    for term in SEARCH_TERMS:
        added_for_route = 0
        if added >= MAX_CANDIDATES or checks >= MAX_CHECKS or time.monotonic() >= deadline:
            break
        for offset in (0, 100):
            if added >= MAX_CANDIDATES or checks >= MAX_CHECKS or added_for_route >= MAX_PER_SEARCH_ROUTE or time.monotonic() >= deadline:
                break
            params = build_search_params(client_id, term, offset)
            try:
                payload = request_json(params)
                rows = payload.get("results", [])
                print(f"Jamendo query '{term}' offset={offset}: {len(rows)} results.", flush=True)
            except Exception as exc:
                print(f"Jamendo query '{term}' failed: {type(exc).__name__}: {exc}", flush=True)
                break
            if not rows:
                break

            for track in rows:
                if added >= MAX_CANDIDATES or checks >= MAX_CHECKS or added_for_route >= MAX_PER_SEARCH_ROUTE or time.monotonic() >= deadline:
                    break
                if not isinstance(track, dict):
                    continue
                track_id = clean(track.get("id"))
                if not track_id or track_id in seen_this_run:
                    continue
                seen_this_run.add(track_id)

                known = history.find_match(
                    "jamendo", track_id,
                    title=clean(track.get("name")),
                    creator=clean(track.get("artist_name")),
                    page_url=clean(track.get("shareurl")),
                    media_url=clean(track.get("audiodownload")),
                    policy_version=POLICY_VERSION,
                )
                if known:
                    counts["duplicate"] += 1
                    continue

                checks += 1
                title = clean(track.get("name")) or f"Jamendo {track_id}"
                artist = clean(track.get("artist_name")) or "Artist not listed"
                page_url = clean(track.get("shareurl"))
                direct_url = clean(track.get("audiodownload"))
                musicinfo = track.get("musicinfo") if isinstance(track.get("musicinfo"), dict) else {}
                religious_terms = religious_metadata_matches(
                    title, artist, track.get("album_name"), musicinfo,
                    track.get("lyrics"), track.get("description"),
                )
                if religious_terms:
                    counts["rejected_metadata"] = counts.get("rejected_metadata", 0) + 1
                    history.remember(
                        "jamendo", track_id, title=title, creator=artist,
                        page_url=page_url, media_url=direct_url,
                        query=f"{term}:offset={offset}",
                        status="rejected",
                        reason="Clearly religious metadata excluded: " + ", ".join(religious_terms),
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    continue
                duration = 0.0
                try:
                    duration = float(track.get("duration") or 0)
                except (TypeError, ValueError):
                    pass

                history.remember(
                    "jamendo", track_id, title=title, creator=artist,
                    page_url=page_url, media_url=direct_url,
                    query=f"{term}:offset={offset}",
                    status="processing", reason="Track indexed; license and audio access checked next",
                    policy_version=POLICY_VERSION,
                )

                if not allowed_license(track):
                    counts["license_reject"] += 1
                    history.remember(
                        "jamendo", track_id, status="rejected",
                        reason="Jamendo metadata does not explicitly confirm plain CC BY 3.0/4.0",
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    continue
                downloadable = track.get("audiodownload_allowed") is True or track.get("audiodownload_allowed") == 1
                if not downloadable or not direct_url:
                    counts["download_disabled"] += 1
                    history.remember(
                        "jamendo", track_id, status="rejected",
                        reason="Jamendo did not permit audio download for this track",
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    continue
                if not MIN_SECONDS <= duration <= MAX_SECONDS:
                    history.remember(
                        "jamendo", track_id, status="rejected",
                        reason=f"Track duration outside {MIN_SECONDS}-{MAX_SECONDS}s",
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    continue
                if not page_url.startswith("https://"):
                    history.remember(
                        "jamendo", track_id, status="rejected",
                        reason="Missing HTTPS track attribution page",
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    continue

                filename = re.sub(r"[^A-Za-z0-9._-]+", "_", title).strip("._")[:75] or "jamendo_track"
                target = DEST / f"jamendo_{track_id}_{filename}.mp3"
                if target.exists():
                    counts["duplicate"] += 1
                    continue
                try:
                    download(direct_url, target)
                    actual_duration = duration_seconds(target)
                    if not MIN_SECONDS <= actual_duration <= MAX_SECONDS:
                        raise ValueError(f"Downloaded duration outside limits: {actual_duration:.1f}s")
                    digest = sha256_file(target)
                    duplicate = history.find_match(
                        "jamendo", track_id, sha256=digest, media_url=direct_url,
                        policy_version=POLICY_VERSION,
                    )
                    if duplicate:
                        target.unlink(missing_ok=True)
                        history.remember(
                            "jamendo", track_id, title=title, creator=artist,
                            page_url=page_url, media_url=direct_url, sha256=digest,
                            status="duplicate", duplicate_of=duplicate,
                            reason="Audio hash already exists in discovery history",
                            policy_version=POLICY_VERSION,
                        )
                        counts["duplicate"] += 1
                        history.save()
                        continue

                    try:
                        screening = screen_with_timeout(target)
                    except Exception as exc:
                        screening = {
                            "model": "Google YAMNet / AudioSet",
                            "status": "screening_error",
                            "error": f"{type(exc).__name__}: {exc}",
                            "human_review_still_required": True,
                        }

                    license_url = normalize_license_url(
                        clean(track.get("license_ccurl") or track.get("license_url"))
                    )
                    license_name = canonical_license_name(license_url)
                    if not license_name:
                        raise ValueError("Jamendo licence URL did not normalize to a supported CC BY label")

                    manifest[target.name] = {
                        "title": title,
                        "artist": artist,
                        "performer_verified": False,
                        "attributed_creator": artist,
                        "discovery_source": "Jamendo",
                        "discovery_query": term,
                        "discovery_lane_hint": {
                            key: ROUTE_HINTS.get(term, {}).get(key)
                            for key in ("package_id", "genre", "vocal_profile", "keyword_expansion")
                        } | {"classification_confirmed": False},
                        "page_url": page_url,
                        "direct_url": direct_url,
                        "license": license_name,
                        "license_url": license_url,
                        "duration_seconds": round(actual_duration, 2),
                        "sha256": digest,
                        "jamendo_id": track_id,
                        "album": clean(track.get("album_name")),
                        "musicinfo": musicinfo,
                        "audio_screening": screening,
                        "screening_role": "triage_only_not_an_approval_decision",
                        "human_listening_required": True,
                        "approval_status": "UNREVIEWED - DO NOT PUBLISH",
                    }
                    history.remember(
                        "jamendo", track_id, title=title, creator=artist,
                        page_url=page_url, media_url=direct_url, sha256=digest,
                        status="candidate",
                        reason="Downloaded and quarantined; owner listening and rights review required",
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    added += 1
                    added_for_route += 1
                    print(
                        f"Quarantined Jamendo candidate {added}/{MAX_CANDIDATES}: "
                        f"{title} — {artist} ({actual_duration / 60:.2f} min; "
                        f"YAMNet={screening.get('status')}).",
                        flush=True,
                    )
                except (urllib.error.URLError, TimeoutError, OSError, subprocess.TimeoutExpired) as exc:
                    target.unlink(missing_ok=True)
                    counts["retryable"] += 1
                    history.remember(
                        "jamendo", track_id, title=title, creator=artist,
                        page_url=page_url, media_url=direct_url,
                        status="retryable",
                        reason=f"Temporary download/processing failure: {type(exc).__name__}: {exc}",
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    print(f"Retryable Jamendo failure for {track_id}: {exc}", flush=True)
                except Exception as exc:
                    target.unlink(missing_ok=True)
                    history.remember(
                        "jamendo", track_id, title=title, creator=artist,
                        page_url=page_url, media_url=direct_url,
                        status="rejected",
                        reason=f"Track could not be processed: {type(exc).__name__}: {exc}",
                        policy_version=POLICY_VERSION,
                    )
                    history.save()
                    print(f"Rejected Jamendo track {track_id}: {type(exc).__name__}: {exc}", flush=True)

    history.save()
    elapsed = time.monotonic() - started
    print(
        f"Jamendo finished in {elapsed:.1f}s: {added} candidates quarantined; "
        f"{checks} tracks checked; history={len(history.records)}; "
        f"filters={json.dumps(counts, sort_keys=True)}.",
        flush=True,
    )


if __name__ == "__main__":
    main()
