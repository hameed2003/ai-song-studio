"""Validate approved audio and plan a diverse, non-repeating playlist.

This module is intentionally conservative: technical metadata cannot prove that
an audio file is a song. A track must carry explicit human-review and rights
approval in songs/approved_tracks.json before it can enter a plan.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlparse

import used_tracks
from music_packages import package_id_for, parse_package_id, package_label
from content_preferences import has_religious_metadata

SUPPORTED_AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".flac"}
DEFAULT_TARGET_SECONDS = 15 * 60


@dataclass
class Track:
    track_id: str
    path: str
    title: str
    artist: str
    source_url: str
    source_group: str
    license: str
    license_url: str
    content_type: str
    english_vocals_confirmed: bool
    non_religious_content_confirmed: bool
    music_genre: str
    vocal_profile: str
    package_id: str
    duration_seconds: float
    sha256: str
    attribution_text: str = ""
    approval_mode: str = ""
    audio_fingerprint: str = ""


@dataclass
class PlaylistReport:
    status: str
    target_seconds: int
    selected_duration_seconds: float
    selected: list[dict]
    rejected: list[dict]
    notes: list[str]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def probe_audio(path: Path, ffprobe: str = "ffprobe") -> dict:
    """Return duration and stream facts; raise when FFprobe cannot verify audio."""
    command = [
        ffprobe, "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,codec_name,sample_rate,channels",
        "-of", "json", str(path),
    ]
    completed = subprocess.run(command, check=True, capture_output=True, text=True)
    payload = json.loads(completed.stdout)
    streams = payload.get("streams", [])
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    if not audio_streams:
        raise ValueError("No audio stream found")
    duration = float(payload.get("format", {}).get("duration", 0))
    if duration <= 0:
        raise ValueError("Invalid or missing media duration")
    return {
        "duration_seconds": duration,
        "audio_streams": len(audio_streams),
        "audio_codecs": sorted({s.get("codec_name", "unknown") for s in audio_streams}),
        "sample_rates": sorted({s.get("sample_rate", "unknown") for s in audio_streams}),
        "channels": sorted({s.get("channels", 0) for s in audio_streams}),
    }


def _source_group(source_url: str, track_id: str) -> str:
    host = (urlparse(source_url).hostname or "").lower()
    return host or f"unidentified-source:{track_id}"


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _commercial_license_allowed(name: str, license_url: str) -> bool:
    """Accept only exact HTTPS CC BY, CC0 or Public Domain Mark licences."""
    parsed = urlparse(str(license_url or "").strip())
    if parsed.scheme != "https" or parsed.hostname != "creativecommons.org":
        return False
    path = parsed.path.rstrip("/")
    label = re.sub(r"\s+", " ", str(name or "").strip().casefold())
    match = re.fullmatch(r"/licenses/by/(2\.0|2\.5|3\.0|4\.0)", path)
    if match:
        return label == "cc by " + match.group(1)
    if path == "/publicdomain/zero/1.0":
        return label in {"cc0", "cc0 1.0"}
    if path == "/publicdomain/mark/1.0":
        return label in {"pdm", "public domain mark", "public domain mark 1.0"}
    return False


def _validate_one(root: Path, record: dict, probe) -> Track:
    track_id = str(record.get("id", "")).strip()
    if not track_id:
        raise ValueError("Missing track id")
    relative = str(record.get("path", "")).strip()
    if not relative:
        raise ValueError("Missing relative path")
    path = (root / relative).resolve()
    human_dir = (root / "songs" / "human").resolve()
    if not _inside(path, human_dir):
        raise ValueError("Track path must be inside songs/human")
    if path.suffix.lower() not in SUPPORTED_AUDIO_EXTENSIONS:
        raise ValueError(f"Unsupported audio extension: {path.suffix or '(none)'}")
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError("Audio file is missing or empty")

    if record.get("approved") is not True:
        raise ValueError("Track is not explicitly approved")
    if record.get("human_reviewed") is not True:
        raise ValueError("Track has not been manually reviewed")
    if record.get("english_vocals_confirmed") is not True:
        raise ValueError("English lyrics/vocals were not explicitly confirmed by listening")
    if record.get("non_religious_content_confirmed") is not True:
        raise ValueError("Non-religious content was not explicitly confirmed by listening")
    if has_religious_metadata(
        record.get("title"), record.get("lyrics"), record.get("description"),
        record.get("album"), record.get("genre"), record.get("genres"),
        record.get("music_genre"), record.get("vocal_profile"),
        record.get("discovery_tags"), record.get("source_page_tags"),
        record.get("source_category"), record.get("discovery_category"),
        record.get("categories"), record.get("archive_item_title"),
    ):
        raise ValueError("Clearly religious title/tag/category metadata is excluded")
    if record.get("rights_verified") is not True:
        raise ValueError("Recording/composition rights are not marked verified")
    if record.get("rights_reviewed") is not True:
        raise ValueError("Recording/composition rights have not been explicitly reviewed")
    if not str(record.get("rights_review_basis", "")).strip():
        raise ValueError("A written recording/composition rights-review basis is required")
    if record.get("commercial_use_allowed") is not True:
        raise ValueError("Commercial-use permission is not confirmed")
    if record.get("compilation_redistribution_allowed") is not True:
        raise ValueError("Compilation/redistribution permission is not confirmed")

    content_type = str(record.get("content_type", "")).strip().lower()
    if content_type != "vocal_with_instrumental":
        raise ValueError(
            "Only human-reviewed vocal songs with instrumental backing are accepted; "
            "a cappella, instrumental-only, speech, and unknown content types are excluded"
        )

    if record.get("package_classification_confirmed_by_owner") is not True:
        raise ValueError("Music genre and vocal profile must be confirmed by the owner after listening")
    music_genre = str(record.get("music_genre", "")).strip().lower()
    vocal_profile = str(record.get("vocal_profile", "")).strip().lower()
    expected_package = package_id_for(music_genre, vocal_profile)
    package_id = str(record.get("package_id", "")).strip().lower()
    if package_id != expected_package:
        raise ValueError("Package ID does not match its confirmed genre and vocal profile")

    title = str(record.get("title", "")).strip()
    artist = str(record.get("artist", "")).strip()
    source_url = str(record.get("source_url", "")).strip()
    license_name = str(record.get("license", "")).strip()
    license_url = str(record.get("license_url", "")).strip()
    if not all((title, artist, source_url, license_name, license_url)):
        raise ValueError("Missing title, artist, source URL, license, or license URL")
    if urlparse(source_url).scheme != "https":
        raise ValueError("Source page must use HTTPS")
    if not _commercial_license_allowed(license_name, license_url):
        raise ValueError("License is not an approved commercial-use CC BY/CC0/PDM license")

    media = probe(path)
    duration = float(media["duration_seconds"])
    if duration <= 0:
        raise ValueError("Invalid audio duration")
    return Track(
        track_id=track_id,
        path=relative,
        title=title,
        artist=artist,
        source_url=source_url,
        source_group=_source_group(source_url, track_id),
        license=license_name,
        license_url=license_url,
        content_type=content_type,
        english_vocals_confirmed=True,
        non_religious_content_confirmed=True,
        music_genre=music_genre,
        vocal_profile=vocal_profile,
        package_id=package_id,
        duration_seconds=duration,
        sha256=sha256_file(path),
        attribution_text=str(record.get("attribution_text", "")).strip(),
        approval_mode=str(record.get("approval_mode", "")),
        audio_fingerprint=used_tracks.audio_fingerprint(path),
    )


def _choose_diverse(tracks: list[Track], target_seconds: int) -> list[Track]:
    """Greedy deterministic planner preferring new artists/sources and a close fit."""
    pool = list(tracks)
    chosen: list[Track] = []
    artist_counts: Counter = Counter()
    source_counts: Counter = Counter()
    remaining = float(target_seconds)

    while pool and remaining > 0:
        def score(track: Track):
            enough = track.duration_seconds >= remaining
            fit = (track.duration_seconds - remaining) if enough else -track.duration_seconds
            return (
                artist_counts[track.artist.lower()],
                source_counts[track.source_group],
                0 if enough else 1,
                fit,
                track.track_id,
            )

        best = min(pool, key=score)
        chosen.append(best)
        pool.remove(best)
        artist_counts[best.artist.lower()] += 1
        source_counts[best.source_group] += 1
        remaining -= best.duration_seconds
    return chosen


def build_playlist_report(
    root: Path,
    manifest_path: Path | None = None,
    target_seconds: int = DEFAULT_TARGET_SECONDS,
    probe=probe_audio,
    package: str = "auto",
) -> PlaylistReport:
    root = root.resolve()
    manifest_path = manifest_path or (root / "songs" / "approved_tracks.json")
    if target_seconds <= 0:
        raise ValueError("target_seconds must be positive")
    try:
        requested_package = parse_package_id(package)
    except ValueError as exc:
        return PlaylistReport(
            status="blocked", target_seconds=target_seconds, selected_duration_seconds=0,
            selected=[], rejected=[{"track_id": "*", "reason": str(exc)}], notes=[],
        )
    if not manifest_path.is_file():
        return PlaylistReport(
            status="blocked",
            target_seconds=target_seconds,
            selected_duration_seconds=0,
            selected=[],
            rejected=[{"track_id": "*", "reason": f"Approval manifest not found: {manifest_path}"}],
            notes=["Create songs/approved_tracks.json; do not auto-approve discovery candidates."],
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return PlaylistReport(
            status="blocked", target_seconds=target_seconds, selected_duration_seconds=0,
            selected=[], rejected=[{"track_id": "*", "reason": f"Invalid manifest: {exc}"}], notes=[],
        )
    if not isinstance(manifest, dict):
        return PlaylistReport(
            status="blocked", target_seconds=target_seconds, selected_duration_seconds=0,
            selected=[], rejected=[{"track_id": "*", "reason": "Manifest root must be a JSON object"}],
            notes=[],
        )
    if manifest.get("schema_version") != 1 or not isinstance(manifest.get("tracks"), list):
        return PlaylistReport(
            status="blocked", target_seconds=target_seconds, selected_duration_seconds=0,
            selected=[], rejected=[{"track_id": "*", "reason": "Expected schema_version=1 and a tracks array"}],
            notes=[],
        )

    approved: list[Track] = []
    rejected: list[dict] = []
    seen_hashes: dict[str, str] = {}
    seen_fingerprints: dict[str, str] = {}
    seen_identities: dict[str, str] = {}
    seen_paths: set[str] = set()
    seen_ids: set[str] = set()
    published = used_tracks.keys(used_tracks.load(root))
    for record in manifest["tracks"]:
        if not isinstance(record, dict):
            rejected.append({"track_id": "*", "reason": "Track entry must be an object"})
            continue
        track_id = str(record.get("id", "")).strip() or "*"
        try:
            track = _validate_one(root, record, probe)
            if track.track_id in seen_ids:
                raise ValueError(f"Duplicate track id already listed ({track.track_id})")
            if track.path in seen_paths:
                raise ValueError(f"Duplicate path already listed ({track.path})")
            if track.sha256 in seen_hashes:
                raise ValueError(f"Duplicate audio content matches track {seen_hashes[track.sha256]}")
            identity = used_tracks.identity_key(track.title, track.artist)
            if identity and identity in seen_identities:
                raise ValueError(f"Duplicate title/artist identity matches track {seen_identities[identity]}")
            fingerprint = used_tracks.fingerprint_key(track.audio_fingerprint)
            if fingerprint and fingerprint in seen_fingerprints:
                raise ValueError(f"Duplicate audio fingerprint matches track {seen_fingerprints[fingerprint]}")
            candidate_keys = {
                track.sha256.lower(), track.source_url.lower().rstrip("/"),
                identity, fingerprint,
            } - {""}
            if candidate_keys & published:
                raise ValueError("Already used in an earlier video (hash, source, identity or fingerprint)")
            seen_ids.add(track.track_id)
            seen_paths.add(track.path)
            seen_hashes[track.sha256] = track.track_id
            if identity:
                seen_identities[identity] = track.track_id
            if fingerprint:
                seen_fingerprints[fingerprint] = track.track_id
            approved.append(track)
        except Exception as exc:
            rejected.append({"track_id": track_id, "reason": str(exc)})

    # Never combine different genres or vocal profiles into one compilation.
    package_groups: dict[str, list[Track]] = {}
    for track in approved:
        package_groups.setdefault(track.package_id, []).append(track)

    package_durations = {
        key: sum(track.duration_seconds for track in group)
        for key, group in package_groups.items()
    }
    if requested_package is None:
        complete_packages = [
            key for key, seconds in package_durations.items()
            if seconds >= target_seconds
        ]
        if complete_packages:
            selected_package = max(
                complete_packages,
                key=lambda key: (package_durations[key], key),
            )
        elif package_durations:
            selected_package = max(
                package_durations,
                key=lambda key: (package_durations[key], key),
            )
        else:
            selected_package = ""
    else:
        selected_package = f"{requested_package[0]}__{requested_package[1]}"

    package_tracks = package_groups.get(selected_package, [])
    available = package_durations.get(selected_package, 0.0)
    label = package_label(selected_package) if selected_package else "No owner-classified package"
    other_packages = {
        key: round(seconds / 60, 2)
        for key, seconds in sorted(package_durations.items())
        if key != selected_package
    }
    if available < target_seconds:
        return PlaylistReport(
            status="insufficient_music",
            target_seconds=target_seconds,
            selected_duration_seconds=available,
            selected=[asdict(track) for track in package_tracks],
            rejected=rejected,
            notes=[
                f"Selected package: {label}.",
                f"Only {available / 60:.2f} minutes of unique approved audio exist in this package; "
                f"{target_seconds / 60:.2f} minutes are required.",
                "Other package minutes are kept separate and cannot fill this package.",
                f"Other available packages (minutes): {other_packages}",
                "No track is repeated to fill the duration.",
            ],
        )

    selected = _choose_diverse(package_tracks, target_seconds)
    total = sum(track.duration_seconds for track in selected)
    return PlaylistReport(
        status="ready",
        target_seconds=target_seconds,
        selected_duration_seconds=total,
        selected=[asdict(track) for track in selected],
        rejected=rejected,
        notes=[
            f"Single package only: {label} ({selected_package}).",
            "No other genre or vocal profile can enter this playlist.",
            "Each selected track is unique by SHA-256.",
            "Artist and source diversity are used as playlist preferences, not as proof of song quality.",
            "Human approval and declared rights are required; technical checks cannot prove that audio is a song.",
        ],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Preflight an approved 15+ minute music playlist.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--target-seconds", type=int, default=DEFAULT_TARGET_SECONDS)
    parser.add_argument("--package", default="auto", help="Package ID (genre__vocal_profile) or auto for one complete package")
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args()

    report = build_playlist_report(args.root, args.manifest, args.target_seconds, package=args.package)
    report_path = args.report or (args.root / "output" / "playlist_preflight.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(asdict(report), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Playlist preflight: {report.status}")
    print(f"Unique selected/available duration: {report.selected_duration_seconds / 60:.2f} minutes")
    print(f"Rejected entries: {len(report.rejected)}")
    print(f"Report: {report_path}")
    if report.status != "ready":
        for item in report.rejected[:10]:
            print(f"- {item['track_id']}: {item['reason']}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
