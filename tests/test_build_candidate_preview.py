import unittest

from build_candidate_preview import MIN_QUALITY_SCORE, TARGET_SECONDS, preview_license_metadata_allowed
from content_preferences import has_religious_metadata


class CandidatePreviewEligibilityTests(unittest.TestCase):
    def test_fresh_preview_requires_at_least_twenty_minutes(self):
        self.assertEqual(TARGET_SECONDS, 1200)

    def test_preview_quality_floor_is_applied_to_new_candidate_pool(self):
        self.assertEqual(MIN_QUALITY_SCORE, 55)

    def test_religious_metadata_is_not_eligible_for_any_preview(self):
        self.assertTrue(has_religious_metadata("Byrd 4-Part Mass - Sanctus"))
        self.assertFalse(has_religious_metadata("Cowboy's Last Ride"))

    def test_plain_cc_by_metadata_is_eligible_for_private_preview_review(self):
        self.assertTrue(preview_license_metadata_allowed({
            "license": "CC BY 3.0",
            "license_url": "https://creativecommons.org/licenses/by/3.0/",
        }))

    def test_sharealike_noncommercial_and_missing_licenses_are_excluded(self):
        for item in (
            {
                "license": "CC BY-SA 4.0",
                "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
            },
            {
                "license": "CC BY-NC 4.0",
                "license_url": "https://creativecommons.org/licenses/by-nc/4.0/",
            },
            {"license": "", "license_url": ""},
        ):
            with self.subTest(item=item):
                self.assertFalse(preview_license_metadata_allowed(item))


if __name__ == "__main__":
    unittest.main()
