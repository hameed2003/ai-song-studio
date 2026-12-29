"""Find openly licensed music candidates on Wikimedia Commons.
IMPORTANT: downloads go to songs/candidates, never the publishable human library.
A human must listen to and approve every candidate before moving it to songs/human.
"""
from pathlib import Path
from html import unescape
import json, re, subprocess, time, urllib.parse, urllib.request

ROOT = Path(__file__).parent
DEST = ROOT / "songs" / "candidates"
MANIFEST = DEST / "candidate_manifest.json"
API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "GlobalSongStudio/1.1 (open-source music candidate research)"
MAX_TRACKS = 12
MAX_BYTES = 50 * 1024 * 1024
MIN_DURATION_SECONDS = 45
MAX_DURATION_SECONDS = 900
SEARCHES = [
    'intitle:song filetype:audio',
    '"song" filetype:audio',
    '"music" "vocals" filetype:audio',
    '"original song" filetype:audio',
    '"singing" "music" filetype:audio',
    'incategory:"Audio files of songs"',
]
AUDIO_EXTENSIONS = {".ogg", ".oga", ".mp3", ".wav", ".flac", ".m4a", ".aac"}
BLOCK_TERMS = (
    "podcast", "podcaster", "voice intro", "voice sample", "spoken word",
    "interview", "speech", "radio programme", "radio program", "audiobook",
    "oral history", "conversation", "lecture", "pronunciation",
)
MUSIC_TERMS = ("song", "songs", "music", "musical", "singing", "soundtrack")

def plain(value):
    return re.sub(r"\\s+", " ", unescape(re.sub(r"<[^>]+>", "", value or ""))).strip()

def api(params):
    query = urllib.parse.urlencode({"format":"json", "formatversion":2, **params})
    req = urllib.request.Request(API + "?" + query, headers={"User-Agent":USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))

def allowed_license(meta):
    short = plain(meta.get("LicenseShortName", {}).get("value", "")).lower()
    url = plain(meta.get("LicenseUrl", {}).get("value", "")).lower()
    if any(x in short for x in ("common law", "noncommercial", "no derivatives", "by-sa")):
        return False
    if short == "cc0" or "creativecommons.org/publicdomain/zero/" in url:
        return True
    return short.startswith("cc by ") and "creativecommons.org/licenses/by/" in url and "/by-sa/" not in url

def duration_seconds(path):
    result = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
        "-of","default=noprint_wrappers=1:nokey=1",str(path)],capture_output=True,text=True,check=True)
    return float(result.stdout.strip())

def download(url, target):
    last_error = None
    for attempt in range(4):
        req = urllib.request.Request(url, headers={"User-Agent":USER_AGENT,
            "Accept":"audio/*,*/*;q=0.8", "Referer":"https://commons.wikimedia.org/"})
        try:
            with urllib.request.urlopen(req, timeout=120) as response, target.open("wb") as out:
                while True:
                    chunk = response.read(262144)
                    if not chunk: break
                    out.write(chunk)
            return
        except urllib.error.HTTPError as exc:
            last_error = exc
            target.unlink(missing_ok=True)
            if exc.code != 429 and exc.code < 500: raise
            retry_after = exc.headers.get("Retry-After")
            try: wait = min(180, max(15, int(retry_after))) if retry_after else 20 * (2 ** attempt)
            except (TypeError, ValueError): wait = 20 * (2 ** attempt)
            if attempt == 3: break
            print(f"Temporary download limit; retry {attempt + 1}/3 after {wait}s")
            time.sleep(wait)
        except Exception:
            target.unlink(missing_ok=True)
            raise
    raise last_error or RuntimeError("Download failed after retries")

def main():
    DEST.mkdir(parents=True, exist_ok=True)
    # Start clean: candidates are disposable and must never become approved tracks via cache.
    for old in DEST.iterdir():
        if old.is_file(): old.unlink()
    manifest, seen, added = {}, set(), 0
    for term in SEARCHES:
        if added >= MAX_TRACKS: break
        try:
            data = api({"action":"query","generator":"search","gsrsearch":term,"gsrnamespace":6,"gsrlimit":40,
                "prop":"imageinfo|categories","cllimit":50,"iiprop":"url|size|mime|extmetadata",
                "iiextmetadatafilter":"Artist|LicenseShortName|LicenseUrl|ObjectName|Credit"})
        except Exception as exc:
            print(f"Commons search failed for {term}: {exc}")
            time.sleep(3)
            continue
        pages = sorted(data.get("query",{}).get("pages",[]),key=lambda p:p.get("index",0))
        for page in pages:
            if added >= MAX_TRACKS: break
            title = page.get("title","").removeprefix("File:")
            if title in seen: continue
            seen.add(title)
            info = (page.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata") or {}
            categories = [c.get("title","").removeprefix("Category:") for c in page.get("categories",[])]
            searchable = " ".join([title, plain(meta.get("ObjectName",{}).get("value","")), *categories]).lower()
            if any(term in searchable for term in BLOCK_TERMS): continue
            if not any(term in searchable for term in MUSIC_TERMS): continue
            url, mime = info.get("url",""), info.get("mime","")
            if not url or not mime.startswith("audio/") or mime == "audio/midi": continue
            if info.get("size",MAX_BYTES+1) > MAX_BYTES or not allowed_license(meta): continue
            suffix = Path(title).suffix.lower()
            if suffix not in AUDIO_EXTENSIONS: continue
            stem = re.sub(r"[^A-Za-z0-9._-]+","_",Path(title).stem).strip("._")[:90] or f"candidate_{added+1}"
            target = DEST / (stem + suffix)
            try:
                download(url,target)
                seconds = duration_seconds(target)
                if seconds < MIN_DURATION_SECONDS or seconds > MAX_DURATION_SECONDS:
                    target.unlink(missing_ok=True); continue
            except Exception as exc:
                target.unlink(missing_ok=True)
                print(f"Skipped {title}: {exc}")
                continue
            page_url = "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(page.get("title","").replace(" ","_"))
            manifest[target.name] = {"title":plain(meta.get("ObjectName",{}).get("value","")) or Path(title).stem,
                "artist":plain(meta.get("Artist",{}).get("value","")) or "Artist not listed",
                "page_url":page_url,"direct_url":url,
                "license":plain(meta.get("LicenseShortName",{}).get("value","")),
                "license_url":plain(meta.get("LicenseUrl",{}).get("value","")),
                "duration_seconds":round(seconds,2),"categories":categories,
                "approval_status":"UNREVIEWED - DO NOT PUBLISH"}
            added += 1
            print(f"Candidate quarantined for listening review: {target.name} ({seconds:.0f}s)")
            time.sleep(3)
        time.sleep(2)
    MANIFEST.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"Unreviewed music candidates found: {added}")
    print("No candidate was approved as a song. Listen to each file before moving it to songs/human.")

if __name__ == "__main__":
    main()
