import json
import tempfile
import unittest
from pathlib import Path

from prune_candidate_sources import prune_directory, prune_manifest


class CandidatePruningTests(unittest.TestCase):
    def test_disabled_source_is_removed_and_model_verdict_is_cleared(self):
        manifest = {
            "ia_song.mp3": {"discovery_source": "Internet Archive"},
            "cc_song.mp3": {
                "discovery_source": "ccMixter",
                "audio_screening": {"status": "rejected", "model": "YAMNet"},
            },
            "commons_song.ogg": {"discovery_source": "Wikimedia Commons"},
        }
        kept, removed = prune_manifest(manifest, {"internet_archive"})
        self.assertEqual(removed, ["ia_song.mp3"])
        self.assertEqual(set(kept), {"cc_song.mp3", "commons_song.ogg"})
        self.assertEqual(kept["cc_song.mp3"]["audio_screening"]["status"], "not_run")
        self.assertIn("0 owner-approved positive controls", kept["cc_song.mp3"]["audio_screening"]["reason"])
        self.assertTrue(kept["cc_song.mp3"]["human_listening_required"])

    def test_directory_pruning_deletes_only_disabled_candidate_files_and_refreshes_review(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "review_template.html").write_text(
                "<script>const data = __DATA__;</script>", encoding="utf-8"
            )
            (root / "ia_song.mp3").write_bytes(b"untrusted candidate")
            (root / "cc_song.mp3").write_bytes(b"valid candidate")
            manifest = {
                "ia_song.mp3": {"discovery_source": "Internet Archive"},
                "cc_song.mp3": {"discovery_source": "ccMixter"},
            }
            (root / "candidate_manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            report = prune_directory(
                root, {"internet_archive"}, root / "review_template.html"
            )
            self.assertEqual(report["before"], 2)
            self.assertEqual(report["after"], 1)
            self.assertFalse((root / "ia_song.mp3").exists())
            self.assertTrue((root / "cc_song.mp3").exists())
            self.assertTrue((root / "review.html").exists())
            updated = json.loads((root / "candidate_manifest.json").read_text())
            self.assertEqual(list(updated), ["cc_song.mp3"])
            self.assertEqual(updated["cc_song.mp3"]["audio_screening"]["status"], "not_run")
            self.assertNotIn("__DATA__", (root / "review.html").read_text())

    def test_corrupt_manifest_fails_closed_without_deleting_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "review_template.html").write_text("__DATA__", encoding="utf-8")
            (root / "candidate_manifest.json").write_text("{broken", encoding="utf-8")
            (root / "ia_song.mp3").write_bytes(b"keep")
            with self.assertRaisesRegex(RuntimeError, "refusing to prune"):
                prune_directory(root, {"internet_archive"}, root / "review_template.html")
            self.assertTrue((root / "ia_song.mp3").exists())
            self.assertEqual((root / "candidate_manifest.json").read_text(), "{broken")

    def test_path_traversal_is_rejected_before_deleting_any_candidate(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "candidates"
            root.mkdir()
            outside = Path(folder) / "important.mp3"
            outside.write_bytes(b"must survive")
            (root / "safe.mp3").write_bytes(b"safe")
            (root / "candidate_manifest.json").write_text(json.dumps({
                "safe.mp3": {"discovery_source": "Internet Archive"},
                "../important.mp3": {"discovery_source": "Internet Archive"},
            }))
            (root / "review_template.html").write_text("__DATA__")
            with self.assertRaisesRegex(ValueError, "outside the candidate directory"):
                prune_directory(root, {"internet_archive"}, root / "review_template.html")
            self.assertTrue(outside.exists())
            self.assertTrue((root / "safe.mp3").exists())


if __name__ == "__main__":
    unittest.main()
