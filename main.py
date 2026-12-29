"""AI Song Studio: assemble user-provided licensed tracks into a 30-minute video."""
from pathlib import Path
import subprocess
import sys
import shutil
from PIL import Image, ImageDraw, ImageFont
import json

ROOT = Path(__file__).parent
HUMAN_DIR = ROOT / "songs" / "human"
AI_DIR = ROOT / "songs" / "ai"
OUT_DIR = ROOT / "output"
ASSET_DIR = ROOT / "assets"
TEMP_DIR = OUT_DIR / "normalized_audio"
DURATION_SECONDS = 30 * 60
SUPPORTED = {".mp3", ".wav", ".m4a", ".ogg", ".flac"}


def run(cmd):
    subprocess.run(cmd, check=True)


def audio_files(folder):
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED)


def make_cover():
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1920, 1080), (12, 18, 35))
    draw = ImageDraw.Draw(img)
    heights = [170, 260, 390, 520, 330, 220, 430, 300, 180, 360, 490, 250]
    for i, height in enumerate(heights):
        x = 220 + i * 125
        draw.rounded_rectangle((x, 780-height, x+58, 780), radius=22,
                               fill=(80, 150 + (i % 3) * 20, 220))
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 100)
        small = ImageFont.truetype("DejaVuSans.ttf", 38)
    except OSError:
        font = small = ImageFont.load_default()
    draw.text((130, 170), "AI SONG STUDIO", font=font, fill="white")
    draw.text((138, 300), "30 MINUTES | VOCAL SONGS | MIXED ARTISTS",
              font=small, fill=(190, 205, 230))
    path = ASSET_DIR / "cover.png"
    img.save(path)
    return path


def probe_duration(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True
    )
    try:
        duration = float(result.stdout.strip())
    except ValueError as exc:
        raise RuntimeError(f"Could not read audio duration: {path.name}") from exc
    if duration <= 0:
        raise RuntimeError(f"Audio file has invalid/zero duration: {path.name}")
    return duration


def normalize_tracks(tracks):
    """Normalize mixed source formats to compatible MP3 files for safe concatenation."""
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    normalized = []
    for index, track in enumerate(tracks, start=1):
        target = TEMP_DIR / f"track_{index:03d}.mp3"
        run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(track),
            "-vn", "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame",
            "-b:a", "192k", str(target)
        ])
        normalized.append((target, probe_duration(target)))
    return normalized


def build_video(tracks):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if not tracks:
        raise RuntimeError("No audio tracks found. Add licensed songs under songs/human or songs/ai.")

    normalized = normalize_tracks(tracks)
    playlist = []
    total = 0.0
    while total < DURATION_SECONDS:
        added = False
        for path, duration in normalized:
            playlist.append(path)
            total += duration
            added = True
            if total >= DURATION_SECONDS:
                break
        if not added or total <= 0:
            raise RuntimeError("Could not build a playlist from the supplied audio files.")

    list_file = OUT_DIR / "concat.txt"
    with list_file.open("w", encoding="utf-8") as file:
        for path in playlist:
            safe_path = str(path.resolve()).replace("'", r"'\''")
            file.write(f"file '{safe_path}'\n")

    cover = make_cover()
    output = OUT_DIR / "song_compilation_30min.mp4"
    run([
        "ffmpeg", "-hide_banner", "-y", "-loop", "1", "-framerate", "25", "-i", str(cover),
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-t", str(DURATION_SECONDS), "-shortest",
        "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-ar", "44100", "-ac", "2", "-movflags", "+faststart", str(output)
    ])
    return output


def write_description(tracks):
    manifest_path = HUMAN_DIR / "license_manifest.json"
    manifest = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            manifest = {}
    lines = [
        "Enjoy this 30-minute vocal song compilation.", "",
        "Track credits and licenses:"
    ]
    for track in tracks:
        if track.parent == HUMAN_DIR and track.name in manifest:
            item = manifest[track.name]
            lines.append(
                f"- {item.get('title', track.stem)} — {item.get('artist', 'Artist not listed')} "
                f"| Source: {item.get('page_url', '')} | License: {item.get('license', '')} "
                f"| License URL: {item.get('license_url', '')}"
            )
        else:
            source_type = "Human artist" if track.parent == HUMAN_DIR else "AI-generated"
            lines.append(
                f"- {track.name} | Type: {source_type} | Artist/Creator: [ADD NAME] "
                "| Source URL: [ADD URL] | Exact license/terms: [ADD DETAILS]"
            )
    lines += [
        "", "Automatic candidates are filtered to CC BY or CC0 metadata.",
        "Review each source page before publishing; metadata filters cannot guarantee ownership or prevent mistaken uploads/Content ID claims.",
        "Do not publish tracks with missing credits or uncertain recording rights."
    ]
    (OUT_DIR / "description.txt").write_text("\n".join(lines), encoding="utf-8")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    HUMAN_DIR.mkdir(parents=True, exist_ok=True)
    AI_DIR.mkdir(parents=True, exist_ok=True)
    human = audio_files(HUMAN_DIR)
    ai = audio_files(AI_DIR)
    tracks = human + ai
    if not tracks:
        print("No songs found. Add licensed vocal songs to songs/human or songs/ai.")
        print("This workflow does not generate songs or download tracks automatically.")
        sys.exit(1)
    video = build_video(tracks)
    write_description(tracks)
    # Keep the downloadable artifact small: retain the final video and credits only.
    shutil.rmtree(TEMP_DIR, ignore_errors=True)
    concat_file = OUT_DIR / "concat.txt"
    if concat_file.exists():
        concat_file.unlink()
    print(f"Created: {video}")
    print("Review output/description.txt and verify each track's license before publishing.")


if __name__ == "__main__":
    main()
