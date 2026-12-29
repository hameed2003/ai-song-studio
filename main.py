"""Assemble a 30-minute video from reviewed, licensed tracks only."""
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
MAX_PLAYS_PER_TRACK = 2

def run(cmd):
    subprocess.run(cmd, check=True)

def audio_files(folder):
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED
                  and p.name.lower() != "vip-teresa-drozda.wav")

def make_cover():
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1920, 1080), (12, 18, 35))
    draw = ImageDraw.Draw(img)
    heights = [170,260,390,520,330,220,430,300,180,360,490,250]
    for i,height in enumerate(heights):
        x=220+i*125
        draw.rounded_rectangle((x,780-height,x+58,780),radius=22,fill=(80,150+(i%3)*20,220))
    try:
        font=ImageFont.truetype("DejaVuSans-Bold.ttf",100)
        small=ImageFont.truetype("DejaVuSans.ttf",38)
    except OSError:
        font=small=ImageFont.load_default()
    draw.text((130,170),"AI SONG STUDIO",font=font,fill="white")
    draw.text((138,300),"30 MINUTES | VOCAL SONGS | MIXED ARTISTS",font=small,fill=(190,205,230))
    path=ASSET_DIR/"cover.png"
    img.save(path)
    return path

def probe_duration(path):
    result=subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
        "-of","default=noprint_wrappers=1:nokey=1",str(path)],capture_output=True,text=True,check=True)
    try: duration=float(result.stdout.strip())
    except ValueError as exc: raise RuntimeError(f"Could not read audio duration: {path.name}") from exc
    if duration<=0: raise RuntimeError(f"Invalid audio duration: {path.name}")
    return duration

def normalize_tracks(tracks):
    TEMP_DIR.mkdir(parents=True,exist_ok=True)
    normalized=[]
    for index,track in enumerate(tracks,start=1):
        target=TEMP_DIR/f"track_{index:03d}.mp3"
        run(["ffmpeg","-hide_banner","-loglevel","error","-y","-i",str(track),"-vn",
             "-ar","44100","-ac","2","-c:a","libmp3lame","-b:a","192k",str(target)])
        normalized.append((target,probe_duration(target)))
    return normalized

def build_video(tracks):
    OUT_DIR.mkdir(parents=True,exist_ok=True)
    if not tracks: raise RuntimeError("No reviewed songs found. Add real, approved tracks to songs/human or songs/ai.")
    normalized=normalize_tracks(tracks)
    unique_duration=sum(duration for _,duration in normalized)
    if unique_duration < DURATION_SECONDS:
        raise RuntimeError(
            f"Not enough unique music: {unique_duration/60:.1f} minutes found; "
            f"30.0 minutes required. Add more reviewed songs. Tracks will not be looped to fake duration."
        )
    playlist=[]
    for path,duration in normalized:
        playlist.append(path)
    # A second play is allowed only when needed, and never more than twice per track.
    total=unique_duration
    if total < DURATION_SECONDS:
        for path,duration in normalized:
            if total >= DURATION_SECONDS: break
            playlist.append(path); total += duration
    if total < DURATION_SECONDS:
        raise RuntimeError("Could not reach 30 minutes without excessive repetition.")
    list_file=OUT_DIR/"concat.txt"
    with list_file.open("w",encoding="utf-8") as file:
        for path in playlist:
            safe_path=str(path.resolve()).replace("'","'\\''")
            file.write(f"file '{safe_path}'\\n")
    cover=make_cover()
    output=OUT_DIR/"song_compilation_30min.mp4"
    run(["ffmpeg","-hide_banner","-y","-loop","1","-framerate","25","-i",str(cover),
         "-f","concat","-safe","0","-i",str(list_file),"-t",str(DURATION_SECONDS),
         "-c:v","libx264","-preset","veryfast","-tune","stillimage","-pix_fmt","yuv420p",
         "-c:a","aac","-b:a","192k","-ar","44100","-ac","2","-movflags","+faststart",str(output)])
    return output

def write_description(tracks):
    manifest_path=HUMAN_DIR/"license_manifest.json"
    try: manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError,json.JSONDecodeError): manifest={}
    lines=["Enjoy this 30-minute song compilation.","","Track credits and licenses:"]
    for track in tracks:
        if track.parent==HUMAN_DIR and track.name in manifest:
            item=manifest[track.name]
            lines.append(f"- {item.get('title',track.stem)} — {item.get('artist','Artist not listed')} | Source: {item.get('page_url','')} | License: {item.get('license','')} | License URL: {item.get('license_url','')}")
        else:
            kind="Human artist" if track.parent==HUMAN_DIR else "AI-generated"
            lines.append(f"- {track.name} | Type: {kind} | Artist/Creator: [ADD NAME] | Source URL: [ADD URL] | Exact license/terms: [ADD DETAILS]")
    lines += ["","Only reviewed tracks belong in songs/human or songs/ai.",
              "Verify commercial use, compilation/redistribution rights, and YouTube Content ID risk before publishing."]
    (OUT_DIR/"description.txt").write_text("\\n".join(lines),encoding="utf-8")

def main():
    OUT_DIR.mkdir(parents=True,exist_ok=True)
    HUMAN_DIR.mkdir(parents=True,exist_ok=True)
    AI_DIR.mkdir(parents=True,exist_ok=True)
    tracks=audio_files(HUMAN_DIR)+audio_files(AI_DIR)
    if not tracks:
        print("No approved songs found. Search results are quarantined in songs/candidates and are never auto-published.")
        sys.exit(1)
    video=build_video(tracks)
    write_description(tracks)
    shutil.rmtree(TEMP_DIR,ignore_errors=True)
    (OUT_DIR/"concat.txt").unlink(missing_ok=True)
    print(f"Created: {video}")
    print("Build succeeded technically; listen to the finished video and verify every track before publishing.")

if __name__=="__main__":
    main()
