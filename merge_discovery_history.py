"""Safely merge two persistent discovery-history ledgers.

The tool is used when Actions runners finish from an older branch revision. It
preserves all source records, first/last-seen timestamps, query history, and
owner-approved/candidate/duplicate terminal states.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STATUS_PRIORITY = {
    "seen": 10,
    "processing": 20,
    "retryable": 30,
    "rejected": 40,
    "duplicate": 60,
    "candidate": 80,
    "approved": 100,
}


def parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def newest_record(records: list[dict]) -> dict:
    return max(
        records,
        key=lambda record: (
            int(record.get("policy_version", 0) or 0),
            parse_time(record.get("last_seen_at")) or datetime.min.replace(tzinfo=timezone.utc),
        ),
    )


def is_explicit_policy_rejection(record: dict) -> bool:
    if record.get("status") != "rejected":
        return False
    if record.get("policy_decision") in {"explicit_source_rejection", "source_disabled"}:
        return True
    reason = str(record.get("reason", ""))
    return reason.startswith((
        "Rejected from quarantine because",
        "Source disabled:",
        "Explicit source metadata identifies",
        "Title, API tags or filename explicitly identifies",
        "Title/category indicates speech, a cappella or isolated voice",
    ))


def merge_record(left: dict, right: dict) -> dict:
    if not isinstance(left, dict) or not isinstance(right, dict):
        raise ValueError("Discovery records must be JSON objects")

    winner = newest_record([left, right])
    older = right if winner is left else left
    merged = dict(winner)
    for key, value in older.items():
        if key not in merged or merged[key] in (None, "", [], {}):
            merged[key] = value

    for key in ("first_seen_at", "last_seen_at"):
        values = [value for value in (left.get(key), right.get(key)) if value]
        parsed = [(parse_time(value), value) for value in values]
        parsed = [(dt, value) for dt, value in parsed if dt is not None]
        if parsed:
            merged[key] = (
                min(parsed, key=lambda item: item[0])[1]
                if key == "first_seen_at"
                else max(parsed, key=lambda item: item[0])[1]
            )

    queries = []
    for record in (left, right):
        for query in record.get("queries", []) or []:
            if query and query not in queries:
                queries.append(query)
    merged["queries"] = queries[-12:]

    # Owner approval is absolute and must never be downgraded.
    approved_records = [
        record for record in (left, right) if record.get("status") == "approved"
    ]
    # Explicit content-policy/source-disable decisions outrank an unreviewed
    # candidate, but never outrank an owner-approved recording.
    explicit_rejections = [
        record for record in (left, right)
        if is_explicit_policy_rejection(record)
    ]
    if approved_records:
        selected = newest_record(approved_records)
        merged["status"] = "approved"
    elif explicit_rejections:
        # A verified content-policy rejection (e.g. an explicitly tagged a cappella
        # stem) must override an earlier generic candidate quarantine.
        selected = newest_record(explicit_rejections)
        merged["status"] = "rejected"
    else:
        terminal = [
            record for record in (left, right)
            if record.get("status") in {"approved", "candidate", "duplicate"}
        ]
        if terminal:
            preferred_status = max(
                (record.get("status") for record in terminal),
                key=lambda status: STATUS_PRIORITY.get(str(status), 0),
            )
            status_records = [
                record for record in terminal
                if record.get("status") == preferred_status
            ]
            selected = newest_record(status_records)
            merged["status"] = preferred_status
        else:
            # For non-terminal states, newer policy/timestamp wins. This prevents an
            # old rejection from suppressing a newer retryable or processing state.
            selected = winner
            if not selected.get("status"):
                other = right if winner is left else left
                selected = other if other.get("status") else selected
            if selected.get("status"):
                merged["status"] = selected["status"]

    if selected.get("reason"):
        merged["reason"] = selected["reason"]

    versions = [
        int(value or 0)
        for value in (left.get("policy_version"), right.get("policy_version"))
        if value is not None
    ]
    if versions:
        merged["policy_version"] = max(versions)

    return merged


def merge_ledgers(base: dict, incoming: dict, disabled_sources: set[str] | None = None) -> dict:
    if not isinstance(base, dict) or not isinstance(incoming, dict):
        raise ValueError("Both discovery ledgers must be JSON objects")
    base_records = base.get("records", {})
    incoming_records = incoming.get("records", {})
    if not isinstance(base_records, dict) or not isinstance(incoming_records, dict):
        raise ValueError("Each discovery ledger must contain a records object")

    disabled = {str(source).strip().casefold().replace(" ", "_") for source in (disabled_sources or set())}
    records = {key: dict(value) for key, value in base_records.items() if isinstance(value, dict)}
    for key, value in incoming_records.items():
        if not isinstance(value, dict):
            continue
        if key in records:
            records[key] = merge_record(records[key], value)
        else:
            records[key] = dict(value)

    for record in records.values():
        source = str(record.get("source", "")).strip().casefold().replace(" ", "_")
        if source in disabled and record.get("status") in {"candidate", "seen", "processing", "retryable"}:
            record["status"] = "rejected"
            record["policy_decision"] = "source_disabled"
            record["reason"] = (
                "Source disabled: uploader provenance and recording-level rights "
                "could not be verified reliably by automated discovery."
            )

    return {
        "schema_version": max(
            int(base.get("schema_version", 1) or 1),
            int(incoming.get("schema_version", 1) or 1),
        ),
        "record_count": len(records),
        "records": dict(sorted(records.items())),
    }


def merge_files(base_path: Path, incoming_path: Path, output_path: Path) -> dict:
    base = json.loads(Path(base_path).read_text(encoding="utf-8"))
    incoming = json.loads(Path(incoming_path).read_text(encoding="utf-8"))
    merged = merge_ledgers(base, incoming)
    Path(output_path).write_text(
        json.dumps(merged, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return merged


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("incoming", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--disable-source",
        action="append",
        default=[],
        help="Mark non-approved records from this source as rejected during merge.",
    )
    args = parser.parse_args()
    base = json.loads(args.base.read_text(encoding="utf-8"))
    incoming = json.loads(args.incoming.read_text(encoding="utf-8"))
    merged = merge_ledgers(base, incoming, set(args.disable_source))
    args.output.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Merged discovery history: {merged['record_count']} unique source records.")


if __name__ == "__main__":
    main()
