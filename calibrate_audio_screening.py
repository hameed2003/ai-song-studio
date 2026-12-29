"""Calibrate YAMNet against owner-approved vocal-song positive controls.

The approved tracks are known human-listened examples. This script measures model
coverage on them and writes a report; it never changes a track's approval state.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from audio_screening import screen_audio
from fetch_human_tracks import APPROVED_OUTPUT, ROOT, fetch_approved


def calibrate_records(
    records: list[dict],
    screener: Callable[[Path], dict],
    root: Path = ROOT,
) -> dict:
    results = []
    for record in records:
        relative_path = str(record.get("path") or "")
        path = root / relative_path
        item = {
            "title": str(record.get("title") or path.stem),
            "artist": str(record.get("artist") or "Performer not listed"),
            "path": relative_path,
            "exists": path.is_file(),
        }
        if not path.is_file():
            item["screening"] = {
                "status": "calibration_error",
                "error": "Approved audio file is missing",
            }
        else:
            try:
                item["screening"] = screener(path)
            except Exception as exc:
                item["screening"] = {
                    "status": "calibration_error",
                    "error": f"{type(exc).__name__}: {exc}",
                }
        results.append(item)

    statuses = [item["screening"].get("status", "unknown") for item in results]
    return {
        "purpose": "Positive-control calibration only; not a publication or approval decision.",
        "approved_reference_count": len(results),
        "screened_count": sum(item["exists"] for item in results),
        "likely_vocal_with_instrumental": statuses.count("likely_vocal_with_instrumental"),
        "model_rejected_positive_controls": statuses.count("rejected"),
        "calibration_errors": statuses.count("calibration_error"),
        "results": results,
    }


def main() -> None:
    records = fetch_approved()
    report = calibrate_records(records, screen_audio, ROOT)
    destination = ROOT / "songs" / "candidates" / "approved-audio-screening-calibration.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\\n",
        encoding="utf-8",
    )
    print(
        "YAMNet positive-control calibration: "
        f"{report['likely_vocal_with_instrumental']}/"
        f"{report['screened_count']} approved reference tracks passed; "
        f"{report['model_rejected_positive_controls']} were rejected by the model; "
        f"{report['calibration_errors']} could not be screened.",
        flush=True,
    )
    print(f"Calibration report saved to {destination.relative_to(ROOT)}.", flush=True)
    print("This diagnostic does not modify owner approvals or production playlists.", flush=True)


if __name__ == "__main__":
    main()
