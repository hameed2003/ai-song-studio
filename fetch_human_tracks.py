"""Download candidate human-vocal tracks from Wikimedia Commons using its public API.
Only CC BY and CC0 metadata are accepted. Every file gets a license manifest entry.
"""
from pathlib import Path
from html import unescape
import json, re, subprocess, time, urllib.parse, urllib.request

ROOT = Path(__file__).parent
DEST = ROOT / "songs" / "human"
MANIFEST = DEST / "license_manifest.json"
API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "GlobalSongStudio/1.0 (automated licensed-audio downloader)"
MAX_TRACKS = 10
MAX_BYTES = 50 * 1024 * 1024
MIN_DURATION_SECONDS = 30
MAX_DURATION_SECONDS = 900
SEARCHES = ["song filetype:audio", "vocal filetype:audio", "singing filetype:audio", "music song filetype:audio", "singer filetype:audio"]

def plain(value):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", value or ""))).strip()

def api(params):
    query = urllib.parse.urlencode({"format":"json", "formatversion":2, **params})
    req = urllib.request.Request(API + "?" + query, headers={"User-Agent":USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))

def allowed_license(meta):
    short = plain(meta.get("LicenseShortName", {}).get("value", "")).lower()
    url = plain(meta.get("LicenseUrl", {}).get("value", "")).lower()
    if any(x in short for x in ["common law", "noncommercial", "no derivatives", "by-sa"]):
        return False
    if short == "cc0" or "creativecommons.org/publicdomain/zero/" in url:
        return True
    return short.startswith("cc by ") and "creativecommons.org/licenses/by/" in url and "/by-sa/" not in url

def duration_seconds(path):
    result = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
        "-of","default=noprint_wrappers=1:nokey=1",str(path)],capture_output=True,text=True,check=True)
    return float(result.stdout.strip())

def download(url, target):
    """Download with conservative retries for Wikimedia's temporary rate limits."""
    last_error = None
    for attempt in range(4):
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT,
            "Accept": "audio/*,*/*;q=0.8",
            "Referer": "https://commons.wikimedia.org/",
        })
        try:
            with urllib.request.urlopen(req, timeout=120) as response, target.open("wb") as out:
                while True:
                    chunk = response.read(262144)
                    if not chunk:
                        break
                    out.write(chunk)
            return
        except urllib.error.HTTPError as exc:
            last_error = exc
            target.unlink(missing_ok=True)
            if exc.code != 429 and exc.code < 500:
                raise
            retry_after = exc.headers.get("Retry-After")
            try:
                wait = min(180, max(15, int(retry_after))) if retry_after else 20 * (2 ** attempt)
            except (TypeError, ValueError):
                wait = 20 * (2 ** attempt)
            if attempt == 3:
                break
            print(f"Rate limited while downloading; retry {attempt + 1}/3 after {wait}s")
            time.sleep(wait)
        except Exception:
            target.unlink(missing_ok=True)
            raise
    raise last_error or RuntimeError("Download failed after retries")

def main():
    DEST.mkdir(parents=True, exist_ok=True)
    try: manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError): manifest = {}
    existing = {p.name for p in DEST.iterdir() if p.is_file() and p.suffix.lower() in {".mp3",".wav",".m4a",".ogg",".flac"}}
    added, seen = 0, set()
    for term in SEARCHES:
        if added >= MAX_TRACKS: break
        try:
            data = api({"action":"query","generator":"search","gsrsearch":term,"gsrnamespace":6,"gsrlimit":30,
                "prop":"imageinfo","iiprop":"url|size|mime|extmetadata",
                "iiextmetadatafilter":"Artist|LicenseShortName|LicenseUrl|ObjectName|Credit"})
        except Exception as exc:
            print(f"Commons search failed for {term}: {exc}")
            time.sleep(4)
            continue
        pages = sorted(data.get("query",{}).get("pages",[]),key=lambda p:p.get("index",0))
        for page in pages:
            if added >= MAX_TRACKS: break
            info = (page.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata") or {}
            title = page.get("title","").removeprefix("File:")
            url, mime = info.get("url",""), info.get("mime","")
            artist = plain(meta.get("Artist",{}).get("value",""))
            license_name = plain(meta.get("LicenseShortName",{}).get("value",""))
            license_url = plain(meta.get("LicenseUrl",{}).get("value",""))
            if not url or not mime.startswith("audio/") or mime == "audio/midi": continue
            if info.get("size",MAX_BYTES+1) > MAX_BYTES or not allowed_license(meta): continue
            if title in seen: continue
            seen.add(title)
            suffix = Path(title).suffix.lower()
            if suffix not in {".ogg",".oga",".mp3",".wav",".flac",".m4a",".aac"}: continue
            stem = re.sub(r"[^A-Za-z0-9._-]+","_",Path(title).stem).strip("._")[:90] or f"commons_{added+1}"
            filename = stem + suffix
            if filename in existing: continue
            target = DEST / filename
            try:
                download(url,target)
                seconds = duration_seconds(target)
                if seconds < MIN_DURATION_SECONDS or seconds > MAX_DURATION_SECONDS:
                    target.unlink(missing_ok=True)
                    continue
            except Exception as exc:
                target.unlink(missing_ok=True)
                print(f"Skipped {title}: {exc}")
                continue
            page_url = "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(page.get("title","").replace(" ","_"))
            manifest[filename] = {"title":plain(meta.get("ObjectName",{}).get("value","")) or Path(title).stem,
                "artist":artist or "Artist not listed in source metadata","page_url":page_url,"direct_url":url,"license":license_name,
                "license_url":license_url,"duration_seconds":round(seconds,2)}
            existing.add(filename); added += 1
            print(f"Downloaded candidate: {filename} | {artist or 'artist not listed'} | {license_name}")
            time.sleep(8)
        time.sleep(5)
    MANIFEST.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"New human-vocal candidates downloaded: {added}")
    print("Review source pages before publishing; automated metadata checks are not legal guarantees.")

if __name__ == "__main__":
    main()
