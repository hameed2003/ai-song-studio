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
            "acapella.mp3": {
                "discovery_source": "ccMixter",
                "discovery_tags": "female vocals acappella ballad",
                "source_page_tags": ["acappella", "female vocals"],
            },
            "ccplus-stem.mp3": {
                "discovery_source": "ccMixter",
                "source_page_tags": ["ccplus stem", "female vocals", "guitar"],
            },
            "full-stems.mp3": {
                "discovery_source": "ccMixter",
                "title": "We The People (Full Stems)",
                "source_page_tags": ["male vocals", "guitar"],
            },
            "tagged-stems.mp3": {
                "discovery_source": "ccMixter",
                "title": "Complete Vocal Song",
                "source_page_tags": ["male vocals", "guitar", "stems"],
            },
            "commons_song.ogg": {"discovery_source": "Wikimedia Commons"},
        }
        kept, removed = prune_manifest(manifest, {"internet_archive"})
        self.assertEqual(set(removed), {"ia_song.mp3", "acapella.mp3", "ccplus-stem.mp3", "full-stems.mp3"})
        self.assertEqual(set(kept), {"cc_song.mp3", "commons_song.ogg", "tagged-stems.mp3"})
        self.assertEqual(kept["cc_song.mp3"]["audio_screening"]["status"], "not_run")
        self.assertIn("positive controls", kept["cc_song.mp3"]["audio_screening"]["reason"])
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

    def test_history_records_for_pruned_ccmixter_candidates_become_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "review_template.html").write_text("__DATA__", encoding="utf-8")
            (root / "stem.mp3").write_bytes(b"stem")
            (root / "candidate_manifest.json").write_text(json.dumps({
                "stem.mp3": {
                    "discovery_source": "ccMixter",
                    "title": "Vocal stem",
                    "page_url": "https://ccmixter.org/files/artist/12345",
                    "source_page_tags": ["ccplus stem", "female vocals"],
                }
            }))
            history_path = root / "discovery_history.json"
            history_path.write_text(json.dumps({
                "schema_version": 1,
                "record_count": 1,
                "records": {
                    "ccmixter:12345": {
                        "source": "ccmixter",
                        "source_id": "12345",
                        "status": "candidate",
                        "reason": "Downloaded and quarantined",
                    }
                },
            }))
            prune_directory(
                root, set(), root / "review_template.html", history_path
            )
            ledger = json.loads(history_path.read_text(encoding="utf-8"))
            self.assertEqual(ledger["records"]["ccmixter:12345"]["status"], "rejected")
            self.assertIn("ccplus stem", ledger["records"]["ccmixter:12345"]["reason"])
            self.assertFalse((root / "stem.mp3").exists())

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

    def test_ccmixter_attribution_label_is_normalized_to_importable_https_cc_by(self):
        manifest = {
            "legacy_ccmixter.mp3": {
                "discovery_source": "ccMixter",
                "license": "Attribution (3.0)",
                "license_url": "http://creativecommons.org/licenses/by/3.0/",
                "discovery_tags": "male vocals guitar",
            }
        }
        kept, removed = prune_manifest(manifest, set())
        self.assertEqual(removed, [])
        item = kept["legacy_ccmixter.mp3"]
        self.assertEqual(item["license"], "CC BY 3.0")
        self.assertEqual(item["license_url"], "https://creativecommons.org/licenses/by/3.0/")


if __name__ == "__main__":
    unittest.main()
