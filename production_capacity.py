"""Report remaining approved minutes separately from quarantined potential."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import used_tracks
from fetch_human_tracks import allowed_license
from playlist_intelligence import build_playlist_report


def capacity_summary(approved_seconds: float, candidate_seconds: float,
                     target_seconds: int = 900, candidate_count: int = 0) -> dict[str, Any]:
    approved_seconds = max(0.0, float(approved_seconds))
    candidate_seconds = max(0.0, float(candidate_seconds))
    shortfall = max(0.0, float(target_seconds) - approved_seconds)
    if shortfall == 0:
        status = "ready_to_build"
    elif candidate_count > 0:
        status = "review_queue_requires_package_classification"
    else:
        status = "more_discovery_needed"
    return {
        "status": status,
        "target_seconds": int(target_seconds),
        "target_minutes": round(target_seconds / 60, 2),
        "approved_unused_seconds": round(approved_seconds, 2),
        "approved_unused_minutes": round(approved_seconds / 60, 2),
        "quarantined_eligible_seconds": round(candidate_seconds, 2),
        "quarantined_eligible_minutes": round(candidate_seconds / 60, 2),
        "candidate_count": int(candidate_count),
        "approved_shortfall_minutes": round(shortfall / 60, 2),
        "important": (
            "Quarantined candidates are unclassified until human review. Their minutes "
            "cannot be combined across genres or vocal profiles to fill one package."
        ),
    }


def candidate_pool(candidate_dir: Path, manifest_path: Path, excluded: set[str]) -> tuple[float, int]:
    """Count only existing, hash-verified, licenced, vocal-metadata candidate files."""
    if not manifest_path.is_file():
        return 0.0, 0
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Candidate manifest is unreadable: {exc}") from exc
    if not isinstance(manifest, dict):
        raise RuntimeError("Candidate manifest must be an object")

    root = Path(candidate_dir).resolve()
    all_excluded = set(excluded)
    seen: set[str] = set()
    seconds = 0.0
    count = 0
    for name, item in manifest.items():
        if not isinstance(item, dict) or Path(str(name)).name != str(name):
            continue
        evidence = item.get("metadata_evidence")
        if not isinstance(evidence, dict) or evidence.get("vocal_metadata_level") not in {"high", "medium"}:
            continue
        if not allowed_license(str(item.get("license", "")), str(item.get("license_url", ""))):
            continue
        path = (root / str(name)).resolve()
        if path.parent != root or not path.is_file() or path.stat().st_size == 0:
            continue
        digest = str(item.get("sha256", "")).strip().lower()
        if len(digest) != 64 or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            continue
        source = str(item.get("page_url", "")).strip().lower().rstrip("/")
        identity = used_tracks.identity_key(str(item.get("title", "")), str(item.get("artist", "")))
        keys = {digest, source, identity} - {""}
        if keys & all_excluded or keys & seen:
            continue
        try:
            duration = float(item.get("duration_seconds", 0) or 0)
        except (TypeError, ValueError):
            continue
        if not 60 <= duration <= 900:
            continue
        seconds += duration
        count += 1
        seen.update(keys)
    return seconds, count


def build_report(root: Path, target_seconds: int = 900) -> dict[str, Any]:
    root = Path(root).resolve()
    playlist = build_playlist_report(root, target_seconds=target_seconds)
    approved_seconds = float(playlist.selected_duration_seconds)
    unused_keys = used_tracks.keys(used_tracks.load(root))
    approval_path = root / "approved.json"
    try:
        approved = json.loads(approval_path.read_text(encoding="utf-8")) if approval_path.is_file() else {}
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Owner approval file is unreadable: {exc}") from exc

    approved_keys = set()
    if isinstance(approved, dict):
        for item in approved.values():
            if not isinstance(item, dict):
                continue
            for key in (
                str(item.get("sha256", "")).strip().lower(),
                str(item.get("page_url", "")).strip().lower().rstrip("/"),
                used_tracks.identity_key(str(item.get("title", "")), str(item.get("performer_confirmed") or item.get("artist", ""))),
            ):
                if key:
                    approved_keys.add(key)

    queued_seconds, queued_count = candidate_pool(
        root / "songs" / "candidates",
        root / "songs" / "candidates" / "candidate_manifest.json",
        unused_keys | approved_keys,
    )
    report = capacity_summary(
        approved_seconds, queued_seconds,
        target_seconds=target_seconds, candidate_count=queued_count,
    )
    report["playlist_preflight_status"] = playlist.status
    report["selected_package_id"] = (
        playlist.selected[0].get("package_id") if playlist.selected else ""
    )
    report["playlist_rejected_entries"] = len(playlist.rejected)
    report["no_looping_or_reuse"] = True
    report["quarantine_is_not_approved"] = True
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Report remaining approved and quarantined music minutes.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--target-seconds", type=int, default=900)
    args = parser.parse_args()
    report = build_report(args.root, args.target_seconds)
    output = args.root / "output" / "production_capacity.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
