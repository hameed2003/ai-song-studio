"""Discover trending music-video leads from the official YouTube Data API.

This tool retrieves only public video metadata for one region and the Music
category. It never downloads audio, combines data across regions/sources, or
claims that a charting video is licensed for reuse.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from typing import Any

API_URL = "https://youtube.googleapis.com/youtube/v3/videos"
MUSIC_CATEGORY_ID = "10"
DEFAULT_REGION = "US"
DEFAULT_MAX_RESULTS = 50


def fetch_chart(
    api_key: str,
    *,
    region: str = DEFAULT_REGION,
    max_results: int = DEFAULT_MAX_RESULTS,
    opener=urlopen,
) -> dict[str, Any]:
    """Fetch one region's most-popular Music-category videos, preserving API order."""
    key = str(api_key or "").strip()
    if not key:
        raise ValueError("YOUTUBE_API_KEY is required")
    region = str(region or "").strip().upper()
    if len(region) != 2 or not region.isalpha():
        raise ValueError("region must be a two-letter ISO country code")
    if not 1 <= int(max_results) <= 50:
        raise ValueError("max_results must be between 1 and 50")

    params = {
        "part": "snippet,statistics,contentDetails",
        "chart": "mostPopular",
        "regionCode": region,
        "videoCategoryId": MUSIC_CATEGORY_ID,
        "maxResults": int(max_results),
        "key": key,
    }
    request = Request(
        API_URL + "?" + urlencode(params),
        headers={"Accept": "application/json", "User-Agent": "AI-Song-Studio-Trend-Radar/1.0"},
    )
    try:
        with opener(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        # Never print the request URL: it contains the API key.
        raise RuntimeError(f"YouTube Data API returned HTTP {exc.code}") from None
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"YouTube Data API request failed: {type(exc).__name__}") from None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("YouTube Data API returned invalid JSON") from None

    if not isinstance(payload, dict) or not isinstance(payload.get("items", []), list):
        raise RuntimeError("YouTube Data API response did not contain an items array")

    items = []
    for position, row in enumerate(payload.get("items", []), start=1):
        if not isinstance(row, dict):
            continue
        snippet = row.get("snippet")
        stats = row.get("statistics")
        content_details = row.get("contentDetails")
        if not isinstance(snippet, dict):
            continue
        video_id = str(row.get("id", "")).strip()
        if not video_id:
            continue
        stats = stats if isinstance(stats, dict) else {}
        content_details = content_details if isinstance(content_details, dict) else {}
        default_audio_language = snippet.get("defaultAudioLanguage")
        video_language = snippet.get("defaultLanguage")
        language_candidates = [
            str(value).strip().lower()
            for value in (default_audio_language, video_language)
            if value
        ]
        english_language_metadata = any(
            value == "en" or value.startswith("en-")
            for value in language_candidates
        )
        tags = snippet.get("tags")
        tags = tags if isinstance(tags, list) else []
        # Keep API values as returned. Metadata language is only a clue, not lyric proof.
        items.append({
            "chart_position": position,
            "video_id": video_id,
            "video_url": f"https://www.youtube.com/watch?v={video_id}",
            "video_title": str(snippet.get("title", "")),
            "channel_title": str(snippet.get("channelTitle", "")),
            "published_at": str(snippet.get("publishedAt", "")),
            "category_id": snippet.get("categoryId"),
            "default_audio_language": default_audio_language,
            "video_language": video_language,
            "english_language_metadata_signal": english_language_metadata,
            "tags": tags,
            "duration": content_details.get("duration"),
            "view_count": stats.get("viewCount"),
            "like_count": stats.get("likeCount"),
            "comment_count": stats.get("commentCount"),
        })

    return {
        "source": "YouTube Data API v3",
        "chart": "mostPopular",
        "video_category_id": MUSIC_CATEGORY_ID,
        "region_code": region,
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "requested_results": int(max_results),
        "retrieved_results": len(items),
        "items": items,
        "important_notice": (
            "Trend leads only. A chart position or video listing does not grant music "
            "reuse rights, prove English lyrics, or indicate monetization eligibility. "
            "English language fields are metadata clues only; lyrics still need listening confirmation. ""No audio is downloaded. This report is stored only as a short-lived artifact."
        ),
    }


def write_report(path: Path, report: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Find current YouTube Music chart leads; do not download music."
    )
    parser.add_argument("--region", default=os.getenv("YOUTUBE_TREND_REGION", DEFAULT_REGION))
    parser.add_argument("--max-results", type=int, default=DEFAULT_MAX_RESULTS)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("output/youtube_music_trend_leads.json"),
    )
    args = parser.parse_args()

    key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not key:
        print(
            "Trend radar not run: set the GitHub Actions secret YOUTUBE_API_KEY. "
            "Enable YouTube Data API v3 for that key.",
            flush=True,
        )
        return 2
    try:
        report = fetch_chart(key, region=args.region, max_results=args.max_results)
        write_report(args.output, report)
    except Exception as exc:
        print(f"TREND_RADAR_ERROR {type(exc).__name__}: {exc}", flush=True)
        return 1

    print(json.dumps({
        "status": "completed",
        "region": report["region_code"],
        "retrieved_results": report["retrieved_results"],
        "output": str(args.output),
        "audio_downloaded": False,
        "rights_confirmed": False,
    }, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
