"""Render the candidate review page, carrying existing approvals into it."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _js(value) -> str:
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def render(manifest: dict, template_path: Path, review_path: Path, approved_path: Path | None = None) -> None:
    template = Path(template_path).read_text(encoding="utf-8")
    if "__DATA__" not in template:
        raise ValueError("Review template is missing its __DATA__ placeholder")
    approved_path = Path(approved_path or ROOT / "approved.json")
    # An unreadable approval file must stop rendering: saving would drop approvals.
    approved = json.loads(approved_path.read_text(encoding="utf-8")) if approved_path.exists() else {}
    values = {"__DATA__": _js(manifest), "__APPROVED__": _js(approved)}
    page = re.sub("__DATA__|__APPROVED__", lambda match: values[match.group(0)], template)
    Path(review_path).write_text(page, encoding="utf-8")


def extract_manifest_from_review_page(review_path: Path) -> dict:
    """Recover candidate metadata from a compact review HTML artifact.

    This supports metadata-only artifact retention: candidate audio is streamed
    from its original source, while its manifest survives between Actions runs.
    """
    page = Path(review_path).read_text(encoding="utf-8")
    marker = "const data = "
    start = page.find(marker)
    if start < 0:
        raise ValueError("Review page does not contain the candidate data object")
    payload = page[start + len(marker):].lstrip()
    try:
        manifest, _ = json.JSONDecoder().raw_decode(payload)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Review page contains invalid candidate JSON: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError("Candidate data in review page must be a JSON object")
    return manifest


def main() -> None:
    directory = ROOT / "songs" / "candidates"
    manifest_path = directory / "candidate_manifest.json"
    if manifest_path.is_file():
        render(json.loads(manifest_path.read_text(encoding="utf-8")),
               ROOT / "review_template.html", directory / "review.html")


if __name__ == "__main__":
    main()
