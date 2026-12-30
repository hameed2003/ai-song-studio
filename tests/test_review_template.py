import unittest
from pathlib import Path


class ReviewTemplateTests(unittest.TestCase):
    def test_review_exports_preserve_prior_approvals_and_confirm_performer(self):
        root = Path(__file__).resolve().parents[1]
        template = (root / "review_template.html").read_text(encoding="utf-8")
        self.assertIn('id="previous-approved"', template)
        self.assertIn("previousApproved = parsed", template)
        self.assertIn("performer_confirmed: performer", template)
        self.assertIn('addCheck(card, "performer_verified"', template)
        self.assertIn("previousApproved};", template)


if __name__ == "__main__":
    unittest.main()
