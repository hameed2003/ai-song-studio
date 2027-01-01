"""Per-song scenes, thumbnail and publishing text for a finished compilation."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from music_packages import package_label

PALETTES = [
    ((10, 16, 40), (45, 90, 170), "0x65c7f7"),
    ((34, 10, 38), (150, 50, 120), "0xff8ac9"),
    ((8, 32, 30), (30, 130, 105), "0x6ff0c0"),
    ((38, 18, 8), (170, 85, 35), "0xffb55c"),
    ((18, 12, 44), (95, 70, 180), "0xb6a0ff"),
    ((36, 8, 12), (160, 45, 60), "0xff8a8a"),
]


def font(size: int, bold: bool = False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.load_default()


def gradient(width: int, height: int, top, bottom) -> Image.Image:
    mask = Image.linear_gradient("L").resize((width, height))
    return Image.composite(Image.new("RGB", (width, height), bottom),
                           Image.new("RGB", (width, height), top), mask)


def fitted(draw, text: str, width: int, size: int, bold: bool = False):
    """Shrink, then truncate, so long names never leave the frame."""
    face = font(size, bold)
    while draw.textlength(text, font=face) > width and size > 30:
        size -= 4
        face = font(size, bold)
    while draw.textlength(text, font=face) > width and len(text) > 2:
        text = text[:-2].rstrip() + "\u2026"
    return text, face


def scene(track: dict[str, Any], index: int, total: int, path: Path) -> str:
    """Draw one 1920x1080 scene and return its waveform colour."""
    top, accent, wave = PALETTES[(index - 1) % len(PALETTES)]
    image = gradient(1920, 1080, top, accent)
    draw = ImageDraw.Draw(image, "RGBA")
    for ring in range(5):
        radius = 150 + ring * 90 + (index * 23) % 60
        draw.ellipse((1550 - radius, 260 - radius, 1550 + radius, 260 + radius),
                     outline=(255, 255, 255, 34 - ring * 5), width=6)
    draw.text((135, 130), "AI SONG STUDIO", font=font(42, True), fill=(235, 240, 255))
    draw.text((135, 250), f"TRACK {index} / {total}", font=font(34), fill=(215, 222, 245))
    title, face = fitted(draw, str(track.get("title", "Untitled")), 1650, 100, True)
    draw.text((135, 320), title, font=face, fill=(255, 255, 255))
    artist, face = fitted(draw, str(track.get("artist", "")), 1650, 52)
    draw.text((140, 465), artist, font=face, fill=(225, 232, 250))
    draw.text((140, 975), f"{track.get('license', '')}  \u2022  credits in description",
              font=font(28), fill=(220, 225, 240))
    image.save(path)
    return wave


def thumbnail(minutes: int, count: int, path: Path, package_id: str = "unknown") -> None:
    top, accent, _ = PALETTES[0]
    image = gradient(1280, 720, top, accent)
    draw = ImageDraw.Draw(image)
    for bar in range(24):
        height = 60 + (bar * 97) % 230
        x = 60 + bar * 49
        draw.rounded_rectangle((x, 660 - height, x + 26, 660), radius=10, fill=(101, 199, 247))
    draw.text((60, 60), f"{minutes} MINUTES", font=font(130, True), fill=(255, 255, 255))
    label, label_font = fitted(draw, package_label(package_id).upper(), 1140, 56, True)
    draw.text((66, 215), label, font=label_font, fill=(255, 214, 102))
    draw.text((68, 320), f"{count} independent artists", font=font(40), fill=(230, 238, 255))
    image.save(path, quality=92)


def publish_files(out: Path, tracks: list[dict[str, Any]], seconds: float) -> None:
    minutes = int(seconds // 60)
    package_id = str(tracks[0].get("package_id", "unknown")) if tracks else "unknown"
    thumbnail(minutes, len(tracks), out / "thumbnail.jpg", package_id)
    names = ", ".join(str(t.get("title", "")) for t in tracks[:2])
    (out / "title.txt").write_text(
        f"{minutes} Minute {package_label(package_id)} Mix | {names} & more"[:100] + "\n", encoding="utf-8")
    (out / "publish_checklist.md").write_text(
        "# Before publishing\n\n"
        "- [ ] Watch and listen to the whole video\n"
        "- [ ] Check recording and composition rights on each source page\n"
        "- [ ] Upload as Private first and wait for YouTube checks (Content ID)\n"
        "- [ ] Paste title.txt and description.txt, set thumbnail.jpg\n"
        "- [ ] Publish only if no claim blocks the video\n", encoding="utf-8")
