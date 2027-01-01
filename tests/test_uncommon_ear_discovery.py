import json
import tempfile
import unittest
from pathlib import Path

from fetch_uncommon_ear import (
    original_audio_url,
    safe_filename,
    verified_commercial_license,
    candidate_tags,
    SEARCH_ROUTES,
    MIN_REQUEST_INTERVAL,
    build_search_params,
)


class UncommonEarDiscoveryTests(unittest.TestCase):
    def test_requested_styles_are_searched_first_and_gospel_is_absent(self):
        queries = [query.lower() for query, _ in SEARCH_ROUTES]
        self.assertEqual(queries[:4], [
            "romantic love song male vocals",
            "romantic love song female vocals",
            "country western cowboy male vocals",
            "country western cowboy female vocals",
        ])
        self.assertFalse(any("gospel" in query or "spiritual" in query for query in queries))

    def make_track(self, **overrides):
        item = {
            "id": "fp-123",
            "title": "Test Song",
            "artist": "Test Artist",
            "kind": "music",
            "duration_s": 220,
            "license": {
                "id": "cc-by-4.0",
                "name": "CC BY 4.0",
                "url": "https://creativecommons.org/licenses/by/4.0/",
                "status": "verified",
            },
            "terms": {"commercial": True, "credit": "required", "share_alike": False},
            "source_page": "https://freepd.com/song/test",
            "original_url": "https://freepd.com/files/test-song.mp3",
            "preview_url": "https://media.uncommonear.com/p/fp-123.mp3",
            "tags": {"instrument": ["vocals", "guitar", "drums"], "genre": ["rock"]},
        }
        item.update(overrides)
        return item

    def test_search_routes_cover_separate_genre_and_vocal_packages(self):
        self.assertEqual(len(SEARCH_ROUTES), 48)
        queries = [query.lower() for query, quality in SEARCH_ROUTES]
        self.assertIn("pop male vocals", queries)
        self.assertIn("jazz female vocals", queries)
        self.assertIn("country male vocals", queries)
        self.assertEqual(len(set(queries)), len(queries))
        self.assertEqual({quality for _, quality in SEARCH_ROUTES}, {"any"})
        self.assertTrue(all(len(query.split()) <= 4 for query in queries))
        self.assertGreaterEqual(MIN_REQUEST_INTERVAL, 3.0)

    def test_search_params_include_valid_facets_and_keep_unscored_tracks(self):
        params = build_search_params("rock male vocals", "any")
        self.assertEqual(params["quality"], "any")
        self.assertEqual(params["genre"], "rock")
        self.assertEqual(params["instrument"], "vocals")
        self.assertEqual(params["length"], "s,m,l")
        self.assertEqual(params["commercial"], "true")
        self.assertEqual(params["share_alike"], "false")
        self.assertEqual(params["limit"], "50")

    def test_search_params_do_not_invent_unsupported_genre_facets(self):
        params = build_search_params("pop male vocals", "any")
        self.assertNotIn("genre", params)

    def test_verified_cc_by_commercial_non_sharealike_is_accepted(self):
        self.assertTrue(verified_commercial_license(self.make_track()))

    def test_cc0_is_accepted_when_catalog_terms_are_verified(self):
        item = self.make_track()
        item["license"] = {
            "id": "cc0",
            "name": "CC0 1.0",
            "url": "https://creativecommons.org/publicdomain/zero/1.0/",
            "status": "verified",
        }
        self.assertTrue(verified_commercial_license(item))

    def test_noncommercial_sharealike_and_unverified_entries_are_rejected(self):
        for changes in (
            {"terms": {"commercial": False, "credit": "required", "share_alike": False}},
            {"terms": {"commercial": True, "credit": "required", "share_alike": True}},
            {"license": {"id": "cc-by-nc-4.0", "name": "CC BY-NC 4.0",
                         "url": "https://creativecommons.org/licenses/by-nc/4.0/",
                         "status": "verified"}},
            {"license": {"id": "cc-by-4.0", "name": "CC BY 4.0",
                         "url": "https://creativecommons.org/licenses/by/4.0/",
                         "status": "listed"}},
        ):
            with self.subTest(changes=changes):
                self.assertFalse(verified_commercial_license(self.make_track(**changes)))

    def test_original_url_must_be_https_and_same_host_as_credit_page(self):
        item = self.make_track()
        self.assertEqual(
            original_audio_url(item),
            ("https://freepd.com/files/test-song.mp3", "https://freepd.com/song/test"),
        )
        item["original_url"] = "https://cdn.other.example/test-song.mp3"
        self.assertIsNone(original_audio_url(item))
        item["original_url"] = "http://freepd.com/files/test-song.mp3"
        self.assertIsNone(original_audio_url(item))
        item["original_url"] = "https://127.0.0.1/test-song.mp3"
        item["source_page"] = "https://127.0.0.1/song"
        self.assertIsNone(original_audio_url(item))

    def test_track_tags_are_preserved_as_an_object(self):
        item = self.make_track()
        self.assertEqual(candidate_tags(item)["instrument"], ["vocals", "guitar", "drums"])

    def test_safe_filename_keeps_unique_id_and_supported_extension(self):
        name = safe_filename("A very / strange title", "fp-123", ".mp3")
        self.assertTrue(name.startswith("uncommon_fp-123_"))
        self.assertTrue(name.endswith(".mp3"))
        self.assertNotIn("/", name)

    def test_manifest_write_is_atomic(self):
        with tempfile.TemporaryDirectory() as folder:
            from unittest.mock import patch
            import fetch_uncommon_ear
            path = Path(folder) / "candidate_manifest.json"
            with patch("fetch_uncommon_ear.MANIFEST", path):
                fetch_uncommon_ear.save_manifest({"song.mp3": {"title": "Song"}})
            self.assertEqual(json.loads(path.read_text())["song.mp3"]["title"], "Song")
            self.assertFalse(path.with_suffix(".json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
