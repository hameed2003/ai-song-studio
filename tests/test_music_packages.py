import unittest

from music_packages import (
    GENRES,
    VOCAL_PROFILES,
    package_id_for,
    package_label,
    parse_package_id,
    search_routes,
)


class MusicPackageTests(unittest.TestCase):
    def test_search_routes_cover_every_genre_and_vocal_profile(self):
        routes = search_routes()
        expected = {
            package_id_for(genre, vocal)
            for genre in GENRES
            for vocal in VOCAL_PROFILES
        }
        self.assertEqual({route["package_id"] for route in routes}, expected)
        self.assertEqual(len(routes), len(expected))

    def test_routes_have_separate_male_and_female_search_terms(self):
        routes = search_routes()
        male = {route["genre"] for route in routes if route["vocal_profile"] == "male"}
        female = {route["genre"] for route in routes if route["vocal_profile"] == "female"}
        self.assertEqual(male, set(GENRES))
        self.assertEqual(female, set(GENRES))
        self.assertTrue(all(route["ccmixter_tag_query"].endswith("+male_vocals")
                            for route in routes if route["vocal_profile"] == "male"))
        self.assertTrue(all(route["ccmixter_tag_query"].endswith("+female_vocals")
                            for route in routes if route["vocal_profile"] == "female"))
        self.assertTrue(all("male vocalist" in route["query"].lower()
                            for route in routes if route["vocal_profile"] == "male"))
        self.assertTrue(all("female vocalist" in route["query"].lower()
                            for route in routes if route["vocal_profile"] == "female"))

    def test_search_priority_covers_male_and_female_profiles_before_mixed_groups(self):
        routes = search_routes()
        first_solo_lanes = routes[: 2 * len(GENRES)]
        self.assertEqual(
            {route["vocal_profile"] for route in first_solo_lanes},
            {"male", "female"},
        )
        self.assertEqual(
            {route["genre"] for route in first_solo_lanes},
            set(GENRES),
        )

    def test_requested_styles_are_first_in_solo_search_priority(self):
        routes = search_routes()
        self.assertEqual(
            [(route["genre"], route["vocal_profile"]) for route in routes[:4]],
            [
                ("romantic", "male"),
                ("romantic", "female"),
                ("country_western", "male"),
                ("country_western", "female"),
            ],
        )
        self.assertNotIn("gospel", GENRES)
        romantic = next(route for route in routes if route["package_id"] == "romantic__male")
        self.assertIn("love song", romantic["query"].lower())
        self.assertIn("romantic-ballad", romantic["keyword_expansion"])

    def test_country_western_query_includes_cowboy_and_related_terms(self):
        country = next(route for route in search_routes()
                       if route["package_id"] == "country_western__male")
        self.assertIn("cowboy", country["query"])
        self.assertIn("western-swing", country["keyword_expansion"])

    def test_package_id_validation_and_label(self):
        self.assertEqual(parse_package_id("pop__male"), ("pop", "male"))
        self.assertIsNone(parse_package_id("auto"))
        self.assertIn("Pop", package_label("pop__male"))
        self.assertIn("Unclassified", package_label("unknown"))
        with self.assertRaises(ValueError):
            parse_package_id("pop__unknown")


if __name__ == "__main__":
    unittest.main()
