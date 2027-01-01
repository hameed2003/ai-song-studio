"""Build small, local listening previews for the highest-priority quarantined candidates.

Previews reduce friction when reviewing discovery results. They are not classifiers
and never approve tracks, confirm language/genre/voice, or verify licensing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "songs" / "candidates" / "candidate_manifest.json"
PREVIEW_DIR = ROOT / "songs" / "candidates" / "previews"
MAX_CANDIDATES = 40
PREVIEW_SECONDS = 25
MAX_DOWNLOAD_BYTES = 80 * 1024 * 1024
ALLOWED_HOSTS = {
    "upload.wikimedia.org", "ccmixter.org", "www.ccmixter.org",
    "archive.org", "ia800000.us.archive.org",
}


def safe_url(value: str) -> bool:
    try:
        parsed = urlparse(str(value))
        host = (parsed.hostname or "").lower()
        return parsed.scheme == "https" and (
            host in ALLOWED_HOSTS or host.endswith(".archive.org")
        )
    except ValueError:
        return False


def candidate_priority(item: dict) -> tuple:
    evidence = item.get("metadata_evidence") or {}
    levels = {"high": 0, "medium": 1, "low": 2}
    audio = item.get("audio_quality") or {}
    try:
        score = float(audio.get("rank_score_100") or 0) if audio.get("status") == "scored" else -1
    except (TypeError, ValueError):
        score = -1
    return (levels.get(evidence.get("vocal_metadata_level"), 3), -score,
            str(item.get("title") or "").casefold())


def make_preview(url: str, output: Path) -> None:
    if not safe_url(url):
        raise ValueError("Source URL is not on an allowed HTTPS audio host")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="song-preview-") as temp:
        source = Path(temp) / "source.audio"
        request = urllib.request.Request(
            url, headers={"User-Agent": "AI-Song-Studio/1.0 (candidate review preview)"}
        )
        total = 0
        with urllib.request.urlopen(request, timeout=35) as response, source.open("wb") as target:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    raise ValueError("Source exceeds preview download safety limit")
                target.write(chunk)
        if total == 0:
            raise ValueError("Source returned an empty audio file")
        subprocess.run([
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(source), "-t", str(PREVIEW_SECONDS),
            "-vn", "-ac", "2", "-ar", "44100", "-b:a", "128k",
            str(output),
        ], check=True, timeout=45)
        if not output.is_file() or output.stat().st_size < 1024:
            raise ValueError("FFmpeg did not produce a valid preview")


def build_previews(manifest_path: Path = MANIFEST, preview_dir: Path = PREVIEW_DIR,
                   limit: int = MAX_CANDIDATES) -> dict:
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("Candidate manifest must be a JSON object")
    preview_dir = Path(preview_dir)
    preview_dir.mkdir(parents=True, exist_ok=True)
    ranked = sorted(
        ((name, item) for name, item in manifest.items()
         if isinstance(item, dict) and item.get("approval_status") != "APPROVED BY OWNER"),
        key=lambda pair: candidate_priority(pair[1]),
    )[:max(1, int(limit))]
    created = reused = failed = 0
    failures = []
    for name, item in ranked:
        suffix = hashlib.sha256(str(name).encode("utf-8")).hexdigest()[:10]
        output_name = Path(name).stem[:70] + "-" + suffix + ".mp3"
        output = preview_dir / output_name
        relative = f"previews/{output_name}"
        try:
            if output.is_file() and output.stat().st_size >= 1024:
                reused += 1
            else:
                make_preview(str(item.get("direct_url") or ""), output)
                created += 1
            item["local_preview_path"] = relative
            item["preview_duration_seconds"] = PREVIEW_SECONDS
            item["preview_status"] = "ready"
        except Exception as exc:
            output.unlink(missing_ok=True)
            item.pop("local_preview_path", None)
            item["preview_status"] = "unavailable"
            item["preview_error"] = f"{type(exc).__name__}: {exc}"[:300]
            failed += 1
            failures.append({"file": name, "reason": item["preview_error"]})
    Path(manifest_path).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    report = {
        "status": "complete",
        "candidate_count": len(ranked),
        "created": created,
        "reused": reused,
        "failed": failed,
        "preview_seconds": PREVIEW_SECONDS,
        "human_listening_required": True,
        "approval_status_unchanged": True,
        "failures": failures,
    }
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=MAX_CANDIDATES)
    args = parser.parse_args()
    report = build_previews(limit=args.limit)
    output = ROOT / "output" / "candidate_preview_report.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
