import unittest

from candidate_evidence import evaluate_candidate_metadata


class CandidateEvidenceTests(unittest.TestCase):
    def test_ccmixter_explicit_vocal_tags_receive_high_priority(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "ccMixter",
            "discovery_tags": "female vocals guitar drums rock",
            "source_page_tags": ["female vocals", "guitar"],
            "discovery_query": "tags:female_vocals",
        })
        self.assertEqual(result["vocal_metadata_level"], "high")
        self.assertEqual(result["review_priority"], 1)
        self.assertTrue(result["human_listening_required"])
        self.assertEqual(result["automated_audio_verdict"], "not_performed")

    def test_instrumental_only_metadata_without_vocal_tags_is_low_priority(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "ccMixter",
            "discovery_tags": "instrumental guitar drums",
            "discovery_query": "search:song vocals",
        })
        self.assertEqual(result["vocal_metadata_level"], "low")
        self.assertTrue(any("instrumental" in warning for warning in result["warnings"]))

    def test_search_route_without_direct_vocal_tags_is_medium_priority(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "ccMixter",
            "discovery_tags": "hip hop remix stereo",
            "discovery_query": "search:singer songwriter",
        })
        self.assertEqual(result["vocal_metadata_level"], "medium")

    def test_wikimedia_vocal_music_category_is_high_priority(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "Wikimedia Commons",
            "discovery_category": "Audio files of vocal music",
            "categories": [],
            "performer_verified": False,
        })
        self.assertEqual(result["vocal_metadata_level"], "high")
        self.assertTrue(any("Performer is not verified" in warning for warning in result["warnings"]))

    def test_wikimedia_songs_category_is_medium_priority(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "Wikimedia Commons",
            "discovery_category": "Audio files of songs in English",
        })
        self.assertEqual(result["vocal_metadata_level"], "medium")

    def test_wikimedia_folk_category_is_low_priority(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "Wikimedia Commons",
            "discovery_category": "Audio files of folk music",
        })
        self.assertEqual(result["vocal_metadata_level"], "low")

    def test_uncommon_ear_vocal_and_instrument_tags_receive_high_priority(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "Uncommon Ear",
            "discovery_query": "english vocals",
            "discovery_tags": {
                "instrument": ["vocals", "guitar", "drums"],
                "genre": ["folk"],
            },
        })
        self.assertEqual(result["vocal_metadata_level"], "high")
        self.assertTrue(any("Uncommon Ear accompaniment tag: guitar" in s for s in result["signals"]))
        self.assertEqual(result["language_evidence"]["level"], "medium")
        self.assertTrue(result["human_listening_required"])

    def test_unknown_source_stays_reviewable_without_automated_verdict(self):
        result = evaluate_candidate_metadata({"discovery_source": "Openverse"})
        self.assertEqual(result["vocal_metadata_level"], "low")
        self.assertEqual(result["automated_audio_verdict"], "not_performed")
        self.assertTrue(result["human_listening_required"])

    def test_openverse_vocal_and_instrument_tags_receive_high_priority(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "Openverse",
            "discovery_tags": ["female vocals", "guitar", "drums"],
        })
        self.assertEqual(result["vocal_metadata_level"], "high")
        self.assertIn("Openverse instrument tag: guitar", result["signals"])

    def test_openverse_vocal_without_instrument_tag_is_medium_priority(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "Openverse",
            "discovery_tags": ["singing", "female vocal"],
        })
        self.assertEqual(result["vocal_metadata_level"], "medium")
        self.assertTrue(any("no clear instrument" in warning for warning in result["warnings"]))

    def test_openverse_instrumental_only_tags_receive_low_priority(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "Openverse",
            "discovery_tags": ["guitar", "piano", "drums"],
        })
        self.assertEqual(result["vocal_metadata_level"], "low")

    def test_explicit_english_source_metadata_is_high_language_evidence(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "Wikimedia Commons",
            "discovery_category": "Audio files of songs in English",
        })
        language = result["language_evidence"]
        self.assertEqual(language["level"], "high")
        self.assertFalse(language["verified_from_audio"])
        self.assertTrue(language["human_language_confirmation_required"])

    def test_english_search_query_is_only_medium_language_evidence(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "ccMixter",
            "discovery_query": "search:english vocals",
            "discovery_tags": "female vocals guitar",
        })
        self.assertEqual(result["language_evidence"]["level"], "medium")

    def test_explicit_other_language_metadata_is_not_mislabeled_english(self):
        result = evaluate_candidate_metadata({
            "discovery_source": "Openverse",
            "discovery_tags": ["spanish vocals", "guitar"],
        })
        self.assertEqual(result["language_evidence"]["level"], "low")
        self.assertFalse(result["language_evidence"]["verified_from_audio"])

    def test_missing_language_metadata_stays_unknown(self):
        result = evaluate_candidate_metadata({"discovery_source": "ccMixter"})
        self.assertEqual(result["language_evidence"]["level"], "unknown")


if __name__ == "__main__":
    unittest.main()
