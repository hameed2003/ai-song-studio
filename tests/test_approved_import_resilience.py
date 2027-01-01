import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fetch_human_tracks


class ApprovedImportResilienceTests(unittest.TestCase):
    def test_one_invalid_approval_does_not_block_a_valid_track(self):
        audio = b"owner-reviewed track bytes"
        digest = hashlib.sha256(audio).hexdigest()
        valid = {
            "approval_status": "APPROVED BY OWNER",
            "approved": True,
            "human_reviewed": True,
            "rights_verified": True,
            "rights_reviewed": True,
            "rights_review_basis": "Owner checked the recording, composition and source credits.",
            "commercial_use_allowed": True,
            "compilation_redistribution_allowed": True,
            "content_type": "vocal_with_instrumental",
            "english_vocals_confirmed": True,
            "non_religious_content_confirmed": True,
            "music_genre": "pop",
            "vocal_profile": "male",
            "package_id": "pop__male",
            "package_classification_confirmed_by_owner": True,
            "direct_url": "https://ccmixter.org/content/testartist/song.mp3",
            "page_url": "https://ccmixter.org/files/testartist/12345",
            "sha256": digest,
            "license": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "title": "Valid Song",
            "artist": "Test Artist",
            "performer_confirmed": "Test Artist feat. Singer",
        }
        invalid = dict(valid)
        invalid["title"] = "Old Approval Missing English Confirmation"
        invalid.pop("english_vocals_confirmed")

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            approved_path = root / "approved.json"
            approved_path.write_text(json.dumps({
                "invalid.mp3": invalid,
                "valid.mp3": valid,
            }), encoding="utf-8")
            human_dir = root / "songs" / "human"
            output_path = root / "songs" / "approved_tracks.json"

            def fake_download(url, target, referer=None):
                Path(target).write_bytes(audio)

            with (
                patch.object(fetch_human_tracks, "APPROVED_INPUT", approved_path),
                patch.object(fetch_human_tracks, "HUMAN_DIR", human_dir),
                patch.object(fetch_human_tracks, "APPROVED_OUTPUT", output_path),
                patch.object(fetch_human_tracks, "download", side_effect=fake_download),
                patch.object(fetch_human_tracks, "duration_seconds", return_value=200.0),
                patch.object(fetch_human_tracks.time, "sleep", return_value=None),
            ):
                imported = fetch_human_tracks.fetch_approved()

            self.assertEqual(len(imported), 1)
            self.assertEqual(imported[0]["title"], "Valid Song")
            self.assertTrue(imported[0]["english_vocals_confirmed"])
            self.assertTrue(imported[0]["non_religious_content_confirmed"])
            self.assertTrue((human_dir / "valid.mp3").is_file())
            self.assertFalse((human_dir / "invalid.mp3").exists())
            saved = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual([item["title"] for item in saved["tracks"]], ["Valid Song"])
            # Approval source remains untouched; the importer never edits approvals.
            self.assertEqual(json.loads(approved_path.read_text(encoding="utf-8"))["invalid.mp3"], invalid)

    def test_public_domain_mark_is_supported_for_internet_archive_approvals(self):
        self.assertTrue(fetch_human_tracks.allowed_license(
            "Public Domain Mark 1.0",
            "https://creativecommons.org/publicdomain/mark/1.0/",
        ))


if __name__ == "__main__":
    unittest.main()
