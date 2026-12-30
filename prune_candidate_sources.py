"""Prune candidates from disabled sources and remove failed model verdicts.

Only files named by the shared quarantine manifest are eligible for deletion.
This utility never touches songs/human or approved production files.
"""
from __future__ import annotations

import argparse
import json
import re
import urllib.parse
from pathlib import Path

from candidate_evidence import evaluate_candidate_metadata
from fetch_ccmixter import normalize_commercial_license


SCREENING_NOTE = (
    "Automated audio classification is disabled: YAMNet rejected all 7 "
    "owner-approved positive controls. Human listening is required."
)


def normalize_source(value: str) -> str:
    return str(value or "").strip().casefold().replace(" ", "_")


def explicit_candidate_rejection_reason(filename: str, item: dict) -> str | None:
    """Reject only source metadata that explicitly identifies an a cappella/stem file."""
    if normalize_source(item.get("discovery_source")) != "ccmixter":
        return None
    parts = [str(item.get("title") or ""), str(filename)]
    discovery_tags = item.get("discovery_tags") or ""
    page_tags = item.get("source_page_tags") or []
    if isinstance(discovery_tags, list):
        parts.extend(str(value) for value in discovery_tags)
    else:
        parts.append(str(discovery_tags))
    if isinstance(page_tags, list):
        parts.extend(str(value) for value in page_tags)
    else:
        parts.append(str(page_tags))
    combined = " ".join(parts).casefold()
    terms = (
        "a cappella", "a capella", "acapella", "acappella",
        "ccplus stem", "vocal stem", "isolated vocal", "isolated vocals",
        "full stems", "full stem", "isolated stem", "isolated stems",
        "instrumental only", "instrumental-only", "backing track", "karaoke",
    )
    for term in terms:
        if re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", combined):
            return (
                "Rejected from quarantine because ccMixter source metadata explicitly "
                f"identifies a cappella/isolated-stem content: {term}"
            )
    return None


def source_record_key(item: dict, filename: str) -> str | None:
    source = normalize_source(item.get("discovery_source"))
    page_url = str(item.get("page_url") or "")
    path = urllib.parse.urlparse(page_url).path.rstrip("/")
    if source == "ccmixter":
        source_id = path.rsplit("/", 1)[-1]
        return f"ccmixter:{source_id}" if source_id.isdigit() else None
    if source == "internet_archive":
        parts = [part for part in path.split("/") if part]
        if len(parts) >= 2 and parts[0] == "details":
            return f"internet_archive:{parts[1]}"
    return None


def prune_manifest(
    manifest: dict,
    disabled_sources: set[str],
) -> tuple[dict, list[str]]:
    if not isinstance(manifest, dict):
        raise ValueError("Candidate manifest must be a JSON object")

    disabled = {normalize_source(source) for source in disabled_sources}
    kept = {}
    removed = []
    for filename, raw in manifest.items():
        if not isinstance(raw, dict):
            raise ValueError(f"Candidate entry {filename!r} must be a JSON object")
        item = dict(raw)
        source = normalize_source(item.get("discovery_source"))
        if source in disabled or explicit_candidate_rejection_reason(str(filename), item):
            removed.append(str(filename))
            continue

        if source == "ccmixter":
            normalized_license = normalize_commercial_license(
                str(item.get("license_url") or ""),
                str(item.get("license") or ""),
            )
            if normalized_license:
                item["license"], item["license_url"] = normalized_license

        item["audio_screening"] = {
            "model": "YAMNet retired after failed positive-control calibration",
            "status": "not_run",
            "reason": SCREENING_NOTE,
            "human_review_still_required": True,
        }
        item["screening_role"] = "no_automated_content_verdict"
        item["human_listening_required"] = True
        item["metadata_evidence"] = evaluate_candidate_metadata(item)
        kept[str(filename)] = item

    return kept, removed


def write_json_atomic(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def render_review_page(manifest: dict, template_path: Path, review_path: Path) -> None:
    template = template_path.read_text(encoding="utf-8")
    data = json.dumps(manifest, ensure_ascii=False).replace("<", "\\u003c")
    if "__DATA__" not in template:
        raise ValueError("Review template is missing its __DATA__ placeholder")
    review_path.write_text(template.replace("__DATA__", data), encoding="utf-8")


def prune_directory(
    directory: Path,
    disabled_sources: set[str],
    template_path: Path,
    history_path: Path | None = None,
) -> dict:
    directory = Path(directory).resolve()
    manifest_path = directory / "candidate_manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Candidate manifest not found: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Candidate manifest is unreadable; refusing to prune: {exc}") from exc

    kept, removed = prune_manifest(manifest, disabled_sources)
    targets = []
    removal_reasons = {}
    for filename in removed:
        target = (directory / filename).resolve()
        if target.parent != directory:
            raise ValueError(f"Refusing to delete a path outside the candidate directory: {filename}")
        targets.append(target)
        item = manifest[filename]
        source = normalize_source(item.get("discovery_source"))
        if source in {normalize_source(value) for value in disabled_sources}:
            removal_reasons[filename] = (
                f"Source disabled: {source} candidates are not accepted from the automatic workflow."
            )
        else:
            removal_reasons[filename] = explicit_candidate_rejection_reason(filename, item) or "Explicit source metadata rejection"

    history = None
    if history_path is not None and Path(history_path).is_file():
        try:
            history = json.loads(Path(history_path).read_text(encoding="utf-8"))
            if not isinstance(history, dict) or not isinstance(history.get("records"), dict):
                raise ValueError("Discovery history must contain a records object")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            raise RuntimeError(f"Discovery history is unreadable; refusing to prune: {exc}") from exc

    removed_bytes = 0
    for target in targets:
        if target.is_file():
            removed_bytes += target.stat().st_size
            target.unlink()

    write_json_atomic(manifest_path, kept)

    if history is not None:
        records = history["records"]
        for filename in removed:
            key = source_record_key(manifest[filename], filename)
            if not key or key not in records:
                continue
            record = records[key]
            if record.get("status") in {"approved", "duplicate"}:
                continue
            record["status"] = "rejected"
            record["policy_decision"] = "explicit_source_rejection"
            record["reason"] = removal_reasons[filename]
        history["record_count"] = len(records)
        write_json_atomic(Path(history_path), history)

    render_review_page(kept, Path(template_path), directory / "review.html")
    return {
        "before": len(manifest),
        "after": len(kept),
        "removed": len(removed),
        "removed_files": removed,
        "removed_bytes": removed_bytes,
        "removed_reasons": removal_reasons,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("songs/candidates"))
    parser.add_argument("--review-template", type=Path, default=Path("review_template.html"))
    parser.add_argument("--history", type=Path, default=Path("discovery_history.json"))
    parser.add_argument(
        "--disable-source",
        action="append",
        default=[],
        required=True,
    )
    args = parser.parse_args()
    report = prune_directory(args.directory, set(args.disable_source), args.review_template, args.history)
    print(
        f"Candidate queue pruned: {report['before']} -> {report['after']} entries; "
        f"{report['removed']} explicit non-song/disabled-source files removed "
        f"({report['removed_bytes']} bytes).",
        flush=True,
    )


if __name__ == "__main__":
    main()
