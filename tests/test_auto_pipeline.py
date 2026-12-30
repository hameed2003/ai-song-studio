import unittest

from auto_pipeline import eligible, select


def song(number, tags="female_vocals"):
    return {"discovery_source": "ccMixter", "license": "CC BY 3.0",
            "license_url": "https://creativecommons.org/licenses/by/3.0/", "duration_seconds": 300,
            "discovery_tags": tags, "title": f"T{number}", "artist": f"A{number}",
            "sha256": f"{number:064d}", "page_url": f"https://ccmixter.org/files/a/{number}"}


class AutoPipelineTests(unittest.TestCase):
    def test_filters(self):
        self.assertFalse(eligible(song(1, "acappella vocals"), set()))
        self.assertFalse(eligible(song(1, "trackback ambient"), set()))
        self.assertFalse(eligible(song(1), {song(1)["sha256"]}))

    def test_selects_enough_distinct_songs(self):
        manifest = {f"{n}.mp3": song(n) for n in range(6)}
        self.assertEqual(len(select(manifest, set())), 5)
        with self.assertRaises(RuntimeError):
            select({"1.mp3": song(1)}, set())


if __name__ == "__main__":
    unittest.main()
