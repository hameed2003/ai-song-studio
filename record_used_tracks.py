"""Record production tracks only after YouTube confirms a successful upload."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import used_tracks


def _read_json(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError(f"Expected a JSON object in {path}")
    return payload


def record_after_upload(root: Path, run_id: str = "") -> int:
    root = Path(root).resolve()
    output = root / "output"
    receipt_path = output / "youtube_upload.json"
    if not receipt_path.is_file():
        print("No confirmed YouTube upload receipt; used_tracks.json is unchanged.")
        return 0

    receipt = _read_json(receipt_path)
    video_id = str(receipt.get("video_id", "")).strip()
    if receipt.get("status") != "uploaded" or not video_id:
        raise RuntimeError("YouTube upload receipt is missing a successful status or video ID")
    receipt_run = str(receipt.get("run_id", "")).strip()
    if run_id and receipt_run and run_id != receipt_run:
        raise RuntimeError("YouTube upload receipt belongs to a different GitHub Actions run")

    preflight = _read_json(output / "playlist_preflight.json")
    if preflight.get("status") != "ready":
        raise RuntimeError("Playlist preflight is not ready; refusing to mark tracks as used")
    selected = preflight.get("selected")
    if not isinstance(selected, list) or not selected:
        raise RuntimeError("Playlist preflight has no selected tracks")

    validation = _read_json(output / "validation.json")
    if validation.get("technical_validation") != "passed":
        raise RuntimeError("The MP4 has not passed technical validation")
    video = output / "song_compilation_20min.mp4"
    if not video.is_file() or video.stat().st_size <= 0:
        raise RuntimeError("The validated MP4 is missing or empty")

    label = f"YouTube private upload {video_id}"
    if receipt_run:
        label += f" (GitHub run {receipt_run})"
    used_tracks.record(root, selected, label)
    print(f"Recorded {len(selected)} track selections for YouTube video {video_id}.")
    return len(selected)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mark tracks used after a successful YouTube upload.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--run-id", default="")
    args = parser.parse_args(argv)
    record_after_upload(args.root, args.run_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
