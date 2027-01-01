"""Run independent music sources with per-source timeouts and failure isolation.

A single provider timeout, HTTP error, bad response, or missing optional key must
not stop the other discovery providers. Each adapter owns its retries and
checkpoints its own candidates; this runner records the outcome of every source.
"""
from __future__ import annotations

import json
import os
import subprocess
from collections import Counter
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent
HEALTH_PATH = ROOT / "output" / "source_health.json"

SOURCE_HISTORY_PREFIXES = {
    "Openverse": "openverse:",
    "Internet Archive": "internet_archive:",
    "Uncommon Ear": "uncommon_ear:",
    "ccMixter": "ccmixter:",
    "Wikimedia Commons": "wikimedia_commons:",
    "Jamendo": "jamendo:",
}


def load_history_records(cwd: Path) -> dict:
    """Read the persistent ledger without ever replacing or repairing malformed data."""
    path = Path(cwd) / "discovery_history.json"
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    records = payload.get("records") if isinstance(payload, dict) else None
    return records if isinstance(records, dict) else {}


def candidate_queue_count(source_name: str, cwd: Path) -> int:
    """Count this source's current quarantine entries without changing their status."""
    path = Path(cwd) / "songs" / "candidates" / "candidate_manifest.json"
    if not path.exists():
        return 0
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    if not isinstance(manifest, dict):
        return 0
    return sum(
        1 for item in manifest.values()
        if isinstance(item, dict)
        and str(item.get("discovery_source") or "") == source_name
    )


def source_metrics(source_name: str, cwd: Path, before_records: dict) -> dict:
    """Summarize only history records changed by this provider during this run."""
    prefix = SOURCE_HISTORY_PREFIXES.get(source_name, "")
    records = load_history_records(cwd)
    changed = [
        item for key, item in records.items()
        if prefix and key.startswith(prefix)
        and isinstance(item, dict)
        and item != before_records.get(key)
    ]
    status_counts = Counter(str(item.get("status") or "unknown") for item in changed)
    license_rejections = []
    other_rejections = []
    retryable = []
    reasons = Counter()
    for item in changed:
        status = str(item.get("status") or "")
        reason = str(item.get("reason") or "").strip()
        if status == "rejected":
            if "licen" in reason.casefold():
                license_rejections.append(item)
            else:
                other_rejections.append(item)
            if reason:
                reasons[reason] += 1
        elif status == "retryable":
            retryable.append(item)
            if reason:
                reasons[reason] += 1
    downloaded = status_counts.get("candidate", 0)
    return {
        "records_processed_or_updated": len(changed),
        "new_candidates_downloaded_and_duration_checked": downloaded,
        "license_metadata_filter_passed_candidates": downloaded,
        "human_rights_review_still_required": downloaded,
        "candidates_currently_in_quarantine_from_source": candidate_queue_count(source_name, cwd),
        "license_metadata_rejections": len(license_rejections),
        "other_rejections": len(other_rejections),
        "duplicates_skipped": status_counts.get("duplicate", 0),
        "retryable_failures": len(retryable),
        "status_counts": dict(sorted(status_counts.items())),
        "rejection_reasons": [
            {"reason": reason, "count": count}
            for reason, count in reasons.most_common(20)
        ],
        "counting_note": (
            "Run counts are based on new or updated persistent-ledger records. "
            "A new candidate is counted only after its source adapter downloads it "
            "and validates its duration. The licence count means the source metadata "
            "passed the adapter's initial filter only; it is not legal clearance. "
            "Every candidate remains unreviewed and requires original-page rights "
            "verification and full human listening."
        ),
    }


