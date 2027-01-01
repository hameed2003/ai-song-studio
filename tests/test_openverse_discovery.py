import json
import tempfile
import unittest
from pathlib import Path
import urllib.error
from email.message import Message
from unittest.mock import patch

import fetch_openverse
from fetch_openverse import allowed_license, has_vocal_and_instrument_tags, search_results, tag_names, load_manifest, save_manifest


class OpenverseDiscoveryTests(unittest.TestCase):
    def test_requested_styles_are_prioritized_without_gospel_routes(self):
        queries = [query.lower() for _, query in fetch_openverse.SEARCH_ROUTES]
        self.assertIn("male vocals romantic love song", queries)
        self.assertIn("female vocals romantic love song", queries)
        self.assertIn("male vocals country western cowboy", queries)
        self.assertIn("female vocals country western cowboy", queries)
        self.assertFalse(any("gospel" in query or "spiritual" in query for query in queries))

    def test_search_routes_separate_genre_and_vocal_profiles(self):
        routes = fetch_openverse.SEARCH_ROUTES
        self.assertEqual(fetch_openverse.MAX_SEARCHES, 48)
        self.assertTrue(all(field == "q" for field, _ in routes))
        queries = [query.lower() for _, query in routes]
        self.assertIn("male vocals pop", queries)
        self.assertIn("female vocals jazz", queries)
        self.assertTrue(any("male vocals country" in query for query in queries))
        self.assertEqual(len(set(queries)), len(queries))
        self.assertEqual(fetch_openverse.MAX_EMPTY_QUERIES, 48)
        self.assertTrue(all(len(query.split()) <= 4 for query in queries))
    def test_only_plain_by_cc0_and_pdm_licenses_are_allowed(self):
        cases = [
            ({"license": "by", "license_version": "4.0",
              "license_url": "https://creativecommons.org/licenses/by/4.0/"}, True),
            ({"license": "by", "license_version": "2.0",
              "license_url": "https://creativecommons.org/licenses/by/2.0/"}, True),
            ({"license": "by", "license_version": "2.5",
              "license_url": "https://creativecommons.org/licenses/by/2.5/"}, True),
            ({"license": "by", "license_version": "3.0",
              "license_url": "https://creativecommons.org/licenses/by/3.0/"}, True),
            ({"license": "cc0", "license_version": "1.0",
              "license_url": "https://creativecommons.org/publicdomain/zero/1.0/"}, True),
            ({"license": "pdm", "license_version": "1.0",
              "license_url": "https://creativecommons.org/publicdomain/mark/1.0/"}, True),
            ({"license": "by-nc-sa", "license_version": "3.0",
              "license_url": "https://creativecommons.org/licenses/by-nc-sa/3.0/"}, False),
            ({"license": "by-sa", "license_version": "4.0",
              "license_url": "https://creativecommons.org/licenses/by-sa/4.0/"}, False),
            ({"license": "by-nd", "license_version": "4.0",
              "license_url": "https://creativecommons.org/licenses/by-nd/4.0/"}, False),
            ({"license": "pdm", "license_version": "1.0",
              "license_url": ""}, False),
        ]
        for item, expected in cases:
            with self.subTest(item=item):
                self.assertEqual(allowed_license(item), expected)

    @patch("fetch_openverse.request_json")
    def test_search_results_can_fall_back_to_local_category_validation(self, request_json):
        request_json.return_value = {
            "result_count": 3,
            "page_count": 1,
            "results": [{"id": "song-1"}],
        }
        _, _, results = fetch_openverse.search_results(
            "vocal", page=1, search_field="tags", category_music=False
        )
        self.assertEqual(results[0]["id"], "song-1")
        params = request_json.call_args.args[0]
        self.assertEqual(params["tags"], "vocal")
        self.assertNotIn("category", params)

    @patch("fetch_openverse.request_json")
    def test_general_query_route_uses_q_without_tag_field(self, request_json):
        request_json.return_value = {
            "result_count": 2,
            "page_count": 1,
            "results": [{"id": "song-2"}],
        }
        fetch_openverse.search_results("singing", search_field="q")
        params = request_json.call_args.args[0]
        self.assertEqual(params["q"], "singing")
        self.assertNotIn("tags", params)

    @patch("fetch_openverse.request_json")
    def test_search_results_supports_page_offsets(self, request_json):
        request_json.return_value = {
            "result_count": 61,
            "page_count": 4,
            "results": [{"id": "recording-21"}],
        }
        total, page_count, results = search_results("singing", page=2)
        self.assertEqual(total, 61)
        self.assertEqual(page_count, 4)
        self.assertEqual(results[0]["id"], "recording-21")
        self.assertEqual(request_json.call_args.args[0]["page"], "2")
        params = request_json.call_args.args[0]
        self.assertEqual(params["tags"], "singing")
        self.assertEqual(params["category"], "music")
        self.assertNotIn("q", params)
        self.assertNotIn("license", params)
        self.assertNotIn("extension", params)
        self.assertNotIn("length", params)

    @patch("fetch_openverse.time.sleep")
    @patch("fetch_openverse.request_bytes")
    def test_request_json_retries_rate_limit_and_honors_retry_after(self, request_bytes, sleep):
        headers = Message()
        headers["Retry-After"] = "2"
        limited = urllib.error.HTTPError(
            "https://api.openverse.org/v1/audio/", 429, "Too Many Requests", headers, None
        )
        request_bytes.side_effect = [
            limited,
            b'{"result_count": 1, "page_count": 1, "results": []}',
        ]
        with patch("fetch_openverse._LAST_SEARCH_REQUEST_AT", 0.0):
            payload = fetch_openverse.request_json({"q": "vocal"})
        self.assertEqual(payload["result_count"], 1)
        self.assertEqual(request_bytes.call_count, 2)
        sleep.assert_called_once_with(2.0)

    def test_candidate_manifest_is_written_atomically(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candidate_manifest.json"
            payload = {"track.mp3": {"discovery_source": "Openverse"}}
            with patch("fetch_openverse.MANIFEST", path):
                save_manifest(payload)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), payload)
            self.assertFalse(path.with_suffix(".json.tmp").exists())

    def test_corrupt_shared_manifest_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candidate_manifest.json"
            path.write_text("{bad-json", encoding="utf-8")
            with patch("fetch_openverse.MANIFEST", path):
                with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
                    load_manifest()
            self.assertEqual(path.read_text(encoding="utf-8"), "{bad-json")

    def test_vocal_and_instrument_tags_are_both_required(self):
        tags = ["female vocals", "guitar", "drums", "rock"]
        vocal, instrument = has_vocal_and_instrument_tags(tags)
        self.assertTrue(vocal)
        self.assertTrue(instrument)

    def test_vocal_tag_without_instrument_tags_is_not_a_positive_metadata_match(self):
        vocal, instrument = has_vocal_and_instrument_tags(["male vocals", "voice"])
        self.assertTrue(vocal)
        self.assertFalse(instrument)

    def test_acapella_or_instrumental_only_tags_block_candidates(self):
        for tags in [
            ["female vocals", "acappella", "guitar"],
            ["male vocals", "instrumental only", "drums"],
            ["singing", "isolated vocals", "piano"],
        ]:
            with self.subTest(tags=tags):
                vocal, instrument = has_vocal_and_instrument_tags(tags)
                self.assertFalse(vocal)
                self.assertFalse(instrument)


    def test_generic_voice_or_band_tags_do_not_prove_singing_with_instruments(self):
        vocal, instrument = has_vocal_and_instrument_tags(["voice", "band", "music"])
        self.assertFalse(vocal)
        self.assertFalse(instrument)

    def test_tag_parser_supports_openverse_objects_and_strings(self):
        self.assertEqual(
            tag_names([{"name": "Female Vocals"}, {"name": "Guitar"}, {"name": "Female Vocals"}]),
            ["female vocals", "guitar"],
        )
        self.assertEqual(
            tag_names("vocal, guitar; drums"),
            ["drums", "guitar", "vocal"],
        )


if __name__ == "__main__":
    unittest.main()
