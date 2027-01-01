import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from run_discovery import run_sources, optional_source_skip_reason, source_metrics


class DiscoveryRunnerTests(unittest.TestCase):
    def test_source_metrics_report_playable_candidates_and_rejection_reasons(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            records = {
                "ccmixter:1": {
                    "status": "candidate", "reason": "Downloaded and validated",
                    "last_seen_at": "2027-01-01T00:01:00+00:00",
                },
                "ccmixter:2": {
                    "status": "rejected", "reason": "Incompatible license: CC BY-NC",
                    "last_seen_at": "2027-01-01T00:01:10+00:00",
                },
                "ccmixter:3": {
                    "status": "rejected", "reason": "Duration outside limits",
                    "last_seen_at": "2027-01-01T00:01:20+00:00",
                },
                "openverse:4": {
                    "status": "candidate", "reason": "Different provider",
                    "last_seen_at": "2027-01-01T00:01:30+00:00",
                },
            }
            (root / "discovery_history.json").write_text(
                __import__("json").dumps({"records": records}), encoding="utf-8"
            )
            before = {"ccmixter:3": records["ccmixter:3"]}
            metrics = source_metrics("ccMixter", root, before)
            self.assertEqual(metrics["records_processed_or_updated"], 2)
            self.assertEqual(metrics["new_candidates_downloaded_and_duration_checked"], 1)
            self.assertEqual(metrics["license_metadata_filter_passed_candidates"], 1)
            self.assertEqual(metrics["license_metadata_rejections"], 1)
            self.assertEqual(metrics["other_rejections"], 0)
            self.assertEqual(metrics["status_counts"]["candidate"], 1)
            self.assertEqual(metrics["rejection_reasons"][0]["count"], 1)

    def test_one_source_failure_does_not_stop_later_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "bad.py").write_text("pass")
            (root / "good.py").write_text("pass")
            runner = Mock(side_effect=[
                subprocess.CompletedProcess(["python"], 1),
                subprocess.CompletedProcess(["python"], 0),
            ])
            report = run_sources(
                [
                    {"name": "Bad", "script": "bad.py", "timeout_seconds": 5},
                    {"name": "Good", "script": "good.py", "timeout_seconds": 5},
                ],
                env={},
                cwd=root,
                report_path=root / "output" / "health.json",
                runner=runner,
            )
            self.assertEqual(runner.call_count, 2)
            self.assertEqual(
                [source["status"] for source in report["sources"]],
                ["failed", "success"],
            )
            self.assertEqual(report["overall_status"], "partial_success")

    def test_timeout_is_recorded_and_next_source_still_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "slow.py").write_text("pass")
            (root / "next.py").write_text("pass")
            runner = Mock(side_effect=[
                subprocess.TimeoutExpired(["python"], timeout=1),
                subprocess.CompletedProcess(["python"], 0),
            ])
            report = run_sources(
                [
                    {"name": "Slow", "script": "slow.py", "timeout_seconds": 1},
                    {"name": "Next", "script": "next.py", "timeout_seconds": 5},
                ],
                env={},
                cwd=root,
                report_path=root / "health.json",
                runner=runner,
            )
            self.assertEqual(
                [source["status"] for source in report["sources"]],
                ["timeout", "success"],
            )
            self.assertEqual(runner.call_count, 2)

    def test_missing_optional_api_key_skips_only_that_source(self):
        self.assertIn("UNCOMMON_EAR_API_KEY", optional_source_skip_reason("uncommon_ear", {}))
        self.assertIn(
            "commercial API",
            optional_source_skip_reason("jamendo_commercial", {
                "JAMENDO_CLIENT_ID": "demo",
                "JAMENDO_COMMERCIAL_API_AUTHORIZED": "false",
            }),
        )
        self.assertEqual(
            optional_source_skip_reason("uncommon_ear", {"UNCOMMON_EAR_API_KEY": "ue_test"}),
            "",
        )

    def test_missing_script_is_recorded_without_stopping_following_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "good.py").write_text("pass")
            runner = Mock(return_value=subprocess.CompletedProcess(["python"], 0))
            report = run_sources(
                [
                    {"name": "Missing", "script": "missing.py", "timeout_seconds": 5},
                    {"name": "Good", "script": "good.py", "timeout_seconds": 5},
                ],
                env={},
                cwd=root,
                report_path=root / "health.json",
                runner=runner,
            )
            self.assertEqual(report["sources"][0]["status"], "failed")
            self.assertEqual(report["sources"][1]["status"], "success")
            self.assertEqual(runner.call_count, 1)


if __name__ == "__main__":
    unittest.main()
