"""Build a 15+ minute compilation from explicitly approved vocal songs with backing.

This module never treats discovered files as approved. Every selected track must
be listed in songs/approved_tracks.json and pass playlist_intelligence checks.
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

import used_tracks
import visuals
from playlist_intelligence import build_playlist_report
from music_packages import package_label

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "output"
ASSET_DIR = ROOT / "assets"
TEMP_DIR = OUT_DIR / "normalized_audio"
DEFAULT_TARGET_SECONDS = 15 * 60
WIDTH, HEIGHT, FPS = 1920, 1080, 25


def run(command: list[str], *, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        command, check=True, text=True,
        capture_output=capture,
    )


def probe_media(path: Path) -> dict[str, Any]:
    result = run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,codec_name,width,height,sample_rate,channels,duration,avg_frame_rate,pix_fmt",
        "-of", "json", str(path),
    ], capture=True)
    payload = json.loads(result.stdout)
    streams = payload.get("streams", [])
    duration = float(payload.get("format", {}).get("duration", 0) or 0)
    return {"duration_seconds": duration, "streams": streams}


def format_timestamp(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def make_cover(tracks: list[dict[str, Any]], duration_seconds: float) -> Path:
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (WIDTH, HEIGHT), (8, 13, 29))
    draw = ImageDraw.Draw(image)

    # Decorative audio bars; the live waveform is rendered by FFmpeg.
    bars = [90, 150, 220, 310, 420, 520, 390, 280, 470, 560, 430, 300,
            180, 360, 490, 570, 410, 260, 350, 500, 390, 210, 130, 290]
    base_y = 790
    for index, height in enumerate(bars):
        x = 145 + index * 68
        draw.rounded_rectangle(
            (x, base_y - height, x + 30, base_y),
            radius=12,
            fill=(65, 170 + (index % 3) * 15, 235),
        )

    try:
        title_font = ImageFont.truetype("DejaVuSans-Bold.ttf", 100)
        subtitle_font = ImageFont.truetype("DejaVuSans.ttf", 40)
        detail_font = ImageFont.truetype("DejaVuSans.ttf", 30)
    except OSError:
        title_font = subtitle_font = detail_font = ImageFont.load_default()

    draw.text((135, 170), "AI SONG STUDIO", font=title_font, fill=(245, 249, 255))
    package_id = str(tracks[0].get("package_id", "unknown")) if tracks else "unknown"
    subtitle = package_label(package_id).upper()
    draw.text(
        (145, 310),
        subtitle,
        font=subtitle_font,
        fill=(160, 205, 235),
    )
    minutes = int(duration_seconds // 60)
    draw.text(
        (145, 900),
        f"{len(tracks)} APPROVED TRACKS   |   {minutes}+ MINUTES",
        font=detail_font,
        fill=(210, 222, 238),
    )
    path = ASSET_DIR / "compilation_cover.png"
    image.save(path)
    return path


def normalize_tracks(tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    shutil.rmtree(TEMP_DIR, ignore_errors=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    normalized: list[dict[str, Any]] = []

    for index, track in enumerate(tracks, start=1):
        source = ROOT / track["path"]
        target = TEMP_DIR / f"track_{index:03d}.mp3"
        run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(source), "-vn",
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame",
            "-b:a", "192k", str(target),
        ])
        facts = probe_media(target)
        if not any(s.get("codec_type") == "audio" for s in facts["streams"]):
            raise RuntimeError(f"Normalized track has no audio stream: {source.name}")
        if facts["duration_seconds"] <= 0:
            raise RuntimeError(f"Invalid normalized duration: {source.name}")
        normalized.append({
            **track,
            "normalized_path": target,
            "duration_seconds": facts["duration_seconds"],
        })
    return normalized


def write_concat_file(tracks: list[dict[str, Any]]) -> Path:
    concat_path = OUT_DIR / "concat.txt"
    with concat_path.open("w", encoding="utf-8") as handle:
        for track in tracks:
            safe_path = str(Path(track["normalized_path"]).resolve()).replace("'", "'\\''")
            handle.write(f"file '{safe_path}'\n")
    return concat_path


def validate_video(path: Path, minimum_seconds: int) -> dict[str, Any]:
    """Validate the actual MP4 container, streams, duration, and audible signal."""
    if not path.is_file() or path.stat().st_size < 100_000:
        raise RuntimeError("Output MP4 is missing or unexpectedly small.")

    facts = probe_media(path)
    video_streams = [s for s in facts["streams"] if s.get("codec_type") == "video"]
    audio_streams = [s for s in facts["streams"] if s.get("codec_type") == "audio"]
    if len(video_streams) != 1 or len(audio_streams) != 1:
        raise RuntimeError(
            "MP4 must contain exactly one video stream and one audio stream "
            f"(found {len(video_streams)} video, {len(audio_streams)} audio)."
        )

    video = video_streams[0]
    audio = audio_streams[0]
    if video.get("width") != WIDTH or video.get("height") != HEIGHT:
        raise RuntimeError(
            f"Unexpected video resolution: {video.get('width')}x{video.get('height')}"
        )
    if video.get("codec_name") != "h264":
        raise RuntimeError(f"Expected H.264 video, found {video.get('codec_name')}.")
    if video.get("pix_fmt") != "yuv420p":
        raise RuntimeError(f"Expected yuv420p pixel format, found {video.get('pix_fmt')}.")

    frame_rate = video.get("avg_frame_rate")
    if frame_rate and "/" in frame_rate:
        numerator, denominator = (int(part) for part in frame_rate.split("/", 1))
        actual_fps = numerator / denominator if denominator else 0
        if abs(actual_fps - FPS) > 0.01:
            raise RuntimeError(f"Expected {FPS} FPS, found {frame_rate}.")

    if audio.get("codec_name") != "aac":
        raise RuntimeError(f"Expected AAC audio, found {audio.get('codec_name')}.")
    if int(audio.get("sample_rate") or 0) != 44100:
        raise RuntimeError(f"Expected 44100 Hz audio, found {audio.get('sample_rate')}.")
    if int(audio.get("channels") or 0) != 2:
        raise RuntimeError(f"Expected stereo audio, found {audio.get('channels')} channels.")

    if facts["duration_seconds"] + 0.5 < minimum_seconds:
        raise RuntimeError(
            f"MP4 duration is {facts['duration_seconds']:.1f}s; "
            f"at least {minimum_seconds}s is required."
        )
    for stream in (video, audio):
        stream_duration = float(stream.get("duration") or 0)
        if stream_duration and abs(stream_duration - facts["duration_seconds"]) > 1.5:
            raise RuntimeError(
                "Audio/video stream duration mismatch: "
                f"stream={stream_duration:.2f}s, container={facts['duration_seconds']:.2f}s."
            )

    # Decode the complete video and audio before declaring technical QA passed.
    run([
        "ffmpeg", "-hide_banner", "-v", "error", "-xerror",
        "-i", str(path), "-map", "0:v:0", "-map", "0:a:0",
        "-f", "null", "-",
    ], capture=True)

    volume = run([
        "ffmpeg", "-hide_banner", "-i", str(path), "-vn",
        "-af", "volumedetect", "-f", "null", "-",
    ], capture=True).stderr
    max_match = re.search(r"max_volume: (-?[0-9.]+) dB", volume)
    mean_match = re.search(r"mean_volume: (-?[0-9.]+) dB", volume)
    if not max_match or not mean_match:
        raise RuntimeError("Could not verify peak and average audio levels; refusing validation.")
    max_volume = float(max_match.group(1))
    mean_volume = float(mean_match.group(1))
    if max_volume <= -55 or mean_volume <= -45:
        raise RuntimeError(
            f"Output audio is silent or nearly silent "
            f"(peak {max_volume} dB, mean {mean_volume} dB)."
        )

    return {
        "file": str(path.relative_to(ROOT)),
        "size_bytes": path.stat().st_size,
        "duration_seconds": facts["duration_seconds"],
        "resolution": f"{video.get('width')}x{video.get('height')}",
        "frame_rate": frame_rate or "unknown",
        "pixel_format": video.get("pix_fmt"),
        "video_codec": video.get("codec_name"),
        "audio_codec": audio.get("codec_name"),
        "audio_sample_rate": int(audio.get("sample_rate") or 0),
        "audio_channels": int(audio.get("channels") or 0),
        "audio_streams": len(audio_streams),
        "max_volume_db": max_volume,
        "mean_volume_db": mean_volume,
        "technical_validation": "passed",
        "content_validation": (
            "Requires listening review; FFprobe and volume checks cannot prove "
            "that recordings are genuine songs or have instrumental backing."
        ),
    }

FADE_SECONDS = 5


def closest_fit(tracks: list[dict[str, Any]], target_seconds: int) -> list[dict[str, Any]]:
    """Smallest set of whole tracks reaching the target, so the final trim is minimal."""
    if len(tracks) > 20:
        raise ValueError("closest_fit is exhaustive and limited to 20 tracks")
    sets = (
        combo for size in range(1, len(tracks) + 1)
        for combo in itertools.combinations(tracks, size)
    )
    # Half a second of headroom covers measurement differences after re-encoding.
    fitting = [c for c in sets if sum(t["duration_seconds"] for t in c) >= target_seconds + 0.5]
    if not fitting:
        raise ValueError("Not enough approved audio for the exact target duration")
    return list(min(fitting, key=lambda c: sum(t["duration_seconds"] for t in c)))


def render_video(tracks: list[dict[str, Any]], target_seconds: int, exact: bool = False) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Keep the previous validated MP4 untouched until a new render passes QA.
    output = OUT_DIR / "song_compilation.pending.mp4"
    output.unlink(missing_ok=True)

    normalized = normalize_tracks(tracks)
    total_seconds = sum(float(item["duration_seconds"]) for item in normalized)
    if total_seconds < target_seconds:
        raise RuntimeError(
            f"Only {total_seconds / 60:.2f} minutes remain after normalization; "
            f"{target_seconds / 60:.2f} minutes are required. No looping is allowed."
        )

    fade: list[str] = []
    if exact:
        last_start = total_seconds - float(normalized[-1]["duration_seconds"])
        if last_start >= target_seconds:
            raise RuntimeError("Trimming would drop a credited track entirely.")
        total_seconds = float(target_seconds)
        fade = ["-af", f"afade=t=out:st={target_seconds - FADE_SECONDS}:d={FADE_SECONDS}"]

    make_cover(normalized, total_seconds)
    concat_path = write_concat_file(normalized)
    segments = render_scenes(normalized, total_seconds)
    scene_list = TEMP_DIR / "scenes.txt"
    scene_list.write_text("".join(f"file '{path.name}'\n" for path in segments), encoding="utf-8")
    # The limiter keeps AAC peaks below full scale.
    audio_filter = ",".join(["alimiter=limit=0.84:level=false", *fade])
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "concat", "-safe", "0", "-i", str(scene_list),
        "-f", "concat", "-safe", "0", "-i", str(concat_path),
        "-map", "0:v", "-map", "1:a", "-c:v", "copy",
        "-af", audio_filter, "-t", f"{total_seconds:.3f}",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart", str(output),
    ])
    return output


def render_scenes(tracks: list[dict[str, Any]], total_seconds: float) -> list[Path]:
    """One faded scene per song; frame boundaries are cumulative so nothing drifts."""
    segments: list[Path] = []
    elapsed, done = 0.0, 0
    for index, track in enumerate(tracks, start=1):
        elapsed += float(track["duration_seconds"])
        end = round(min(elapsed, total_seconds) * FPS)
        frames, done = end - done, end
        image = TEMP_DIR / f"scene_{index:03d}.png"
        segment = TEMP_DIR / f"scene_{index:03d}.mp4"
        wave = visuals.scene(track, index, len(tracks), image)
        fade_length = min(1.0, frames / FPS / 4)
        graph = (
            f"[1:a]showwaves=s=1640x230:mode=cline:rate={FPS}:colors={wave},"
            "format=rgba,colorkey=0x000000:0.01:0.0[wave];"
            "[0:v][wave]overlay=(W-w)/2:660,"
            f"fade=t=in:st=0:d={fade_length:.2f},"
            f"fade=t=out:st={frames / FPS - fade_length:.2f}:d={fade_length:.2f},"
            "format=yuv420p[v]"
        )
        run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-loop", "1", "-framerate", str(FPS), "-i", str(image),
            "-i", str(track["normalized_path"]),
            "-filter_complex", graph, "-map", "[v]", "-frames:v", str(frames),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", str(segment),
        ])
        segments.append(segment)
    return segments


def write_tracklist(tracks: list[dict[str, Any]]) -> None:
    package_id = str(tracks[0].get("package_id", "unknown")) if tracks else "unknown"
    lines = [
        "AI SONG STUDIO — TRACKLIST",
        "PACKAGE: " + package_label(package_id),
        "",
    ]
    cursor = 0.0
    for index, track in enumerate(tracks, start=1):
        duration = float(track["duration_seconds"])
        lines.append(
            f"{format_timestamp(cursor)}  {track.get('title', 'Untitled')} "
            f"— {track.get('artist', 'Artist not listed')}"
        )
        cursor += duration
    (OUT_DIR / "tracklist.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_description(tracks: list[dict[str, Any]], validation: dict[str, Any]) -> None:
    package_id = str(tracks[0].get("package_id", "unknown")) if tracks else "unknown"
    lines = [
        "Enjoy this AI Song Studio compilation.",
        f"Music package: {package_label(package_id)} ({package_id}).",
        "All tracks in this video belong to this single owner-reviewed genre/vocal package.",
        "",
        "Track credits and licenses:",
    ]
    cursor = 0.0
    for track in tracks:
        lines.append(
            f"- {format_timestamp(cursor)} {track.get('title', 'Untitled')} "
            f"— {track.get('artist', 'Artist not listed')} | "
            f"Source: {track.get('source_url', '')} | "
            f"License: {track.get('license', '')} | "
            f"License URL: {track.get('license_url', '')}"
        )
        attribution = str(track.get("attribution_text", "")).strip()
        if attribution:
            lines.append(f"  Attribution: {attribution}")
        cursor += float(track["duration_seconds"])
    if cursor > validation["duration_seconds"] + 0.5:
        lines.append("Changes: loudness normalized; the final track is shortened with a fade-out.")
    else:
        lines.append("Changes: loudness normalized.")
    lines += [
        "",
        ("Tracks were selected automatically from source licence metadata; no person has "
         "listened to them or verified the rights."
         if any(track.get("approval_mode") for track in tracks)
         else "Tracks were selected from a human-reviewed approval manifest."),
        "Verify the exact recording and composition rights and Content ID status before publishing.",
        f"Technical output duration: {validation['duration_seconds']:.1f} seconds.",
    ]
    (OUT_DIR / "description.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a reviewed music compilation.")
    parser.add_argument("--target-seconds", type=int, default=DEFAULT_TARGET_SECONDS)
    parser.add_argument("--package", default="auto",
                        help="One package ID (genre__vocal_profile), or auto to select one complete package.")
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--record-used", metavar="LABEL",
                        help="After a successful build, mark its songs as used.")
    parser.add_argument("--exact-seconds", type=int, default=None,
                        help="Produce exactly this duration, fading out the last track.")
    args = parser.parse_args(argv)
    if args.exact_seconds is not None:
        args.target_seconds = args.exact_seconds
    if args.target_seconds <= 0:
        parser.error("--target-seconds must be greater than zero")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = build_playlist_report(ROOT, target_seconds=args.target_seconds, package=args.package)
    report_data = {
        "status": report.status,
        "target_seconds": report.target_seconds,
        "selected_duration_seconds": report.selected_duration_seconds,
        "selected_package_id": (report.selected[0].get("package_id") if report.selected else ""),
        "selected": report.selected,
        "rejected": report.rejected,
        "notes": report.notes,
    }
    (OUT_DIR / "playlist_preflight.json").write_text(
        json.dumps(report_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"Playlist preflight: {report.status}; "
        f"{report.selected_duration_seconds / 60:.2f} minutes available."
    )

    if report.status != "ready":
        for issue in report.rejected:
            print(f"- {issue.get('track_id', '*')}: {issue.get('reason', 'Rejected')}")
        missing = max(0.0, report.target_seconds - report.selected_duration_seconds) / 60
        print(f"No MP4 was produced. Approve at least {missing:.1f} more minutes of new songs.")
        return 1
    if args.preflight_only:
        print("Preflight passed. Rendering was not requested.")
        return 0

    tracks = report.selected
    try:
        exact = args.exact_seconds is not None
        if exact:
            available = build_playlist_report(ROOT, target_seconds=10**9, package=args.package).selected
            tracks = closest_fit(available, args.exact_seconds)
        video = render_video(tracks, args.target_seconds, exact)
        normalized_for_credits = []
        for index, item in enumerate(tracks, start=1):
            target = TEMP_DIR / f"track_{index:03d}.mp3"
            duration = probe_media(target)["duration_seconds"]
            normalized_for_credits.append({**item, "duration_seconds": duration})
        validation = validate_video(video, args.target_seconds)
        if exact and abs(validation["duration_seconds"] - args.exact_seconds) > 0.5:
            raise RuntimeError(f"Duration is {validation['duration_seconds']:.2f}s, not {args.exact_seconds}s.")

        # Prepare credits and publication files before replacing the previous MP4.
        write_tracklist(normalized_for_credits)
        write_description(normalized_for_credits, validation)
        visuals.publish_files(OUT_DIR, normalized_for_credits, validation["duration_seconds"])
        shutil.copyfile(ASSET_DIR / "compilation_cover.png", OUT_DIR / "compilation_cover.png")

        # Promote only after all video and metadata preparation succeeds.
        final_video = OUT_DIR / "song_compilation.mp4"
        os.replace(video, final_video)
        video = final_video
        validation["file"] = str(video.relative_to(ROOT))
        if args.record_used:
            used_tracks.record(ROOT, normalized_for_credits, args.record_used)
        (OUT_DIR / "validation.json").write_text(
            json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"Created and technically validated: {video}")
        print(f"Duration: {validation['duration_seconds']:.2f} seconds")
        print("Content still requires human listening review before publication.")
        return 0
    except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError) as exc:
        print(f"Build failed: {exc}", file=sys.stderr)
        (OUT_DIR / "validation.json").write_text(
            json.dumps({"technical_validation": "failed", "error": str(exc)}, indent=2),
            encoding="utf-8",
        )
        return 1
    finally:
        shutil.rmtree(TEMP_DIR, ignore_errors=True)
        (OUT_DIR / "concat.txt").unlink(missing_ok=True)
        (OUT_DIR / "song_compilation.pending.mp4").unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
