import json
import tempfile
import unittest
from pathlib import Path

from candidate_manifest import (
    reconcile_missing_candidate_history,
    render_candidate_review,
    save_candidate_manifest,
)


class CandidateManifestTests(unittest.TestCase):
    def test_manifest_save_is_atomic_and_review_is_refreshed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest_path = root / "candidate_manifest.json"
            template = root / "review_template.html"
            review = root / "review.html"
            template.write_text("<script>const data = __DATA__;</script>", encoding="utf-8")
            manifest = {"one.mp3": {"title": "One", "page_url": "https://example.org/one"}}
            save_candidate_manifest(manifest_path, manifest)
            render_candidate_review(manifest, template, review)
            self.assertEqual(json.loads(manifest_path.read_text()), manifest)
            self.assertIn('"One"', review.read_text(encoding="utf-8"))
            self.assertFalse(manifest_path.with_suffix(".json.tmp").exists())
            self.assertFalse(review.with_suffix(".html.tmp").exists())

    def test_missing_candidate_artifact_records_become_retryable(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            history = root / "discovery_history.json"
            manifest = root / "candidate_manifest.json"
            history.write_text(json.dumps({
                "schema_version": 1,
                "record_count": 2,
                "records": {
                    "ccmixter:10": {
                        "status": "candidate",
                        "page_url": "https://ccmixter.org/files/a/10",
                    },
                    "openverse:20": {
                        "status": "candidate",
                        "page_url": "https://commons.wikimedia.org/wiki/File:kept.mp3",
                    },
                    "ccmixter:30": {"status": "approved"},
                },
            }), encoding="utf-8")
            manifest.write_text(json.dumps({
                "kept.mp3": {
                    "page_url": "https://commons.wikimedia.org/wiki/File:kept.mp3",
                }
            }), encoding="utf-8")
            result = reconcile_missing_candidate_history(history, manifest)
            records = json.loads(history.read_text(encoding="utf-8"))["records"]
            self.assertEqual(result, {"checked": 2, "retryable": 1})
            self.assertEqual(records["ccmixter:10"]["status"], "retryable")
            self.assertEqual(records["openverse:20"]["status"], "candidate")
            self.assertEqual(records["ccmixter:30"]["status"], "approved")


if __name__ == "__main__":
    unittest.main()
