"""Upload the built compilation to YouTube as a PRIVATE video.

The owner watches it and publishes it by hand. Without the three YOUTUBE_*
credentials the upload is skipped.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = ("https://www.googleapis.com/upload/youtube/v3/videos"
              "?uploadType=resumable&part=snippet,status")
CREDENTIALS = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN")
OUT = Path(__file__).resolve().parent / "output"


def metadata(out: Path) -> dict:
    title = (out / "title.txt").read_text(encoding="utf-8").strip()
    description = (out / "description.txt").read_text(encoding="utf-8").strip()
    title = title.replace("<", "").replace(">", "")[:100]
    description = description.replace("<", "(").replace(">", ")")
    if not title:
        raise RuntimeError("title.txt is empty")
    # Cutting the text would drop licence credits, so refuse instead.
    if len(description.encode("utf-8")) > 5000:
        raise RuntimeError("description.txt is over YouTube's 5000-byte limit")
    return {
        "snippet": {"title": title, "description": description, "categoryId": "10"},
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
    }


def upload(out: Path, env: dict, opener=urllib.request.urlopen) -> str:
    video = out / "song_compilation_20min.mp4"
    body = json.dumps(metadata(out)).encode("utf-8")
    size = video.stat().st_size
    form = urllib.parse.urlencode({
        "client_id": env["YOUTUBE_CLIENT_ID"],
        "client_secret": env["YOUTUBE_CLIENT_SECRET"],
        "refresh_token": env["YOUTUBE_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }).encode()
    with opener(urllib.request.Request(TOKEN_URL, data=form), timeout=60) as reply:
        token = json.load(reply)["access_token"]
    start = urllib.request.Request(UPLOAD_URL, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Type": "video/mp4",
        "X-Upload-Content-Length": str(size),
    })
    with opener(start, timeout=60) as reply:
        session = reply.headers["Location"]
    with video.open("rb") as stream:
        put = urllib.request.Request(session, data=stream, method="PUT", headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "video/mp4",
            "Content-Length": str(size),
        })
        with opener(put, timeout=900) as reply:
            return json.load(reply)["id"]


def main() -> int:
    if not all(os.environ.get(name) for name in CREDENTIALS):
        print("YouTube credentials are not configured; upload skipped.")
        return 0
    video_id = upload(OUT, dict(os.environ))
    print(f"Uploaded as PRIVATE: https://studio.youtube.com/video/{video_id}/edit")
    return 0


if __name__ == "__main__":
    sys.exit(main())
