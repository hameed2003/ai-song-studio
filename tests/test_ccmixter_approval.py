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
            "commercial_use_allowed": True,
            "compilation_redistribution_allowed": True,
            "content_type": "vocal_with_instrumental",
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


    def test_cc_by_2_5_is_accepted_for_commercial_use_entries(self):
        record = self.approved_record()
        record["license"] = "CC BY 2.5"
        record["license_url"] = "https://creativecommons.org/licenses/by/2.5/"
        validate_approval("traveling_lights.mp3", record)

    def test_openverse_cc_by_4_and_pdm_are_accepted_when_source_urls_are_supported(self):
        record = self.approved_record()
        record["license"] = "CC BY 4.0"
        record["license_url"] = "https://creativecommons.org/licenses/by/4.0/"
        validate_approval("openverse_by4.mp3", record)
        record["license"] = "PDM 1.0"
        record["license_url"] = "https://creativecommons.org/publicdomain/mark/1.0/"
        validate_approval("openverse_pdm.mp3", record)

    def test_only_seven_user_reviewed_songs_enter_production(self):
        root = Path(__file__).resolve().parents[1]
        payload = json.loads((root / "approved.json").read_text(encoding="utf-8"))
        self.assertEqual(len(payload), 8)  # reference example + seven production songs

        production = production_approval_entries(payload)
        self.assertEqual(len(production), 7)
        self.assertNotIn(
            "ccmixter_64191_zep_hurme_-_Traveling_Lights.mp3",
            production,
        )
        for name, item in production.items():
            with self.subTest(name=name):
                validate_approval(name, item)
                self.assertTrue(item.get("user_confirmed_content_type"))
                self.assertEqual(item.get("reference_scope"), "content_type_only")
                self.assertIs(item.get("style_matching"), False)
                self.assertEqual(
                    item.get("audio_screening_override", {}).get("status"),
                    "accepted_by_direct_user_review",
                )
                self.assertEqual(item.get("audio_screening", {}).get("status"), "rejected")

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
