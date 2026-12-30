import unittest
from pathlib import Path


class CandidateReviewTemplateTests(unittest.TestCase):
    def test_review_page_shows_quality_and_rights_basis(self):
        root = Path(__file__).resolve().parents[1]
        template = (root / "review_template.html").read_text(encoding="utf-8")
        self.assertIn("rank_score_100", template)
        self.assertIn("axes_mean", template)
        self.assertIn("rights_reviewed", template)
        self.assertIn("rights_review_basis: rightsBasis", template)
        self.assertIn("missingRightsBasis", template)
        self.assertIn("rightsNotes.set(name, rightsBasis)", template)


if __name__ == "__main__":
    unittest.main()
