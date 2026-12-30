import unittest

from auto_pipeline import eligible, select


def song(number, tags="female_vocals"):
    return {
        "discovery_source": "ccMixter",
        "license": "CC BY 3.0",
        "license_url": "https://creativecommons.org/licenses/by/3.0/",
        "duration_seconds": 300,
        "discovery_tags": tags,
        "title": f"T{number}",
        "artist": f"A{number}",
        "sha256": f"{number:064d}",
        "page_url": f"https://ccmixter.org/files/a/{number}",
        "metadata_evidence": {"review_priority": 1, "vocal_metadata_level": "high"},
    }


class ReviewShortlistTests(unittest.TestCase):
    def test_filters(self):
        self.assertFalse(eligible(song(1, "acappella vocals"), set()))
        self.assertFalse(eligible(song(1, "trackback ambient"), set()))
        self.assertFalse(eligible(song(1), {song(1)["sha256"]}))

    def test_shortlist_is_ranked_without_promoting_to_production(self):
        manifest = {f"{n}.mp3": song(n) for n in range(2)}
        chosen = select(manifest, set(), limit=10)
        self.assertEqual(len(chosen), 2)
        self.assertTrue(all(item["metadata_evidence"]["review_priority"] == 1 for _, item in chosen))
        self.assertTrue(all(item.get("approval_status", "UNREVIEWED - DO NOT PUBLISH") ==
                            "UNREVIEWED - DO NOT PUBLISH" for _, item in chosen))

    def test_used_title_artist_identity_is_excluded(self):
        self.assertFalse(eligible(song(1), {"identity:t1|a1"}))


if __name__ == "__main__":
    unittest.main()
