"""Prune candidates from disabled sources and remove failed model verdicts.

Only files named by the shared quarantine manifest are eligible for deletion.
This utility never touches songs/human or approved production files.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


SCREENING_NOTE = (
    "Automated audio classification is disabled: YAMNet rejected all 7 "
    "owner-approved positive controls. Human listening is required."
)


def normalize_source(value: str) -> str:
    return str(value or "").strip().casefold().replace(" ", "_")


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
        if source in disabled:
            removed.append(str(filename))
            continue

        item["audio_screening"] = {
            "model": "YAMNet retired after failed positive-control calibration",
            "status": "not_run",
            "reason": SCREENING_NOTE,
            "human_review_still_required": True,
        }
        item["screening_role"] = "no_automated_content_verdict"
        item["human_listening_required"] = True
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
    for filename in removed:
        target = (directory / filename).resolve()
        if target.parent != directory:
            raise ValueError(f"Refusing to delete a path outside the candidate directory: {filename}")
        targets.append(target)

    removed_bytes = 0
    for target in targets:
        if target.is_file():
            removed_bytes += target.stat().st_size
            target.unlink()

    write_json_atomic(manifest_path, kept)
    render_review_page(kept, Path(template_path), directory / "review.html")
    return {
        "before": len(manifest),
        "after": len(kept),
        "removed": len(removed),
        "removed_files": removed,
        "removed_bytes": removed_bytes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("songs/candidates"))
    parser.add_argument("--review-template", type=Path, default=Path("review_template.html"))
    parser.add_argument(
        "--disable-source",
        action="append",
        default=[],
        required=True,
    )
    args = parser.parse_args()
    report = prune_directory(args.directory, set(args.disable_source), args.review_template)
    print(
        f"Candidate queue pruned: {report['before']} -> {report['after']} entries; "
        f"{report['removed']} disabled-source files removed "
        f"({report['removed_bytes']} bytes).",
        flush=True,
    )


if __name__ == "__main__":
    main()
