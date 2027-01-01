import unittest

from content_preferences import has_religious_metadata, religious_metadata_matches


class ContentPreferencesTests(unittest.TestCase):
    def test_explicitly_religious_titles_are_flagged(self):
        for title in (
            "Byrd 4-Part Mass - Sanctus",
            "Ave Maria",
            "Traditional Hymn of Worship",
            "Gospel Praise Song",
            "Sunday Church Prayer",
            "Sacred Choral Motet",
            "Magnificat in D",
            "Te Deum",
        ):
            with self.subTest(title=title):
                self.assertTrue(has_religious_metadata(title))

    def test_nested_tags_and_descriptions_are_checked(self):
        self.assertTrue(has_religious_metadata(
            ["romantic", {"category": ["country", "hymnal"]}],
            "Lyrics describe a prayer in church",
        ))
        self.assertIn("hymn", religious_metadata_matches("old hymn recording"))

    def test_secular_romantic_and_western_titles_are_not_flagged(self):
        for title in (
            "Forever Love - Romantic Ballad",
            "Cowboy's Last Ride",
            "Western Sunset",
            "Bluegrass Love Song",
            "Midnight Train",
        ):
            with self.subTest(title=title):
                self.assertFalse(has_religious_metadata(title))

    def test_terms_are_matched_as_words_not_inside_unrelated_words(self):
        self.assertFalse(has_religious_metadata("Godzilla Theme"))
        self.assertFalse(has_religious_metadata("Dance in the Moonlight Western remix"))


if __name__ == "__main__":
    unittest.main()
