"""Build a short, clearly labeled synthetic MP4 for testing YouTube OAuth uploads.

This is not a music release and does not bypass the human approval/rights gate
used by the normal compilation workflow.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
WIDTH, HEIGHT, FPS, DURATION = 1280, 720, 25, 20


def run(command: list[str]) -> str:
    result = subprocess.run(
        command, check=True, text=True, capture_output=True
    )
    return result.stdout


def font(size: int, bold: bool = False):
    candidates = (
        ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"]
        if bold else
        ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"]
    )
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_cover(path: Path) -> None:
    image = Image.new("RGB", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)

    # Simple vertical midnight-blue gradient.
    for y in range(HEIGHT):
        t = y / max(1, HEIGHT - 1)
        color = (int(7 + 10 * t), int(13 + 9 * t), int(30 + 28 * t))
        draw.line((0, y, WIDTH, y), fill=color)

    # Abstract rings and waveform bars; no third-party artwork.
    for i in range(5):
        inset = 55 + i * 32
        draw.ellipse(
            (WIDTH // 2 - 260 - inset, 120 - i * 18,
             WIDTH // 2 + 260 + inset, 600 + i * 18),
            outline=(45, 105 + i * 12, 175 + i * 10),
            width=2,
        )

    bars = [35, 55, 82, 115, 70, 145, 92, 48, 125, 165, 105, 65,
            138, 88, 48, 110, 155, 95, 58, 122, 78, 42, 100, 140]
    baseline = 560
    for i, height in enumerate(bars):
        x = 170 + i * 40
        draw.rounded_rectangle(
            (x, baseline - height, x + 15, baseline),
            radius=6,
            fill=(70, 175 + (i % 3) * 12, 235),
        )

    draw.text((WIDTH // 2, 170), "AI SONG STUDIO", anchor="mm",
              font=font(58, True), fill=(245, 248, 255))
    draw.text((WIDTH // 2, 255), "PRIVATE YOUTUBE UPLOAD TEST", anchor="mm",
              font=font(30, True), fill=(125, 205, 255))
    draw.text((WIDTH // 2, 625), "SYNTHETIC TEST TONE  •  NOT A MUSIC RELEASE",
              anchor="mm", font=font(19), fill=(210, 220, 240))
    image.save(path)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    video = OUT / "song_compilation.mp4"
    cover = OUT / "test_cover.png"
    make_cover(cover)

    # A quiet, original 440 Hz test tone is used only to verify the upload path.
    run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-loop", "1", "-framerate", str(FPS), "-i", str(cover),
        "-f", "lavfi", "-i",
        f"sine=frequency=440:sample_rate=44100:duration={DURATION}",
        "-map", "0:v:0", "-map", "1:a:0", "-t", str(DURATION),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "25",
        "-r", str(FPS), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart", str(video),
    ])

    probe = json.loads(run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size:stream=codec_type,codec_name,width,height,sample_rate,channels",
        "-of", "json", str(video),
    ]))
    streams = probe.get("streams", [])
    video_streams = [s for s in streams if s.get("codec_type") == "video"]
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    duration = float(probe.get("format", {}).get("duration", 0))
    if len(video_streams) != 1 or len(audio_streams) != 1:
        raise RuntimeError("Test MP4 must contain exactly one video and one audio stream.")
    if video_streams[0].get("codec_name") != "h264":
        raise RuntimeError("Test MP4 video codec is not H.264.")
    if audio_streams[0].get("codec_name") != "aac":
        raise RuntimeError("Test MP4 audio codec is not AAC.")
    if duration < DURATION - 0.5 or video.stat().st_size < 50_000:
        raise RuntimeError("Test MP4 duration or file size is invalid.")

    # Decode both streams fully before attempting an upload.
    run([
        "ffmpeg", "-hide_banner", "-v", "error", "-xerror",
        "-i", str(video), "-map", "0:v:0", "-map", "0:a:0",
        "-f", "null", "-",
    ])

    (OUT / "title.txt").write_text(
        "AI Song Studio | Private Upload Test (Not a Music Release)\n",
        encoding="utf-8",
    )
    (OUT / "description.txt").write_text(
        "PRIVATE TECHNICAL TEST ONLY. This 20-second video contains an "
        "original synthetic 440 Hz test tone and a simple generated graphic. "
        "It is not a music release and is not intended for public viewing. "
        "Uploaded only to verify the AI Song Studio YouTube OAuth and upload "
        "connection. Privacy is set to Private by the uploader.\n",
        encoding="utf-8",
    )
    print(
        f"Test MP4 ready: {duration:.2f}s, {probe['format']['size']} bytes, "
        "H.264 video + AAC audio."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
