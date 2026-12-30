"""Validate approved audio and plan a diverse, non-repeating playlist.

This module is intentionally conservative: technical metadata cannot prove that
an audio file is a song. A track must carry explicit human-review and rights
approval in songs/approved_tracks.json before it can enter a plan.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

SUPPORTED_AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".flac"}
DEFAULT_TARGET_SECONDS = 20 * 60 + 1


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
    duration_seconds: float
    sha256: str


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
    host = (urlsplit(source_url).hostname or "").lower()
    return host or f"unidentified-source:{track_id}"


def _canonical_source_url(value: str) -> str:
    """Normalize a source page URL so tracking/query variants cannot bypass dedupe."""
    parts = urlsplit(str(value or "").strip())
    if not parts.scheme or not parts.hostname:
        return ""
    host = parts.hostname.lower()
    port = parts.port
    netloc = host if port is None or (parts.scheme.lower(), port) in {("http", 80), ("https", 443)} else f"{host}:{port}"
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), netloc, path, "", ""))


def _identity_text(value: str) -> str:
    """Normalize human-entered title/performer strings for conservative dedupe."""
    normalized = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return " ".join("".join(char if char.isalnum() else " " for char in normalized).split())


def _recording_identity(title: str, artist: str) -> tuple[str, str] | None:
    normalized_title = _identity_text(title)
    normalized_artist = _identity_text(artist)
    if not normalized_title or not normalized_artist:
        return None
    return normalized_title, normalized_artist


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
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
    if record.get("rights_verified") is not True:
        raise ValueError("Recording/composition rights are not marked verified")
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

    title = str(record.get("title", "")).strip()
    artist = str(record.get("artist", "")).strip()
    source_url = str(record.get("source_url", "")).strip()
    license_name = str(record.get("license", "")).strip()
    license_url = str(record.get("license_url", "")).strip()
    if not all((title, artist, source_url, license_name, license_url)):
        raise ValueError("Missing title, artist, source URL, license, or license URL")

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
        duration_seconds=duration,
        sha256=sha256_file(path),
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
) -> PlaylistReport:
    root = root.resolve()
    manifest_path = manifest_path or (root / "songs" / "approved_tracks.json")
    if target_seconds <= 0:
        raise ValueError("target_seconds must be positive")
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
    seen_source_pages: dict[str, str] = {}
    seen_recording_identities: dict[tuple[str, str], str] = {}
    seen_paths: set[str] = set()
    seen_ids: set[str] = set()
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

            source_identity = _canonical_source_url(track.source_url)
            if source_identity and source_identity in seen_source_pages:
                raise ValueError(
                    "Duplicate source recording page matches track "
                    f"{seen_source_pages[source_identity]}"
                )

            recording_identity = _recording_identity(track.title, track.artist)
            if recording_identity and recording_identity in seen_recording_identities:
                raise ValueError(
                    "Duplicate song title and performer identity matches track "
                    f"{seen_recording_identities[recording_identity]}"
                )

            seen_ids.add(track.track_id)
            seen_paths.add(track.path)
            seen_hashes[track.sha256] = track.track_id
            if source_identity:
                seen_source_pages[source_identity] = track.track_id
            if recording_identity:
                seen_recording_identities[recording_identity] = track.track_id
            approved.append(track)
        except Exception as exc:
            rejected.append({"track_id": track_id, "reason": str(exc)})

    available = sum(track.duration_seconds for track in approved)
    if available < target_seconds:
        return PlaylistReport(
            status="insufficient_music",
            target_seconds=target_seconds,
            selected_duration_seconds=available,
            selected=[asdict(track) for track in approved],
            rejected=rejected,
            notes=[
                f"Only {available / 60:.2f} minutes of unique approved audio are available; "
                f"{target_seconds / 60:.2f} minutes are required.",
                "No track is repeated to fill the duration.",
            ],
        )

    selected = _choose_diverse(approved, target_seconds)
    total = sum(track.duration_seconds for track in selected)
    return PlaylistReport(
        status="ready",
        target_seconds=target_seconds,
        selected_duration_seconds=total,
        selected=[asdict(track) for track in selected],
        rejected=rejected,
        notes=[
            "Each selected track is unique by file SHA-256, normalized source page, and normalized title/performer identity.",
            "Artist and source diversity are used as playlist preferences, not as proof of song quality.",
            "Human approval and declared rights are required; technical checks cannot prove that audio is a song.",
        ],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Preflight an approved 20+ minute music playlist.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--target-seconds", type=int, default=DEFAULT_TARGET_SECONDS)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args()

    report = build_playlist_report(args.root, args.manifest, args.target_seconds)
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
