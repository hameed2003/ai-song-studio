from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFont
from fetch_human_tracks import allowed_license
from content_preferences import has_religious_metadata

ROOT = Path(__file__).resolve().parent
CANDIDATES = ROOT / "songs" / "candidates" / "candidate_manifest.json"
RANKING = ROOT / "output" / "music_quality_report.json"
USED = ROOT / "used_tracks.json"
OUT = ROOT / "output"
WORK = OUT / "new_preview_work"
TARGET_SECONDS = 1200
MIN_QUALITY_SCORE = 55
MAX_BYTES = 80 * 1024 * 1024
MAX_TRACKS_TO_TRY = 30
WIDTH, HEIGHT, FPS = 1920, 1080, 1

def run(args: list[str], capture: bool = False):
    return subprocess.run(args, check=True, text=True, capture_output=capture)

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def norm(value: str) -> str:
    return " ".join(re.findall(r"[\w]+", str(value or "").casefold(), flags=re.UNICODE))

def duration(path: Path) -> float:
    p = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)], capture=True)
    return float(p.stdout.strip())

def probe(path: Path) -> dict:
    p = run(["ffprobe", "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,codec_name,width,height,sample_rate,channels,pix_fmt,avg_frame_rate",
             "-of", "json", str(path)], capture=True)
    return json.loads(p.stdout)

def preview_license_metadata_allowed(item: dict) -> bool:
    """Keep private previews inside known CC BY/CC0/PDM metadata; this is not legal clearance."""
    return allowed_license(
        str(item.get("license") or ""),
        str(item.get("license_url") or ""),
    )


def valid_download_url(url: str) -> bool:
    p = urlparse(url)
    if p.scheme != "https":
        return False
    host = (p.hostname or "").lower()
    return host == "upload.wikimedia.org" or host == "ccmixter.org" or host.endswith(".ccmixter.org")

def download(url: str, target: Path, expected_hash: str = "") -> None:
    if not valid_download_url(url):
        raise ValueError(f"Unsupported source host: {urlparse(url).hostname}")
    req = urllib.request.Request(url, headers={
        "User-Agent": "AI-Song-Studio/1.4 (https://github.com/hameed2003/ai-song-studio; music preview build)",
        "Accept": "audio/*,*/*;q=0.5",
    })
    last_error = None
    for attempt in range(5):
        try:
            total = 0
            with urllib.request.urlopen(req, timeout=120) as response, target.open("wb") as f:
                final = urlparse(response.geturl())
                original_host = (urlparse(url).hostname or "").lower()
                final_host = (final.hostname or "").lower()
                same_wikimedia = original_host == "upload.wikimedia.org" and final_host == "upload.wikimedia.org"
                same_ccmixter = (original_host == "ccmixter.org" or original_host.endswith(".ccmixter.org")) and (final_host == "ccmixter.org" or final_host.endswith(".ccmixter.org"))
                if final.scheme != "https" or not (same_wikimedia or same_ccmixter):
                    raise ValueError(f"Download redirected outside the original source host: {response.geturl()}")
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise ValueError("Audio file exceeded size limit")
                    f.write(chunk)
            if total < 20_000:
                raise ValueError("Downloaded file is unexpectedly small")
            actual = sha256(target)
            if expected_hash and actual.lower() != expected_hash.lower():
                raise ValueError("Audio hash does not match discovery manifest")
            time.sleep(4)  # Be gentle with public audio hosts.
            return
        except urllib.error.HTTPError as exc:
            last_error = exc
            target.unlink(missing_ok=True)
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 4:
                raise
            retry_value = exc.headers.get("Retry-After", "")
            try:
                wait = min(180, max(20, int(retry_value))) if retry_value else (20 * (attempt + 1))
            except (TypeError, ValueError):
                wait = 20 * (attempt + 1)
            print(f"Source rate-limited the request (HTTP {exc.code}); respecting retry delay of {wait}s.", flush=True)
            time.sleep(wait)
        except Exception:
            target.unlink(missing_ok=True)
            raise
    raise last_error or RuntimeError("Download failed after retries")

def load_json(path: Path, fallback):
    if not path.exists():
        return fallback
    return json.loads(path.read_text(encoding="utf-8"))

