import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from candidate_previews import (
    allowed_preview_redirect,
    build_previews,
    preview_request_headers,
)


class CandidatePreviewTests(unittest.TestCase):
    def test_ccmixter_preview_sets_required_track_page_referer(self):
        headers = preview_request_headers(
            "https://ccmixter.org/content/artist/song.mp3",
            "https://ccmixter.org/files/artist/12345",
        )
        self.assertEqual(headers["Referer"], "https://ccmixter.org/files/artist/12345")
        self.assertEqual(headers["Origin"], "https://ccmixter.org")
        self.assertIn("Mozilla/5.0", headers["User-Agent"])

    def test_ccmixter_preview_fails_closed_without_valid_referer(self):
        with self.assertRaisesRegex(ValueError, "requires the original"):
            preview_request_headers(
                "https://ccmixter.org/content/artist/song.mp3",
                "https://example.org/not-a-track",
            )

    def test_source_redirects_remain_within_trusted_provider_family(self):
        self.assertTrue(allowed_preview_redirect(
            "https://ccmixter.org/content/artist/song.mp3",
            "https://www.ccmixter.org/content/artist/song.mp3",
        ))
        self.assertFalse(allowed_preview_redirect(
            "https://ccmixter.org/content/artist/song.mp3",
            "https://evil.example/song.mp3",
        ))
        self.assertTrue(allowed_preview_redirect(
            "https://archive.org/download/item/song.mp3",
            "https://ia800.us.archive.org/0/items/item/song.mp3",
        ))

    def test_religious_candidates_are_excluded_before_preview_download(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest_path = root / "candidate_manifest.json"
            preview_dir = root / "previews"
            common = {
                "discovery_source": "ccMixter",
                "approval_status": "UNREVIEWED - DO NOT PUBLISH",
                "direct_url": "https://ccmixter.org/content/artist/song.mp3",
                "page_url": "https://ccmixter.org/files/artist/12345",
                "metadata_evidence": {"vocal_metadata_level": "high"},
            }
            manifest_path.write_text(json.dumps({
                "secular.mp3": {**common, "title": "Cowboy's Last Ride"},
                "religious.mp3": {**common, "title": "Byrd 4-Part Mass - Sanctus"},
            }), encoding="utf-8")

            with patch("candidate_previews.make_preview") as make_preview:
                report = build_previews(manifest_path, preview_dir, limit=2)

            self.assertEqual(report["candidate_count"], 1)
            self.assertEqual(report["created"], 1)
            make_preview.assert_called_once()
            saved = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertNotIn("preview_status", saved["religious.mp3"])
            self.assertEqual(saved["secular.mp3"]["preview_status"], "ready")

    def test_preview_builder_passes_page_referer_and_reports_provider_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest_path = root / "candidate_manifest.json"
            preview_dir = root / "previews"
            manifest_path.write_text(json.dumps({
                "ccmixter_song.mp3": {
                    "title": "Song",
                    "discovery_source": "ccMixter",
                    "approval_status": "UNREVIEWED - DO NOT PUBLISH",
                    "direct_url": "https://ccmixter.org/content/artist/song.mp3",
                    "page_url": "https://ccmixter.org/files/artist/12345",
                    "metadata_evidence": {"vocal_metadata_level": "high"},
                }
            }), encoding="utf-8")

            with patch("candidate_previews.make_preview") as make_preview:
                report = build_previews(manifest_path, preview_dir, limit=1)

            make_preview.assert_called_once_with(
                "https://ccmixter.org/content/artist/song.mp3",
                unittest.mock.ANY,
                referer="https://ccmixter.org/files/artist/12345",
            )
            self.assertEqual(report["created"], 1)
            self.assertEqual(report["playable_preview_count"], 1)
            self.assertEqual(report["by_source"]["ccMixter"]["created"], 1)
            saved = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(
                saved["ccmixter_song.mp3"]["approval_status"],
                "UNREVIEWED - DO NOT PUBLISH",
            )


if __name__ == "__main__":
    unittest.main()