SOURCE_SPECS = (
    {"name": "Openverse", "script": "fetch_openverse.py", "timeout_seconds": 9 * 60},
    {"name": "Internet Archive", "script": "fetch_internet_archive.py", "timeout_seconds": 10 * 60},
    {
        "name": "Uncommon Ear",
        "script": "fetch_uncommon_ear.py",
        "timeout_seconds": 6 * 60,
        "optional_gate": "uncommon_ear",
    },
    {"name": "ccMixter", "script": "fetch_ccmixter.py", "timeout_seconds": 10 * 60},
    {"name": "Wikimedia Commons", "script": "fetch_human_tracks.py", "timeout_seconds": 11 * 60},
    {
        "name": "Jamendo",
        "script": "fetch_jamendo.py",
        "timeout_seconds": 8 * 60,
        "optional_gate": "jamendo_commercial",
    },
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def optional_source_skip_reason(gate: str, env: dict[str, str]) -> str:
    if gate == "uncommon_ear" and not str(env.get("UNCOMMON_EAR_API_KEY", "")).strip():
        return (
            "API key not configured. Add UNCOMMON_EAR_API_KEY from a free Uncommon Ear account; "
            "all other sources are still searched."
        )
    if gate == "jamendo_commercial":
        authorized = str(env.get("JAMENDO_COMMERCIAL_API_AUTHORIZED", "")).strip().casefold()
        client_id = str(env.get("JAMENDO_CLIENT_ID", "")).strip()
        if authorized not in {"true", "1", "yes"}:
            return "Skipped until Jamendo explicitly authorizes commercial API use."
        if not client_id:
            return "Commercial API authorization is enabled but JAMENDO_CLIENT_ID is missing."
    return ""


def write_report(path: Path, report: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def summarize(results: list[dict]) -> dict:
    counts = {"success": 0, "failed": 0, "timeout": 0, "skipped": 0}
    for item in results:
        status = item.get("status")
        if status in counts:
            counts[status] += 1
    attempted_successes = counts["success"]
    attempted_failures = counts["failed"] + counts["timeout"]
    if attempted_successes and attempted_failures:
        overall = "partial_success"
    elif attempted_successes:
        overall = "success"
    elif attempted_failures:
        overall = "completed_with_source_errors"
    else:
        overall = "all_optional_sources_skipped"
    return {"overall_status": overall, "counts": counts}


def run_sources(
    sources: tuple[dict, ...] | list[dict] = SOURCE_SPECS,
    *,
    env: dict[str, str] | None = None,
    cwd: Path = ROOT,
    report_path: Path = HEALTH_PATH,
    runner: Callable | None = None,
) -> dict:
    child_env = dict(os.environ if env is None else env)
    run_process = runner or subprocess.run
    report = {
        "schema_version": 1,
        "started_at": utc_now(),
        "policy": (
            "Independent providers; source failure never cancels the remaining providers. "
            "Candidates stay quarantined and are never automatically approved."
        ),
        "sources": [],
    }
    write_report(report_path, report)

    for spec in sources:
        name = str(spec["name"])
        script = str(spec["script"])
        record = {
            "name": name,
            "script": script,
            "timeout_seconds": int(spec.get("timeout_seconds", 300)),
            "started_at": utc_now(),
        }
        before_records = load_history_records(cwd)
        gate = str(spec.get("optional_gate", ""))
        skip_reason = optional_source_skip_reason(gate, child_env) if gate else ""
        if skip_reason:
            record.update(status="skipped", reason=skip_reason, return_code=None, elapsed_seconds=0.0)
            record["completed_at"] = utc_now()
            record["metrics"] = source_metrics(name, cwd, before_records)
            report["sources"].append(record)
            report.update(summarize(report["sources"]))
            write_report(report_path, report)
            print(f"[SOURCE SKIPPED] {name}: {skip_reason}", flush=True)
            continue

        script_path = Path(cwd) / script
        if not script_path.is_file():
            record.update(
                status="failed",
                reason=f"Source script not found: {script_path}",
                return_code=None,
                elapsed_seconds=0.0,
                completed_at=utc_now(),
            )
            record["metrics"] = source_metrics(name, cwd, before_records)
            report["sources"].append(record)
            report.update(summarize(report["sources"]))
            write_report(report_path, report)
            print(f"[SOURCE FAILED] {name}: script not found; continuing.", flush=True)
            continue

        started = time.monotonic()
        print(
            f"\n===== SOURCE START: {name} (timeout {record['timeout_seconds']}s) =====",
            flush=True,
        )
        try:
            completed = run_process(
                [sys.executable, "-u", script],
                cwd=str(cwd),
                env=child_env,
                timeout=record["timeout_seconds"],
                check=False,
            )
            code = int(getattr(completed, "returncode", 1))
            record.update(
                status="success" if code == 0 else "failed",
                return_code=code,
                reason="" if code == 0 else "Source exited non-zero; remaining providers will continue.",
            )
        except subprocess.TimeoutExpired:
            record.update(
                status="timeout",
                return_code=None,
                reason="Source exceeded its individual time limit; its partial checkpoints are preserved.",
            )
        except Exception as exc:
            record.update(
                status="failed",
                return_code=None,
                reason=f"{type(exc).__name__}: {exc}",
            )
        record["elapsed_seconds"] = round(time.monotonic() - started, 2)
        record["completed_at"] = utc_now()
        record["metrics"] = source_metrics(name, cwd, before_records)
        report["sources"].append(record)
        report.update(summarize(report["sources"]))
        write_report(report_path, report)
        print(
            f"===== SOURCE END: {name} status={record['status']} "
            f"elapsed={record['elapsed_seconds']}s "
            f"metrics={json.dumps(record['metrics'], ensure_ascii=False, sort_keys=True)} =====",
            flush=True,
        )

    report["completed_at"] = utc_now()
    report.update(summarize(report["sources"]))
    write_report(report_path, report)
    print("DISCOVERY SOURCE HEALTH " + json.dumps(summarize(report["sources"]), sort_keys=True), flush=True)
    return report


def main() -> int:
    run_sources()
    # Deliberately return success: provider failures are recorded, but do not
    # prevent review-page generation, capacity calculation, or other sources.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
