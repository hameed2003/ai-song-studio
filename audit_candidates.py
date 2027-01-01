"""Check the quarantine for duplicates, licence, file and ledger problems."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

import used_tracks
from fetch_human_tracks import allowed_license, is_public_source_host, validate_approval

ROOT = Path(__file__).resolve().parent


def audit(root: Path, directory: Path) -> dict:
    manifest = json.loads((directory / "candidate_manifest.json").read_text(encoding="utf-8"))
    history = json.loads((root / "discovery_history.json").read_text(encoding="utf-8"))["records"]
    approved = json.loads((root / "approved.json").read_text(encoding="utf-8"))
    approved_hashes = {str(v.get("sha256", "")).lower() for v in approved.values()}
    used = used_tracks.keys(used_tracks.load(root))
    ledger = {str(v.get("sha256", "")).lower() for v in history.values()}
    counts = Counter(str(v.get("sha256", "")).lower() for v in manifest.values())
    problems: dict[str, list[str]] = {}
    ready = []
    for name, item in manifest.items():
        found = []
        digest = str(item.get("sha256", "")).lower()
        path = directory / name
        if path.is_file():
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                found.append("hash_mismatch")
        else:
            # Audio is intentionally not retained in Actions artifacts. The review
            # page streams the original source URL; the owner-approved import later
            # downloads the exact hash-verified recording again.
            direct = urlparse(str(item.get("direct_url", "")))
            host = (direct.hostname or "").lower()
            streamable = (
                direct.scheme == "https"
                and (
                    host == "upload.wikimedia.org"
                    or (host == "ccmixter.org" and direct.path.startswith("/content/"))
                    or (
                        (host == "jamendo.com" or host.endswith(".jamendo.com"))
                        and direct.path.startswith("/download/track/")
                    )
                    or (
                        (host == "archive.org" or host.endswith(".archive.org"))
                        and direct.path.startswith("/download/")
                    )
                    or (
                        str(item.get("discovery_source", "")).strip().casefold() == "uncommon ear"
                        and host == (urlparse(str(item.get("page_url", ""))).hostname or "").lower()
                        and is_public_source_host(host)
                    )
                )
            )
            if not streamable:
                found.append("missing_file_and_unplayable_source")
        if counts[digest] > 1:
            found.append("duplicate_in_queue")
        if digest in approved_hashes:
            found.append("already_approved")
        if {digest, str(item.get("page_url", "")).lower().rstrip("/")} & used:
            found.append("already_used_in_video")
        if digest not in ledger:
            found.append("not_in_history")
        if not allowed_license(str(item.get("license", "")), str(item.get("license_url", ""))):
            found.append("licence_not_allowed")
        # Simulated approval only, to learn whether production could import it.
        trial = {**item, "approval_status": "APPROVED BY OWNER", "approved": True,
                 "human_reviewed": True, "rights_verified": True,
                 "rights_reviewed": True,
                 "rights_review_basis": (
                     "AUDIT SIMULATION ONLY: placeholder used to test source URL and file importability; "
                     "this is not a real recording/composition rights review."
                 ),
                 "commercial_use_allowed": True,
                 "compilation_redistribution_allowed": True, "content_type": "vocal_with_instrumental",
                 # These package values are an audit-only simulation of the required
                 # human classification step; they are never written to the approval file.
                 "music_genre": "pop", "vocal_profile": "male",
                 "package_id": "pop__male",
                 "package_classification_confirmed_by_owner": True,
                 # Explicitly synthetic: this tests whether the source could be imported
                 # after a hypothetical full owner review. It does not approve the candidate.
                 "english_vocals_confirmed": True,
                 "non_religious_content_confirmed": True}
        try:
            validate_approval(name, trial)
        except ValueError:
            found.append("not_importable")
        if found:
            problems[name] = found
        else:
            ready.append(name)
    return {"total": len(manifest), "ready_for_listening": len(ready),
            "issue_counts": dict(Counter(i for v in problems.values() for i in v)),
            "problems": problems}


def main() -> None:
    directory = ROOT / "songs" / "candidates"
    if not (directory / "candidate_manifest.json").is_file():
        print("No candidate manifest to audit.")
        return
    report = audit(ROOT, directory)
    (directory / "audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("AUDIT " + json.dumps({k: v for k, v in report.items() if k != "problems"}))
    for name, issues in report["problems"].items():
        print(f"AUDIT-ISSUE {name}: {', '.join(issues)}")


if __name__ == "__main__":
    main()
