import unittest

from fetch_human_tracks import validate_approval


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
