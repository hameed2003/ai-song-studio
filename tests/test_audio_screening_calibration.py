import tempfile
import unittest
from pathlib import Path

from calibrate_audio_screening import calibrate_records


class AudioScreeningCalibrationTests(unittest.TestCase):
    def test_positive_control_report_records_screening_without_approving_tracks(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "songs" / "human").mkdir(parents=True)
            (root / "songs" / "human" / "known.mp3").write_bytes(b"audio")
            records = [{
                "title": "Known Song",
                "artist": "Known Artist",
                "path": "songs/human/known.mp3",
                "approved": True,
            }]

            def fake_screen(path):
                self.assertTrue(path.is_file())
                return {"status": "rejected", "singing_coverage": 0.02}

            report = calibrate_records(records, fake_screen, root)
            self.assertEqual(report["approved_reference_count"], 1)
            self.assertEqual(report["screened_count"], 1)
            self.assertEqual(report["model_rejected_positive_controls"], 1)
            self.assertTrue(report["purpose"].startswith("Positive-control calibration"))
            self.assertTrue(records[0]["approved"])
            self.assertNotIn("approved", report["results"][0]["screening"])

    def test_missing_reference_is_reported_as_calibration_error(self):
        with tempfile.TemporaryDirectory() as folder:
            report = calibrate_records(
                [{"title": "Missing", "path": "songs/human/missing.mp3"}],
                lambda path: {"status": "likely_vocal_with_instrumental"},
                Path(folder),
            )
            self.assertEqual(report["calibration_errors"], 1)
            self.assertEqual(report["screened_count"], 0)


if __name__ == "__main__":
    unittest.main()
