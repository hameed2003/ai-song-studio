import hashlib
import tempfile
import unittest
from pathlib import Path

from score_candidates import aggregate_scores, plan_windows, select_candidates


class AudioQualityTests(unittest.TestCase):
    def test_windows_cover_start_middle_and_end(self):
        windows = plan_windows(180, samples=4, window_seconds=10)
        self.assertEqual(len(windows), 4)
        self.assertEqual(windows[0], (0, 10))
        self.assertEqual(windows[-1], (170, 180))
        self.assertTrue(all(end - start == 10 for start, end in windows))

    def test_windows_reject_too_short_recordings(self):
        with self.assertRaises(ValueError):
            plan_windows(3, samples=4, window_seconds=10)

    def test_audiobox_scores_are_aggregated_as_a_ranking_aid(self):
        result = aggregate_scores([
            {"CE": 8.0, "PQ": 7.0, "PC": 4.0, "CU": 5.0},
            {"CE": 6.0, "PQ": 9.0, "PC": 3.0, "CU": 5.0},
            {"CE": 7.0, "PQ": 8.0, "PC": 4.0, "CU": 6.0},
            {"CE": 9.0, "PQ": 7.0, "PC": 5.0, "CU": 5.0},
        ])
        self.assertEqual(result["status"], "scored")
        self.assertEqual(result["axes_mean"]["CE"], 7.5)
        self.assertEqual(result["axes_mean"]["PQ"], 7.75)
        self.assertGreater(result["rank_score_100"], 0)
        self.assertLessEqual(result["rank_score_100"], 100)
        self.assertTrue(result["human_listening_required"])
        self.assertTrue(result["rights_review_required"])
        self.assertEqual(result["approval_status"], "UNREVIEWED - DO NOT PUBLISH")

    def test_missing_or_invalid_model_outputs_fail_closed(self):
        with self.assertRaises(ValueError):
            aggregate_scores([])
        with self.assertRaises(ValueError):
            aggregate_scores([{"CE": float("nan"), "PQ": 5, "PC": 4, "CU": 4}])

    def test_candidate_selection_checks_voice_evidence_license_hash_and_used_history(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def add(name, *, level="high", license_name="CC BY 4.0", source_id="1"):
                path = root / name
                path.write_bytes((name + "-audio").encode())
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                return {
                    "title": "Song " + source_id,
                    "artist": "Singer " + source_id,
                    "page_url": "https://ccmixter.org/files/artist/" + source_id,
                    "license": license_name,
                    "license_url": "https://creativecommons.org/licenses/by/4.0/",
                    "duration_seconds": 180,
                    "sha256": digest,
                    "metadata_evidence": {"vocal_metadata_level": level, "review_priority": 1},
                }
            high = add("high.mp3", source_id="1")
            low = add("low.mp3", level="low", source_id="2")
            restricted = add("restricted.mp3", license_name="CC BY-NC 4.0", source_id="3")
            bad_hash = add("bad-hash.mp3", source_id="4")
            bad_hash["sha256"] = "0" * 64
            manifest = {
                "high.mp3": high,
                "low.mp3": low,
                "restricted.mp3": restricted,
                "bad-hash.mp3": bad_hash,
            }
            selected = select_candidates(manifest, root, set(), {}, limit=20)
            self.assertEqual([name for name, _ in selected], ["high.mp3"])
            used_key = "identity:song 1|singer 1"
            self.assertEqual(select_candidates(manifest, root, {used_key}, {}, limit=20), [])


if __name__ == "__main__":
    unittest.main()
