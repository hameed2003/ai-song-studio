import unittest

from ranking_intelligence import (
    build_balanced_ranking,
    combine_components,
    rank_manifest,
)


class RankingIntelligenceTests(unittest.TestCase):
    def test_balanced_weights_are_40_30_20_10(self):
        result = combine_components(80, 60, 100, 40)
        self.assertEqual(result["status"], "scored")
        self.assertEqual(result["score_100"], 74.0)
        self.assertEqual(result["coverage_percent"], 100.0)
        self.assertEqual(result["weights"], {
            "appeal": 0.40,
            "audio_quality": 0.30,
            "popularity": 0.20,
            "diversity": 0.10,
        })

    def test_missing_popularity_is_omitted_not_treated_as_zero(self):
        result = combine_components(80, 60, None, 40)
        self.assertEqual(result["coverage_percent"], 80.0)
        self.assertEqual(result["score_100"], 67.5)
        self.assertNotIn("popularity", result["components"])
        self.assertIn("popularity", result["missing_components"])

    def test_unscored_tracks_do_not_receive_a_fabricated_composite(self):
        manifest = {"song.mp3": {
            "title": "Song",
            "artist": "Artist",
            "discovery_source": "ccMixter",
            "discovery_tags": "rock acoustic vocals",
        }}
        rank_manifest(manifest)
        self.assertEqual(manifest["song.mp3"]["balanced_score"]["status"], "awaiting_audio_quality")
        self.assertIsNone(manifest["song.mp3"]["balanced_score"]["score_100"])
        self.assertEqual(build_balanced_ranking(manifest), [])

    def test_source_counters_are_used_without_inventing_play_counts(self):
        manifest = {
            "one.mp3": {
                "artist": "A", "discovery_source": "ccMixter",
                "community_engagement": {
                    "metrics": {"ratings_count": 30},
                    "play_count_available": False,
                    "ranking_method": "num_scores descending",
                    "within_query_rank": 1,
                },
            },
            "two.mp3": {
                "artist": "B", "discovery_source": "ccMixter",
                "community_engagement": {
                    "metrics": {"ratings_count": 10},
                    "play_count_available": False,
                    "ranking_method": "num_scores descending",
                    "within_query_rank": 2,
                },
            },
        }
        summary = rank_manifest(manifest)
        first = manifest["one.mp3"]["popularity_evidence"]
        second = manifest["two.mp3"]["popularity_evidence"]
        self.assertEqual(first["basis"], "source_returned_community_counters")
        self.assertEqual(first["metrics_used"], ["ratings_count"])
        self.assertEqual(first["score_100"], 100.0)
        self.assertEqual(second["score_100"], 0.0)
        self.assertFalse(first["play_count_available"])
        self.assertNotIn("play_count", first["observed_metric_values"])
        self.assertEqual(summary["popularity_counter_coverage"]["ratings_count"], 2)

    def test_search_rank_fallback_is_explicitly_not_a_stream_count(self):
        manifest = {
            "ranked.mp3": {
                "artist": "A", "discovery_source": "ccMixter",
                "community_engagement": {
                    "metrics": {},
                    "ranking_method": "num_scores descending",
                    "within_query_rank": 1,
                },
            },
        }
        rank_manifest(manifest)
        evidence = manifest["ranked.mp3"]["popularity_evidence"]
        self.assertEqual(evidence["basis"], "ccmixter_query_rank_proxy")
        self.assertEqual(evidence["score_100"], 100.0)
        self.assertIn("not a verified audience", evidence["interpretation"])

    def test_diversity_rewards_less_common_genre_metadata(self):
        manifest = {
            "rock-one.mp3": {
                "artist": "A", "discovery_source": "ccMixter",
                "discovery_tags": "rock vocals guitar",
            },
            "rock-two.mp3": {
                "artist": "B", "discovery_source": "ccMixter",
                "discovery_tags": "rock acoustic vocals",
            },
            "jazz.mp3": {
                "artist": "C", "discovery_source": "Wikimedia Commons",
                "discovery_tags": "jazz piano vocals",
            },
        }
        rank_manifest(manifest)
        self.assertGreater(
            manifest["jazz.mp3"]["diversity_evidence"]["components"]["genre_novelty"],
            manifest["rock-one.mp3"]["diversity_evidence"]["components"]["genre_novelty"],
        )

    def test_balanced_ranking_never_implies_approval_or_english_confirmation(self):
        manifest = {"song.mp3": {
            "title": "Song",
            "artist": "Artist",
            "discovery_source": "ccMixter",
            "discovery_tags": "pop",
            "audio_quality": {"axes_mean": {"CE": 8, "PQ": 7}},
            "metadata_evidence": {
                "language_evidence": {"level": "medium", "verified_from_audio": False}
            },
        }}
        rank_manifest(manifest)
        score = manifest["song.mp3"]["balanced_score"]
        self.assertFalse(score["automatic_approval"])
        self.assertTrue(score["english_audio_confirmation_required"])
        self.assertTrue(score["rights_review_required"])
        self.assertFalse(manifest["song.mp3"]["metadata_evidence"]["language_evidence"]["verified_from_audio"])


if __name__ == "__main__":
    unittest.main()
