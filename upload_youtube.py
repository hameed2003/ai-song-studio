"""Upload a video privately, but only after verifying the authorized YouTube channel.

The channel is checked with OAuth before any upload request is created. This
prevents an upload to a different channel when a Google account manages several
YouTube channels.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN_URL = "https://oauth2.googleapis.com/token"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels?part=id%2Csnippet&mine=true"
UPLOAD_URL = ("https://www.googleapis.com/upload/youtube/v3/videos"
              "?uploadType=resumable&part=snippet,status")
EXPECTED_CHANNEL_ID = "UCCblwCB1hFYAA7ahaouJtLw"
CREDENTIALS = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN")
OUT = Path(__file__).resolve().parent / "output"
UPLOAD_RECEIPT = OUT / "youtube_upload.json"


def metadata(out: Path) -> dict:
    title = (out / "title.txt").read_text(encoding="utf-8").strip()
    description = (out / "description.txt").read_text(encoding="utf-8").strip()
    title = title.replace("<", "").replace(">", "")[:100]
    description = description.replace("<", "(").replace(">", ")")
    if not title:
        raise RuntimeError("title.txt is empty")
    if len(description.encode("utf-8")) > 5000:
        raise RuntimeError("description.txt is over YouTube's 5000-byte limit")
    return {
        "snippet": {"title": title, "description": description, "categoryId": "10"},
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
    }


def authenticated_channel(access_token: str, opener=urllib.request.urlopen) -> tuple[str, str]:
    request = urllib.request.Request(
        CHANNELS_URL,
        headers={"Authorization": f"Bearer {access_token}"},
    )
    try:
        with opener(request, timeout=60) as reply:
            payload = json.load(reply)
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            raise RuntimeError(
                "Cannot verify the selected YouTube channel. Re-authorize OAuth "
                "with BOTH youtube.upload and youtube.readonly scopes, and choose "
                "the intended YouTube channel/account."
            ) from exc
        raise

    items = payload.get("items", [])
    if len(items) != 1:
        raise RuntimeError(
            f"YouTube returned {len(items)} channels for this OAuth identity; "
            "refusing to upload until the intended channel is unambiguous."
        )
    item = items[0]
    channel_id = str(item.get("id", ""))
    channel_title = str(item.get("snippet", {}).get("title", ""))
    if channel_id != EXPECTED_CHANNEL_ID:
        raise RuntimeError(
            "Wrong YouTube channel selected. "
            f"Expected {EXPECTED_CHANNEL_ID}; OAuth selected "
            f"{channel_title or '(untitled)'} ({channel_id or 'missing channel ID'}). "
            "No video was uploaded. Switch to the intended channel, set it as "
            "the default channel, then issue a new OAuth refresh token."
        )
    print(f"Verified upload destination: {channel_title} ({channel_id})")
    return channel_id, channel_title


def upload(out: Path, env: dict, opener=urllib.request.urlopen) -> str:
    video = out / "song_compilation.mp4"
    if not video.is_file() or video.stat().st_size <= 0:
        raise RuntimeError("The MP4 to upload is missing or empty.")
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

    # Critical safety gate: prove the OAuth token targets the intended channel
    # before creating a YouTube upload session or sending media bytes.
    authenticated_channel(token, opener)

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
    OUT.mkdir(parents=True, exist_ok=True)
    UPLOAD_RECEIPT.unlink(missing_ok=True)
    if not all(os.environ.get(name) for name in CREDENTIALS):
        print("YouTube credentials are not configured; upload skipped and no tracks will be marked used.")
        return 0

    video_id = upload(OUT, dict(os.environ))
    receipt = {
        "status": "uploaded",
        "video_id": video_id,
        "channel_id": EXPECTED_CHANNEL_ID,
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    temporary = UPLOAD_RECEIPT.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(UPLOAD_RECEIPT)
    print(f"Uploaded as PRIVATE: https://studio.youtube.com/video/{video_id}/edit")
    return 0


if __name__ == "__main__":
    sys.exit(main())
