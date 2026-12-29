from pathlib import Path

BASE = Path(__file__).parent
SONGS = BASE / "songs"
ASSETS = BASE / "assets"
OUTPUT = BASE / "output"

for folder in (SONGS, ASSETS, OUTPUT):
    folder.mkdir(exist_ok=True)

audio_files = list(SONGS.glob("*.mp3"))

print("🎵 AI Song Studio started")
print(f"Available songs: {len(audio_files)}")

if not audio_files:
    print("No songs found. Add licensed MP3 songs to the songs folder.")
else:
    print("Songs detected. Ready for the video creation stage.")
