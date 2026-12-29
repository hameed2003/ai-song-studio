"""
AI Song Studio
Builds a 30-minute compilation from user-provided licensed MP3 files.
No music is downloaded automatically and no third-party site is scraped.
"""
from pathlib import Path
import subprocess
import sys
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent
HUMAN_DIR = ROOT / "songs" / "human"
AI_DIR = ROOT / "songs" / "ai"
OUT_DIR = ROOT / "output"
ASSET_DIR = ROOT / "assets"
DURATION_SECONDS = 30 * 60

def run(cmd):
    subprocess.run(cmd, check=True)

def audio_files(folder):
    return sorted([p for p in folder.glob("*") if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"}])

def make_cover():
    ASSET_DIR.mkdir(exist_ok=True)
    img = Image.new("RGB", (1920, 1080), (12, 18, 35))
    d = ImageDraw.Draw(img)
    # Simple abstract equalizer-style cover
    for i, h in enumerate([170, 260, 390, 520, 330, 220, 430, 300, 180, 360, 490, 250]):
        x = 220 + i * 125
        d.rounded_rectangle((x, 780-h, x+58, 780), radius=22, fill=(80, 150 + (i % 3)*20, 220))
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 100)
        small = ImageFont.truetype("DejaVuSans.ttf", 38)
    except OSError:
        font = small = ImageFont.load_default()
    d.text((130, 170), "AI SONG STUDIO", font=font, fill="white")
    d.text((138, 300), "30 MINUTES • VOCAL SONGS • MIXED ARTISTS", font=small, fill=(190, 205, 230))
    path = ASSET_DIR / "cover.png"
    img.save(path)
    return path

def probe_duration(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True
    )
    return float(result.stdout.strip())

def build_video(tracks):
    OUT_DIR.mkdir(exist_ok=True)
    if not tracks:
        raise RuntimeError("No audio tracks found. Add licensed MP3 files under songs/human or songs/ai.")
    # Loop the playlist only as needed to reach the requested duration.
    playlist = []
    total = 0.0
    durations = [(p, probe_duration(p)) for p in tracks]
    while total < DURATION_SECONDS:
        for p, dur in durations:
            playlist.append(p)
            total += dur
            if total >= DURATION_SECONDS:
                break
    list_file = OUT_DIR / "concat.txt"
    with list_file.open("w", encoding="utf-8") as f:
        for p in playlist:
            safe = str(p.resolve()).replace("'", r"'\''")
            f.write(f"file '{safe}'\n")
    cover = make_cover()
    output = OUT_DIR / "song_compilation_30min.mp4"
    run([
        "ffmpeg", "-y", "-loop", "1", "-i", str(cover),
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-t", str(DURATION_SECONDS), "-shortest",
        "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-af", "aresample=async=1",
        "-movflags", "+faststart", str(output)
    ])
    return output

def write_description(tracks):
    lines = [
        "Enjoy this 30-minute vocal song compilation.",
        "",
        "Track credits and licenses (complete this file before publishing):",
    ]
    for p in tracks:
        lines.append(f"- {p.name} | Artist: [ADD ARTIST] | Source URL: [ADD URL] | License: [ADD EXACT LICENSE]")
    lines += [
        "",
        "All tracks must be licensed for commercial use in YouTube videos.",
        "Do not publish until every placeholder above has been completed and each license has been verified.",
    ]
    (OUT_DIR / "description.txt").write_text("\n".join(lines), encoding="utf-8")

def main():
    OUT_DIR.mkdir(exist_ok=True)
    human = audio_files(HUMAN_DIR)
    ai = audio_files(AI_DIR)
    tracks = human + ai
    if not tracks:
        print("No songs found. Add licensed vocal songs to songs/human or songs/ai.")
        print("This workflow does not generate songs or download tracks automatically.")
        sys.exit(1)
    video = build_video(tracks)
    write_description(tracks)
    print(f"Created: {video}")
    print("Review output/description.txt and verify every track license before publishing.")

if __name__ == "__main__":
    main()
