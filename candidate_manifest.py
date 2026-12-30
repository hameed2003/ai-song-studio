"""Durable candidate manifest helpers shared by discovery adapters."""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


def _stable_url(value: str) -> str:
    parts = urlsplit(str(value or "").strip())
    if not parts.scheme or not parts.hostname:
        return ""
    return urlunsplit((parts.scheme.lower(), parts.hostname.lower(), parts.path.rstrip("/"), "", ""))


def save_candidate_manifest(path: Path, manifest: dict) -> None:
    if not isinstance(manifest, dict):
        raise ValueError("Candidate manifest must be a JSON object")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def render_candidate_review(manifest: dict, template_path: Path, review_path: Path) -> None:
    template = Path(template_path).read_text(encoding="utf-8")
    if "__DATA__" not in template:
        raise ValueError("Review template is missing its __DATA__ placeholder")
    data = json.dumps(manifest, ensure_ascii=False).replace("<", "\\u003c")
    review_path = Path(review_path)
    review_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = review_path.with_suffix(review_path.suffix + ".tmp")
    temporary.write_text(template.replace("__DATA__", data), encoding="utf-8")
    temporary.replace(review_path)


def reconcile_missing_candidate_history(history_path: Path, manifest_path: Path) -> dict:
    """Make expired/lost quarantined artifacts retryable instead of permanently skipped."""
    history_path = Path(history_path)
    manifest_path = Path(manifest_path)
    if not history_path.exists():
        return {"checked": 0, "retryable": 0}
    payload = json.loads(history_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("records"), dict):
        raise ValueError("Discovery history must contain a records object")
    manifest = {}
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("Candidate manifest must be an object")
    present_hashes = {
        str(item.get("sha256", "")).lower()
        for item in manifest.values() if isinstance(item, dict) and item.get("sha256")
    }
    present_pages = {
        _stable_url(item.get("page_url", ""))
        for item in manifest.values() if isinstance(item, dict) and item.get("page_url")
    }
    present_media = {
        _stable_url(item.get("direct_url", ""))
        for item in manifest.values() if isinstance(item, dict) and item.get("direct_url")
    }
    retryable = 0
    checked = 0
    for record in payload["records"].values():
        if not isinstance(record, dict) or record.get("status") != "candidate":
            continue
        checked += 1
        digest = str(record.get("sha256", "")).lower()
        page = _stable_url(record.get("page_url", ""))
        media = _stable_url(record.get("media_url", ""))
        present = (
            (digest and digest in present_hashes)
            or (page and page in present_pages)
            or (media and media in present_media)
        )
        if not present:
            record["status"] = "retryable"
            record["reason"] = (
                "Candidate quarantine artifact is missing or expired; eligible for rediscovery."
            )
            retryable += 1
    payload["record_count"] = len(payload["records"])
    temporary = history_path.with_suffix(history_path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(history_path)
    return {"checked": checked, "retryable": retryable}
