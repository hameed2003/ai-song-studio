"""Rank discovered candidates for human listening review only.

This module never copies a candidate into songs/human, writes a production
approval manifest, or marks a recording as published.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from candidate_evidence import evaluate_candidate_metadata
from fetch_human_tracks import allowed_license
import used_tracks

ROOT = Path(__file__).resolve().parent
VOCAL_TERMS = ("vocal", "vocals", "singing", "singer", "female_vocals", "male_vocals")
BLOCKED_TERMS = (
    "a cappella", "a capella", "acapella", "acappella", "instrumental only",
    "spoken", "speech", "poetry", "podcast", "vocal stem", "isolated vocal",
    "karaoke", "sample pack", "loop", "sound effect",
)


def eligible(item: dict, used: set[str]) -> bool:
    """Metadata-only review filter; not an audio-quality verdict."""
    if not isinstance(item, dict):
        return False
    tags = " ".join(map(str, (
        item.get("discovery_tags", ""),
        item.get("source_page_tags", []),
        item.get("title", ""),
    ))).casefold()
    sha = str(item.get("sha256", "")).strip().lower()
    source = str(item.get("page_url", "")).strip().lower().rstrip("/")
    identity = used_tracks.identity_key(str(item.get("title", "")), str(item.get("artist", "")))
    return (
        item.get("discovery_source") == "ccMixter"
        and allowed_license(str(item.get("license", "")), str(item.get("license_url", "")))
        and 120 <= float(item.get("duration_seconds", 0) or 0) <= 900
        and any(term in tags for term in VOCAL_TERMS)
        and not any(term in tags for term in BLOCKED_TERMS)
        and not ({sha, source, identity} - {""}) & used
    )


def select(manifest: dict, used: set[str], limit: int = 30) -> list[tuple[str, dict]]:
    """Return ranked quarantine entries for listening review, never production approval."""
    if not isinstance(manifest, dict):
        raise RuntimeError("Candidate manifest must be a JSON object")
    ranked = []
    for name, item in manifest.items():
        if not eligible(item, used):
            continue
        evidence = item.get("metadata_evidence")
        if not isinstance(evidence, dict):
            evidence = evaluate_candidate_metadata(item)
        priority = int(evidence.get("review_priority", 3) or 3)
        ranked.append((priority, str(name), {**item, "metadata_evidence": evidence}))
    ranked.sort(key=lambda row: (row[0], row[1].casefold()))
    return [(name, item) for _, name, item in ranked[:max(0, int(limit))]]


def main() -> int:
    parser = argparse.ArgumentParser(description="Rank discovered candidates for human listening review.")
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--manifest", type=Path, default=ROOT / "songs" / "candidates" / "candidate_manifest.json")
    parser.add_argument("--output", type=Path, default=ROOT / "output" / "review_shortlist.json")
    args = parser.parse_args()
    if not args.manifest.is_file():
        raise FileNotFoundError(f"Candidate manifest not found: {args.manifest}")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise RuntimeError("Candidate manifest must be a JSON object")
    used = used_tracks.keys(used_tracks.load(ROOT))
    shortlist = select(manifest, used, args.limit)
    payload = {
        "status": "REVIEW_REQUIRED",
        "automatic_audio_quality_verdict": "NOT_PERFORMED",
        "human_listening_required": True,
        "rights_review_required": True,
        "candidate_count": len(shortlist),
        "candidates": [
            {
                "file": name,
                "title": item.get("title", ""),
                "artist_or_uploader": item.get("artist", ""),
                "source": item.get("discovery_source", ""),
                "source_page": item.get("page_url", ""),
                "license": item.get("license", ""),
                "license_url": item.get("license_url", ""),
                "duration_seconds": item.get("duration_seconds", 0),
                "sha256": item.get("sha256", ""),
                "metadata_evidence": item.get("metadata_evidence", {}),
                "approval_status": "UNREVIEWED - DO NOT PUBLISH",
            }
            for name, item in shortlist
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Created {len(shortlist)} quarantined review recommendations: {args.output}")
    print("No file was promoted, copied into songs/human, or approved for production.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
