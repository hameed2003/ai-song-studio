import os
import unittest
from unittest.mock import patch

from fetch_jamendo import (
    allowed_license,
    build_search_params,
    commercial_api_authorized,
    explicitly_false,
    main,
    SEARCH_TERMS,
    ROUTE_HINTS,
)


class JamendoDiscoveryTests(unittest.TestCase):
    def valid_track(self, **overrides):
        value = {
            "license_ccurl": "https://creativecommons.org/licenses/by/4.0/",
            "license_ccnc": False,
            "license_ccsa": False,
            "license_ccnd": False,
        }
        value.update(overrides)
        return value

    def test_search_terms_cover_independent_genre_and_vocal_packages(self):
        self.assertEqual(len(SEARCH_TERMS), 48)
        self.assertEqual(len(set(SEARCH_TERMS)), 48)
        self.assertTrue(any("English male pop vocals" in term for term in SEARCH_TERMS))
        self.assertTrue(any("English female jazz vocals" in term for term in SEARCH_TERMS))
        self.assertTrue(any("country western cowboy" in term for term in SEARCH_TERMS))
        self.assertEqual(len(ROUTE_HINTS), 48)
        self.assertFalse(any(route["classification_confirmed"] for route in ROUTE_HINTS.values()))

    def test_plain_cc_by_with_explicit_exclusions_is_allowed(self):
        for version in ("2.0", "2.5", "3.0", "4.0"):
            with self.subTest(version=version):
                self.assertTrue(allowed_license(self.valid_track(
                    license_ccurl=f"http://creativecommons.org/licenses/by/{version}/"
                )))

    def test_restrictive_or_unknown_license_metadata_is_rejected(self):
        self.assertFalse(allowed_license(self.valid_track(
            license_ccurl="https://creativecommons.org/licenses/by-nc/4.0/"
        )))
        self.assertFalse(allowed_license(self.valid_track(license_ccsa=True)))
        self.assertFalse(allowed_license(self.valid_track(license_ccnd=1)))
        self.assertFalse(allowed_license(self.valid_track(license_ccnc=None)))
        self.assertFalse(allowed_license({
            "license_ccurl": "https://creativecommons.org/licenses/by/4.0/"
        }))

    def test_explicit_false_accepts_documented_boolean_and_string_forms(self):
        for value in (False, 0, "false", "FALSE", "0"):
            with self.subTest(value=value):
                self.assertTrue(explicitly_false(value))
        for value in (None, True, 1, "true", ""):
            with self.subTest(value=value):
                self.assertFalse(explicitly_false(value))

    def test_search_uses_documented_vocal_filter_and_keeps_relevance(self):
        params = build_search_params("private-client", "singer", 100)
        self.assertEqual(params["client_id"], "private-client")
        self.assertEqual(params["vocalinstrumental"], "vocal")
        self.assertEqual(params["offset"], 100)
        self.assertEqual(params["boost"], "popularity_total")
        self.assertNotIn("order", params)
        self.assertNotIn("audiodownload", params)
        self.assertEqual(params["audiodlformat"], "mp32")

    def test_commercial_api_gate_requires_explicit_authorization(self):
        self.assertFalse(commercial_api_authorized(None))
        self.assertFalse(commercial_api_authorized("false"))
        self.assertTrue(commercial_api_authorized("true"))
        self.assertTrue(commercial_api_authorized("1"))

    @patch.dict(os.environ, {"JAMENDO_COMMERCIAL_API_AUTHORIZED": "false",
                             "JAMENDO_CLIENT_ID": "must-not-be-used"}, clear=True)
    @patch("fetch_jamendo.request_json")
    def test_main_does_not_call_api_without_commercial_permission(self, request_json):
        main()
        request_json.assert_not_called()


if __name__ == "__main__":
    unittest.main()
