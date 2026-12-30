import unittest

from audio_screening import summarize_scores


class AudioScreeningTests(unittest.TestCase):
    def make_scores(self, singing, instrument, speech=0.01, frames=20):
        labels = ["Singing", "Female singing", "Guitar", "Piano", "Speech"]
        rows = []
        for _ in range(frames):
            rows.append([singing, singing * 0.8, instrument, instrument * 0.6, speech])
        return labels, rows

    def test_vocals_and_instruments_together_pass_pre_screen(self):
        labels, scores = self.make_scores(0.8, 0.7)
        report = summarize_scores(scores, labels)
        self.assertEqual(report["status"], "likely_vocal_with_instrumental")
        self.assertGreater(report["cooccurrence_coverage"], 0.9)
        self.assertTrue(report["human_review_still_required"])

    def test_acapella_is_rejected_without_instrument_signal(self):
        labels, scores = self.make_scores(0.8, 0.01)
        report = summarize_scores(scores, labels)
        self.assertEqual(report["status"], "rejected")
        self.assertIn("instrument signal too weak or absent", report["reasons"])

    def test_instrumental_only_is_rejected_without_singing(self):
        labels, scores = self.make_scores(0.01, 0.8)
        report = summarize_scores(scores, labels)
        self.assertEqual(report["status"], "rejected")
        self.assertIn("singing signal too weak or absent", report["reasons"])

    def test_speech_is_not_mistaken_for_song(self):
        labels, scores = self.make_scores(0.01, 0.01, speech=0.95)
        report = summarize_scores(scores, labels)
        self.assertEqual(report["status"], "rejected")
        self.assertIn("speech dominates the recording", report["reasons"])

    def test_instruments_and_vocals_at_different_times_are_rejected(self):
        labels = ["Singing", "Guitar", "Speech"]
        scores = []
        for _ in range(10):
            scores.append([0.8, 0.01, 0.01])
        for _ in range(10):
            scores.append([0.01, 0.8, 0.01])
        report = summarize_scores(scores, labels)
        self.assertEqual(report["status"], "rejected")
        self.assertIn("singing and instruments rarely overlap", report["reasons"])


if __name__ == "__main__":
    unittest.main()
