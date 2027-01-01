"""Verify OAuth channel identity and, optionally, ownership of a private upload.

The request marker contains a YouTube video ID. Use "CHANNEL_ONLY" to verify
only the authenticated channel after refreshing the OAuth token.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN_URL = "https://oauth2.googleapis.com/token"
API_ROOT = "https://www.googleapis.com/youtube/v3"
EXPECTED_CHANNEL_ID = "UCCblwCB1hFYAA7ahaouJtLw"
ROOT = Path(__file__).resolve().parent
REQUEST = ROOT / ".youtube-verify-request"


def request_json(url: str, *, method: str = "GET", data: bytes | None = None,
                 headers: dict[str, str] | None = None) -> dict:
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=45) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", errors="replace")
            payload = json.loads(detail)
            errors = payload.get("error", {})
            message = errors.get("message") or detail[:500]
            reasons = [
                item.get("reason", "")
                for item in errors.get("errors", [])
                if isinstance(item, dict)
            ]
            if exc.code == 403 and "insufficientPermissions" in reasons:
                raise RuntimeError(
                    "OAuth token lacks youtube.readonly. Re-authorize with BOTH "
                    "youtube.upload and youtube.readonly scopes."
                ) from exc
            raise RuntimeError(
                f"YouTube API HTTP {exc.code}: {message}; reasons={reasons}"
            ) from exc
        except json.JSONDecodeError:
            raise RuntimeError(f"YouTube API HTTP {exc.code}: {detail[:500]}") from exc


def main() -> int:
    names = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN")
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise RuntimeError("Missing required GitHub secrets: " + ", ".join(missing))

    marker = REQUEST.read_text(encoding="utf-8").strip()
    video_id = "" if marker.upper() == "CHANNEL_ONLY" else (marker.split()[0] if marker else "")
    if video_id and len(video_id) > 64:
        raise RuntimeError("Verification marker must contain a valid YouTube video ID.")

    form = urllib.parse.urlencode({
        "client_id": os.environ["YOUTUBE_CLIENT_ID"],
        "client_secret": os.environ["YOUTUBE_CLIENT_SECRET"],
        "refresh_token": os.environ["YOUTUBE_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }).encode("utf-8")
    token_data = request_json(
        TOKEN_URL, method="POST", data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    access_token = token_data.get("access_token")
    if not access_token:
        raise RuntimeError("Google did not return an access token.")

    headers = {"Authorization": f"Bearer {access_token}"}
    query = urllib.parse.urlencode({"part": "id,snippet", "mine": "true"})
    channels = request_json(f"{API_ROOT}/channels?{query}", headers=headers)
    items = channels.get("items", [])
    if len(items) != 1:
        raise RuntimeError(
            f"OAuth returned {len(items)} YouTube channels; expected exactly one selected channel."
        )
    channel = items[0]
    channel_id = str(channel.get("id", ""))
    channel_title = str(channel.get("snippet", {}).get("title", ""))
    print(f"AUTHENTICATED_CHANNEL: {channel_title} ({channel_id})")
    print(f"EXPECTED_CHANNEL_ID: {EXPECTED_CHANNEL_ID}")
    if channel_id != EXPECTED_CHANNEL_ID:
        print("RESULT: WRONG CHANNEL — no upload should be attempted.")
        return 4

    if not video_id:
        print("RESULT: VERIFIED — OAuth targets the requested channel.")
        return 0

    video_query = urllib.parse.urlencode({
        "part": "id,snippet,status",
        "id": video_id,
    })
    videos = request_json(f"{API_ROOT}/videos?{video_query}", headers=headers)
    video_items = videos.get("items", [])
    if not video_items:
        print("RESULT: The authenticated channel cannot see this video ID.")
        print(f"VIDEO_ID: {video_id}")
        return 2

    video = video_items[0]
    snippet = video.get("snippet", {})
    status = video.get("status", {})
    owner_id = str(snippet.get("channelId", ""))
    print(f"VIDEO_ID: {video_id}")
    print(f"VIDEO_TITLE: {snippet.get('title', '')}")
    print(f"VIDEO_CHANNEL_ID: {owner_id}")
    print(f"PRIVACY_STATUS: {status.get('privacyStatus', 'unknown')}")
    print(f"UPLOAD_STATUS: {status.get('uploadStatus', 'unknown')}")
    if owner_id != EXPECTED_CHANNEL_ID:
        print("RESULT: MISMATCH — video belongs to a different channel.")
        return 3
    print("RESULT: VERIFIED — video belongs to the intended channel.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
