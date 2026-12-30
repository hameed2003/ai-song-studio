import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from production_capacity import capacity_summary, candidate_pool


class ProductionCapacityTests(unittest.TestCase):
    def test_approved_minutes_ready_for_new_video(self):
        result = capacity_summary(1265, 600, target_seconds=1201, candidate_count=8)
        self.assertEqual(result["status"], "ready_to_build")
        self.assertEqual(result["approved_unused_seconds"], 1265)
        self.assertEqual(result["candidate_count"], 8)

    def test_review_queue_can_fill_remaining_gap(self):
        result = capacity_summary(417, 900, target_seconds=1201, candidate_count=5)
        self.assertEqual(result["status"], "review_queue_can_fill_gap")
        self.assertGreater(result["approved_shortfall_minutes"], 0)
        self.assertGreaterEqual(
            result["projected_minutes_if_all_candidates_are_reviewed_and_approved"], 20
        )

    def test_more_discovery_is_needed(self):
        result = capacity_summary(417, 240, target_seconds=1201, candidate_count=2)
        self.assertEqual(result["status"], "more_discovery_needed")
        self.assertLess(
            result["projected_minutes_if_all_candidates_are_reviewed_and_approved"], 20
        )

    def test_candidate_pool_never_counts_bad_hash_or_weak_vocal_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            good_bytes = b"good track file"
            (root / "good.mp3").write_bytes(good_bytes)
            (root / "weak.mp3").write_bytes(b"weak metadata file")
            digest = hashlib.sha256(good_bytes).hexdigest()
            manifest = {
                "good.mp3": {
                    "license": "CC BY 4.0",
                    "license_url": "https://creativecommons.org/licenses/by/4.0/",
                    "duration_seconds": 180,
                    "sha256": digest,
                    "page_url": "https://ccmixter.org/files/a/1",
                    "title": "Good song",
                    "artist": "Artist",
                    "metadata_evidence": {"vocal_metadata_level": "high"},
                },
                "weak.mp3": {
                    "license": "CC BY 4.0",
                    "license_url": "https://creativecommons.org/licenses/by/4.0/",
                    "duration_seconds": 180,
                    "sha256": "0" * 64,
                    "page_url": "https://ccmixter.org/files/a/2",
                    "title": "Possible instrumental",
                    "artist": "Artist",
                    "metadata_evidence": {"vocal_metadata_level": "low"},
                },
            }
            manifest_path = root / "candidate_manifest.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            seconds, count = candidate_pool(root, manifest_path, set())
            self.assertEqual(seconds, 180)
            self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
