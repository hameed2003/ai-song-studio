import json
import unittest
from pathlib import Path

from fetch_human_tracks import production_approval_entries, validate_approval


class CcMixterApprovalTests(unittest.TestCase):
    def approved_record(self):
        return {
            "approval_status": "APPROVED BY OWNER",
            "approved": True,
            "human_reviewed": True,
            "rights_verified": True,
            "rights_reviewed": True,
            "rights_review_basis": "Test fixture represents explicit owner rights review.",
            "commercial_use_allowed": True,
            "compilation_redistribution_allowed": True,
            "content_type": "vocal_with_instrumental",
            "english_vocals_confirmed": True,
            "non_religious_content_confirmed": True,
            "music_genre": "pop",
            "vocal_profile": "male",
            "package_id": "pop__male",
            "package_classification_confirmed_by_owner": True,
            "title": "Traveling Lights",
            "artist": "Zep Hurme feat. DeBenedictis (Lisa DeBenedictis)",
            "direct_url": "https://ccmixter.org/content/zep_hurme/zep_hurme_-_Traveling_Lights.mp3",
            "page_url": "https://ccmixter.org/files/zep_hurme/64191",
            "license": "CC BY 3.0",
            "license_url": "https://creativecommons.org/licenses/by/3.0/",
            "sha256": "75577eb92d02959944af8ed3920d9645205f84d2b122dfb601fd179ad0d80973",
            # This was rejected by YAMNet but positively reviewed by the user.
            "audio_screening": {"status": "rejected"},
            "user_approved_example": True,
        }

    def test_user_approved_ccmixter_song_can_be_imported(self):
        validate_approval(
            "ccmixter_64191_zep_hurme_-_Traveling_Lights.mp3",
            self.approved_record(),
        )


    def test_missing_english_confirmation_is_rejected(self):
        record = self.approved_record()
        record.pop("english_vocals_confirmed")
        with self.assertRaisesRegex(ValueError, "English lyrics/vocals"):
            validate_approval("traveling_lights.mp3", record)

    def test_false_english_confirmation_is_rejected(self):
        record = self.approved_record()
        record["english_vocals_confirmed"] = False
        with self.assertRaisesRegex(ValueError, "English lyrics/vocals"):
            validate_approval("traveling_lights.mp3", record)

    def test_religious_title_and_missing_secular_confirmation_are_rejected(self):
        religious = self.approved_record()
        religious["title"] = "Byrd 4-Part Mass - Sanctus"
        with self.assertRaisesRegex(ValueError, "religious"):
            validate_approval("religious.mp3", religious)

        unconfirmed = self.approved_record()
        unconfirmed.pop("non_religious_content_confirmed")
        with self.assertRaisesRegex(ValueError, "Non-religious"):
            validate_approval("unconfirmed.mp3", unconfirmed)

    def test_cc_by_2_5_is_accepted_for_commercial_use_entries(self):
        record = self.approved_record()
        record["license"] = "CC BY 2.5"
        record["license_url"] = "https://creativecommons.org/licenses/by/2.5/"
        validate_approval("traveling_lights.mp3", record)

    def test_owner_reviewed_songs_enter_production_without_fixed_count(self):
        root = Path(__file__).resolve().parents[1]
        payload = json.loads((root / "approved.json").read_text(encoding="utf-8"))

        production = production_approval_entries(payload)
        # The library may be empty (fresh start); every listed entry is still checked.
        self.assertNotIn(
            "ccmixter_64191_zep_hurme_-_Traveling_Lights.mp3",
            production,
        )
        seen_hashes = set()
        for name, item in production.items():
            with self.subTest(name=name):
                self.assertTrue(item.get("user_confirmed_content_type"))
                self.assertEqual(item.get("content_type"), "vocal_with_instrumental")
                if item.get("english_vocals_confirmed") is True and item.get("non_religious_content_confirmed") is True:
                    validate_approval(name, item)
                elif item.get("english_vocals_confirmed") is not True:
                    with self.assertRaisesRegex(ValueError, "English lyrics/vocals"):
                        validate_approval(name, item)
                else:
                    with self.assertRaisesRegex(ValueError, "Non-religious content"):
                        validate_approval(name, item)
                digest = item.get("sha256")
                if digest:
                    self.assertNotIn(digest, seen_hashes)
                    seen_hashes.add(digest)
                # Legacy YAMNet rejections require an explicit owner override;
                # newer AudioBox-ranked tracks can instead have no YAMNet result.
                if item.get("audio_screening", {}).get("status") == "rejected":
                    self.assertEqual(
                        item.get("audio_screening_override", {}).get("status"),
                        "accepted_by_direct_user_review",
                    )

    def test_untrusted_ccmixter_download_host_is_rejected(self):
        record = self.approved_record()
        record["direct_url"] = "https://example.com/song.mp3"
        with self.assertRaisesRegex(ValueError, "Direct audio URL"):
            validate_approval("song.mp3", record)

    def test_untrusted_ccmixter_page_path_is_rejected(self):
        record = self.approved_record()
        record["page_url"] = "https://ccmixter.org/people/someone"
        with self.assertRaisesRegex(ValueError, "Source page"):
            validate_approval("song.mp3", record)


if __name__ == "__main__":
    unittest.main()