def create_cover(tracks: list[dict], total_seconds: float) -> Path:
    im = Image.new("RGB", (WIDTH, HEIGHT))
    px = im.load()
    # Midnight-blue to deep-violet vertical gradient.
    for y in range(HEIGHT):
        t = y / max(1, HEIGHT - 1)
        c = (int(7 + 15*t), int(12 + 5*t), int(28 + 35*t))
        for x in range(WIDTH):
            px[x, y] = c
    d = ImageDraw.Draw(im, "RGBA")
    # Subtle orbital rings and glows.
    for i in range(7):
        box = (WIDTH//2 - 300 - i*90, 300 - i*45, WIDTH//2 + 300 + i*90, 900 + i*45)
        d.ellipse(box, outline=(85, 145, 255, max(12, 45-i*4)), width=3)
    # Waveform-like bars for the cover; a live spectrum is overlaid during render.
    heights = [70,105,145,210,280,330,245,180,290,380,305,210,145,250,340,410,300,195,270,365,290,180,105,220,310,380,250,155,90]
    baseline = 905
    for i, h in enumerate(heights):
        x = 240 + i*51
        d.rounded_rectangle((x, baseline-h, x+18, baseline), radius=8,
                            fill=(70, 175 + (i % 3)*12, 255, 185))
    try:
        f1 = ImageFont.truetype("DejaVuSans-Bold.ttf", 100)
        f2 = ImageFont.truetype("DejaVuSans.ttf", 38)
        f3 = ImageFont.truetype("DejaVuSans.ttf", 28)
    except OSError:
        f1 = f2 = f3 = ImageFont.load_default()
    d.text((150, 170), "AI SONG STUDIO", font=f1, fill=(245, 248, 255, 255))
    d.text((158, 315), "FRESH DISCOVERY  /  NEW TRACKS", font=f2, fill=(130, 205, 255, 255))
    minutes = int(total_seconds // 60)
    seconds = int(total_seconds % 60)
    d.text((160, 430), f"{len(tracks)} UNIQUE SONGS    •    {minutes:02d}:{seconds:02d}",
           font=f3, fill=(225, 230, 246, 255))
    d.text((160, 490), "NEW PREVIEW COMPILATION", font=f3, fill=(175, 190, 220, 255))
    target = OUT / "new_compilation_cover.png"
    im.save(target)
    return target

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    manifest = load_json(CANDIDATES, {})
    quality = load_json(RANKING, {})
    used_data = load_json(USED, {"tracks": []})
    used_records = used_data.get("tracks", []) if isinstance(used_data, dict) else []
    used_hashes = {str(x.get("sha256","")).lower() for x in used_records}
    used_urls = {str(x.get("source_url","")).lower().rstrip("/") for x in used_records}
    used_names = {
        norm(x.get("title","")) + "|" + norm(x.get("artist",""))
        for x in used_records
    }

    if not isinstance(manifest, dict) or not manifest:
        raise RuntimeError("Candidate manifest is missing or empty")
    ranked = quality.get("ranking", [])
    if not isinstance(ranked, list) or not ranked:
        raise RuntimeError("Music quality ranking is missing")

    candidates = []
    seen_ids = set()
    for row in ranked:
        filename = str(row.get("file", "")).strip()
        item = manifest.get(filename)
        if not isinstance(item, dict) or not filename.lower().startswith("wikimedia_"):
            continue
        title = str(item.get("title") or row.get("title") or "").strip()
        artist = str(item.get("artist") or row.get("artist") or "").strip()
        attributed_creator = str(item.get("attributed_creator") or "").strip()
        if artist.casefold() in {"performer not verified", "artist not listed", ""} and attributed_creator:
            artist = attributed_creator
        page_url = str(item.get("page_url") or "").strip()
        direct_url = str(item.get("direct_url") or "").strip()
        expected = str(item.get("sha256") or "").strip().lower()
        try:
            seconds = float(item.get("duration_seconds") or 0)
            score = float(row.get("rank_score_100") or 0)
        except (TypeError, ValueError):
            continue
        identity = norm(title) + "|" + norm(artist)
        if has_religious_metadata(
            title, item.get("lyrics"), item.get("description"),
            item.get("album"), item.get("genre"), item.get("genres"),
            item.get("music_genre"), item.get("vocal_profile"),
            item.get("discovery_tags"), item.get("source_page_tags"),
            item.get("source_category"), item.get("discovery_category"),
            item.get("categories"), item.get("archive_item_title"),
        ):
            continue
        if (
            not title or not artist or not direct_url
            or seconds < 60 or score < MIN_QUALITY_SCORE
            or not preview_license_metadata_allowed(item)
        ):
            continue
        if expected and expected in used_hashes:
            continue
        if page_url.lower().rstrip("/") in used_urls or direct_url.lower().rstrip("/") in used_urls:
            continue
        if identity in used_names or filename in seen_ids:
            continue
        seen_ids.add(filename)
        candidates.append({
            "file": filename, "title": title, "artist": artist,
            "page_url": page_url, "direct_url": direct_url,
            "sha256": expected, "duration_seconds": seconds,
            "rank_score_100": score,
        })

    candidates.sort(key=lambda x: (-x["rank_score_100"], -x["duration_seconds"], x["file"]))
    selected = []
    downloaded_hashes = set()
    total = 0.0
    errors = []
    for item in candidates[:MAX_TRACKS_TO_TRY]:
        if total >= TARGET_SECONDS:
            break
        target = WORK / item["file"]
        try:
            expected_hash = item["sha256"]
            if target.is_file() and expected_hash and sha256(target).lower() == expected_hash.lower():
                print(f"Reusing verified cached audio: {item['file']}", flush=True)
            else:
                download(item["direct_url"], target, expected_hash)
            actual_duration = duration(target)
            if not 60 <= actual_duration <= 900:
                raise ValueError(f"Downloaded track duration is outside 60-900s: {actual_duration:.1f}")
            file_hash = sha256(target)
            if file_hash in downloaded_hashes:
                raise ValueError("Duplicate audio file")
            item = {**item, "local_path": target, "sha256": file_hash,
                    "actual_duration_seconds": actual_duration}
            selected.append(item)
            downloaded_hashes.add(file_hash)
            total += actual_duration
            print(f"Selected {item['title']} — {item['artist']} | {actual_duration:.1f}s | score {item['rank_score_100']:.1f}", flush=True)
        except Exception as exc:
            errors.append({"file": item["file"], "error": f"{type(exc).__name__}: {exc}"})
            print(f"Skipped {item['file']}: {type(exc).__name__}: {exc}", flush=True)

    if total < TARGET_SECONDS:
        report = {
            "status": "insufficient_new_audio", "target_seconds": TARGET_SECONDS,
            "selected_seconds": round(total, 2), "selected_tracks": len(selected),
            "candidate_count": len(candidates), "download_errors": errors,
            "note": "No track was repeated; no MP4 was emitted because the 20-minute minimum was not met.",
        }
        (OUT / "new_preview_validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        raise RuntimeError(f"Only {total/60:.2f} minutes of fresh unique audio downloaded; need at least {TARGET_SECONDS/60:.0f} minutes.")

    # Normalize each selected song to a common sample format and loudness.
    normalized = []
    for i, item in enumerate(selected, 1):
        target = WORK / f"normalized_{i:02d}.mp3"
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-i", str(item["local_path"]), "-vn",
             "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
             "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "192k",
             str(target)])
        item["normalized_path"] = target
        item["normalized_duration_seconds"] = duration(target)
        normalized.append(item)

    concat = WORK / "concat.txt"
    with concat.open("w", encoding="utf-8") as f:
        for item in normalized:
            f.write("file '" + str(item["normalized_path"].resolve()).replace("'", "'\\''") + "'\n")

    actual_total = sum(x["normalized_duration_seconds"] for x in normalized)
    cover = create_cover(normalized, actual_total)
    mp4 = OUT / "NEW_song_compilation_preview.mp4"
    # Fast, clean 1080p still-cover music video. The cover itself includes
    # the brand, track count, duration, orbit rings and waveform artwork.
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-loop", "1", "-framerate", str(FPS), "-i", str(cover),
        "-f", "concat", "-safe", "0", "-i", str(concat),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
        "-tune", "stillimage", "-r", str(FPS), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-t", f"{actual_total:.3f}", "-movflags", "+faststart", str(mp4),
    ])

    facts = probe(mp4)
    streams = facts.get("streams", [])
    video = next((x for x in streams if x.get("codec_type") == "video"), {})
    audio = next((x for x in streams if x.get("codec_type") == "audio"), {})
    container_duration = float(facts.get("format", {}).get("duration") or 0)
    if not mp4.is_file() or mp4.stat().st_size < 100_000:
        raise RuntimeError("MP4 output is missing or too small")
    if container_duration < TARGET_SECONDS:
        raise RuntimeError(f"MP4 duration is below 15 minutes: {container_duration:.2f}s")
    if (video.get("codec_name") != "h264" or video.get("width") != WIDTH or
        video.get("height") != HEIGHT or video.get("pix_fmt") != "yuv420p"):
        raise RuntimeError(f"Video stream validation failed: {video}")
    if audio.get("codec_name") != "aac" or int(audio.get("sample_rate") or 0) != 44100 or int(audio.get("channels") or 0) != 2:
        raise RuntimeError(f"Audio stream validation failed: {audio}")

    # Decode every frame and audio packet before releasing the artifact.
    run(["ffmpeg", "-hide_banner", "-v", "error", "-xerror",
         "-i", str(mp4), "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"])
    volume = run(["ffmpeg", "-hide_banner", "-i", str(mp4), "-vn",
                  "-af", "volumedetect", "-f", "null", "-"], capture=True).stderr
    max_match = re.search(r"max_volume: (-?[0-9.]+) dB", volume)
    mean_match = re.search(r"mean_volume: (-?[0-9.]+) dB", volume)
    if not max_match or not mean_match:
        raise RuntimeError("Audio loudness could not be validated")

    # Build timed credits and a separate note that this is a private preview.
    tracklist = ["AI SONG STUDIO — NEW COMPILATION PREVIEW", "",
                 "Preview build from fresh, unplayed discovery candidates.",
                 "Rights review was deferred for this private preview at the owner's request.",
                 "Do not publish or monetize this preview until source rights and platform terms are checked.", ""]
    description = ["AI Song Studio — New Compilation Preview", "",
                   "Fresh tracks selected from the latest quality ranking. This is a private preview build; 20-minute minimum.",
                   "Rights and publication review were deferred; this file is not cleared for public release.", "",
                   "Track credits:"]
    cursor = 0.0
    for item in normalized:
        hh = int(cursor // 3600); mm = int((cursor % 3600) // 60); ss = int(cursor % 60)
        tracklist.append(f"{hh:02d}:{mm:02d}:{ss:02d}  {item['title']} — {item['artist']}")
        description.append(
            f"- {item['title']} — {item['artist']} | {item['page_url']} | "
            f"discovery quality score: {item['rank_score_100']:.1f}/100"
        )
        cursor += item["normalized_duration_seconds"]
    (OUT / "NEW_tracklist.txt").write_text("\n".join(tracklist) + "\n", encoding="utf-8")
    (OUT / "NEW_description.txt").write_text("\n".join(description) + "\n", encoding="utf-8")

    validation = {
        "status": "passed",
        "preview_only": True,
        "license_metadata_filter": "allowed CC BY/CC0/PDM metadata only",
        "license_review": "deferred_for_private_preview_only",
        "minimum_duration_seconds": TARGET_SECONDS,
        "unique_tracks": len(normalized),
        "duration_seconds": round(container_duration, 3),
        "duration_minutes": round(container_duration / 60, 2),
        "file_size_bytes": mp4.stat().st_size,
        "video_codec": video.get("codec_name"),
        "resolution": f"{video.get('width')}x{video.get('height')}",
        "pixel_format": video.get("pix_fmt"),
        "frame_rate": video.get("avg_frame_rate"),
        "audio_codec": audio.get("codec_name"),
        "audio_sample_rate": int(audio.get("sample_rate") or 0),
        "audio_channels": int(audio.get("channels") or 0),
        "max_volume_db": float(max_match.group(1)),
        "mean_volume_db": float(mean_match.group(1)),
        "full_decode": "passed",
        "tracks": [{
            "file": x["file"], "title": x["title"], "artist": x["artist"],
            "duration_seconds": round(x["normalized_duration_seconds"], 2),
            "quality_score": x["rank_score_100"], "sha256": x["sha256"],
            "source_page": x["page_url"],
        } for x in normalized],
        "download_errors": errors,
        "used_track_ledger_mutated": False,
    }
    (OUT / "NEW_validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(validation, ensure_ascii=False, indent=2), flush=True)
    print(f"NEW MP4 READY: {mp4} ({container_duration/60:.2f} minutes)", flush=True)

if __name__ == "__main__":
    main()
