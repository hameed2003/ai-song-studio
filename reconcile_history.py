"""Reopen ledger candidates whose quarantined file is no longer available."""
from __future__ import annotations

import json
from pathlib import Path

from discovery_history import DiscoveryHistory

ROOT = Path(__file__).resolve().parent


def reconcile(history: DiscoveryHistory, manifest: dict) -> int:
    hashes = {str(item.get("sha256", "")).lower() for item in manifest.values() if isinstance(item, dict)}
    reopened = 0
    for record in history.records.values():
        if record.get("status") == "candidate" and str(record.get("sha256", "")).lower() not in hashes:
            record["status"] = "retryable"
            record.pop("sha256", None)  # or the re-download matches itself as a duplicate
            record["reason"] = "Quarantined file was lost; eligible for download again"
            reopened += 1
    return reopened


def main() -> None:
    history = DiscoveryHistory(ROOT / "discovery_history.json")
    path = ROOT / "songs" / "candidates" / "candidate_manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    count = reconcile(history, manifest)
    history.save()
    print(f"Lost candidates reopened: {count}")


if __name__ == "__main__":
    main()
