import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fetch_ccmixter import (
    allowed_commercial_license,
    best_audio_file,
    entries,
    fetch_page_tags,
    is_obvious_non_song,
    search_uploads,
    load_manifest,
    save_manifest,
    explicit_non_song_reason,
    normalize_commercial_license,
    community_engagement,
    SEARCH_QUERIES,
    RECENT_SEARCH_QUERIES,
)


class CcMixterDiscoveryTests(unittest.TestCase):
    def test_search_routes_pair_genre_tags_with_vocal_profile_tags(self):
        rendered = [f"{kind}:{term}".lower() for kind, term in SEARCH_QUERIES]
        self.assertIn("tags:pop+male_vocals", rendered)
        self.assertIn("tags:pop+female_vocals", rendered)
        self.assertIn("tags:jazz+male_vocals", rendered)
        self.assertIn("tags:country+female_vocals", rendered)

    def test_recent_search_routes_use_expanded_english_package_queries(self):
        rendered = [term.lower() for kind, term in RECENT_SEARCH_QUERIES if kind == "search"]
        self.assertTrue(any("english male pop vocals" in term for term in rendered))
        self.assertTrue(any("english female jazz vocals" in term for term in rendered))
        self.assertEqual(len(RECENT_SEARCH_QUERIES), len(SEARCH_QUERIES))

    def test_community_engagement_preserves_only_source_returned_counters(self):
        evidence = community_engagement(
            {"num_scores": "18", "num_playlists": 7},
            {"num_remixes": 3},
            query_rank=2,
            search_route="search:english vocals:offset=0",
        )
        self.assertEqual(evidence["metrics"]["ratings_count"], 18)
        self.assertEqual(evidence["metrics"]["playlist_inclusions"], 7)
        self.assertEqual(evidence["metrics"]["remix_count"], 3)
        self.assertNotIn("play_count", evidence["metrics"])
        self.assertFalse(evidence["play_count_available"])
        self.assertEqual(evidence["within_query_rank"], 2)


    def test_recent_route_is_not_used_as_a_popularity_rank(self):
        evidence = community_engagement(
            {"num_scores": "18"},
            {},
            query_rank=2,
            search_route="recent:search:english vocals:sort=date:offset=30",
        )
        self.assertEqual(evidence["ranking_method"], "upload date descending")
        self.assertEqual(evidence["ranking_basis"], "upload_recency")
        self.assertIsNone(evidence["within_query_rank"])

    def test_community_engagement_applies_pagination_offset_to_rank(self):
        evidence = community_engagement(
            {"num_scores": "18"},
            {},
            query_rank=2,
            search_route="search:english vocals:offset=30",
        )
        self.assertEqual(evidence["query_page_rank"], 2)
        self.assertEqual(evidence["within_query_rank"], 32)

    def test_community_engagement_does_not_fabricate_missing_numbers(self):
        evidence = community_engagement({"upload_id": "123"}, {})
        self.assertEqual(evidence["metrics"], {})
        self.assertFalse(evidence["play_count_available"])
    def test_plain_cc_by_2_0_2_5_3_and_4_are_allowed(self):
        for version in ("2.0", "2.5", "3.0", "4.0"):
            with self.subTest(version=version):
                self.assertTrue(allowed_commercial_license(
                    f"https://creativecommons.org/licenses/by/{version}/",
                    f"Attribution ({version})",
                ))

    def test_noncommercial_sharealike_and_no_derivatives_are_rejected(self):
        for url, name in [
            ("https://creativecommons.org/licenses/by-nc/3.0/", "Attribution-NonCommercial"),
            ("https://creativecommons.org/licenses/by-sa/4.0/", "Attribution-ShareAlike"),
            ("https://creativecommons.org/licenses/by-nd/4.0/", "Attribution-NoDerivatives"),
        ]:
            with self.subTest(url=url):
                self.assertFalse(allowed_commercial_license(url, name))

    def test_explicit_page_tags_reject_acapella_and_isolated_stems(self):
        cases = [
            (["acappella"], "acappella"),
            (["a cappella", "female vocals"], "a cappella"),
            (["ccplus stem", "female vocals", "guitar"], "ccplus stem"),
            (["vocal stem"], "vocal stem"),
            (["isolated vocals"], "isolated vocals"),
            (["instrumental only"], "instrumental only"),
            (["karaoke"], "karaoke"),
        ]
        for tags, expected in cases:
            with self.subTest(tags=tags):
                reason = explicit_non_song_reason("Song title", "", tags, "song.mp3")
                self.assertIn(expected, reason)

    def test_generic_instrument_tags_do_not_trigger_false_rejection(self):
        reason = explicit_non_song_reason(
            "Full Song", "female vocals guitar drums instrumental rock",
            ["guitar", "instrumental", "piano"], "song.mp3"
        )
        self.assertIsNone(reason)

    def test_sampling_license_is_not_accepted_for_this_workflow(self):
        self.assertFalse(allowed_commercial_license(
            "https://creativecommons.org/licenses/sampling+/1.0/", "Sampling Plus"
        ))

    def test_vocal_song_title_not_blocked_by_genre_or_style(self):
        self.assertFalse(is_obvious_non_song(
            "Midnight Train feat. Singer", "rock pop vocals", "complete_mix.mp3"
        ))
        self.assertFalse(is_obvious_non_song(
            "Quiet Song", "folk singer songwriter", "full_song.mp3"
        ))

    def test_a_cappella_stems_and_spoken_word_are_filtered(self):
        for title, tags, filename in [
            ("A Cappella Lead", "vocal", "full_mix.mp3"),
            ("Band Track", "lead vox", "complete.mp3"),
            ("Conversation", "spoken word", "recording.mp3"),
            ("Instrumental Only", "rock", "song.mp3"),
            ("Drum Loop", "electronic", "loop.mp3"),
        ]:
            with self.subTest(title=title):
                self.assertTrue(is_obvious_non_song(title, tags, filename))

    def test_complete_mix_is_preferred_over_other_audio_files(self):
        files = [
            {"download_url": "https://ccmixter.org/content/u/track.wav", "file_name": "track.wav"},
            {"download_url": "https://ccmixter.org/content/u/track.mp3", "file_name": "track.mp3"},
            {"download_url": "https://ccmixter.org/content/u/track.ogg", "file_name": "track.ogg"},
        ]
        self.assertEqual(best_audio_file(files), (
            "track.mp3", "https://ccmixter.org/content/u/track.mp3"
        ))


    def test_generic_words_in_unrelated_tags_do_not_trigger_false_rejection(self):
        self.assertFalse(is_obvious_non_song(
            "A Song About Growth", "stem education; instrumental creativity", "full_mix.mp3"
        ))
        self.assertFalse(is_obvious_non_song(
            "Live Band Performance", "music; vocals; instrumental", "complete_song.mp3"
        ))

    def test_explicit_non_song_phrases_are_still_rejected(self):
        for title, tags, filename in [
            ("Lead Vocal Stem", "vocals", "lead_vox.mp3"),
            ("Piano Version", "instrumental only", "track.mp3"),
            ("Singer", "karaoke backing track", "mix.mp3"),
            ("Podcast Episode", "conversation", "episode.mp3"),
        ]:
            with self.subTest(title=title):
                self.assertTrue(is_obvious_non_song(title, tags, filename))

    @patch("fetch_ccmixter.request_bytes")
    def test_page_tag_parser_reads_single_and_double_quoted_tags(self, request):
        request.return_value = (
            b'<a href="/tags/acappella">acappella</a>'
            b'<a href="https://ccmixter.org/tags/female_vocals">female_vocals</a>'
        )
        self.assertEqual(
            fetch_page_tags("https://ccmixter.org/files/artist/123"),
            ["acappella", "female vocals"],
        )

    def test_recent_english_routes_are_separate_and_prioritized(self):
        recent_terms = [term.lower() for kind, term in RECENT_SEARCH_QUERIES if kind == "search"]
        self.assertTrue(any("english male pop vocals" in term for term in recent_terms))
        self.assertTrue(any("english female jazz vocals" in term for term in recent_terms))
        self.assertEqual(len(recent_terms), 48)

    @patch("fetch_ccmixter.request_json")
    def test_recent_search_uses_date_order_and_one_year_cutoff(self, request_json):
        request_json.return_value = [{"upload_id": "987"}]
        results = search_uploads(
            "search", "english vocals", offset=30,
            sort_by="date", since_unix=1_700_000_000,
        )
        self.assertEqual(results[0]["upload_id"], "987")
        params = request_json.call_args.args[0]
        self.assertEqual(params["sort"], "date")
        self.assertEqual(params["ord"], "desc")
        self.assertEqual(params["sinceu"], 1_700_000_000)
        self.assertEqual(params["offset"], 30)

    @patch("fetch_ccmixter.request_json")
    def test_search_uploads_uses_offset_for_pagination(self, request_json):
        request_json.return_value = [{"upload_id": "456", "upload_name": "New Song"}]
        results = search_uploads("tags", "female_vocals", offset=30)
        self.assertEqual(results[0]["upload_id"], "456")
        params = request_json.call_args.args[0]
        self.assertEqual(params["offset"], 30)
        self.assertEqual(params["limit"], 30)

    def test_api_search_payload_shapes_are_supported(self):
        rows = [{"upload_id": "123", "upload_name": "A Song"}]
        self.assertEqual(entries(rows), rows)
        self.assertEqual(entries({"results": rows}), rows)
        self.assertEqual(entries({"response": rows}), rows)
        self.assertEqual(entries({"unexpected": rows}), [])


    def test_candidate_manifest_is_written_atomically(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candidate_manifest.json"
            payload = {"track.mp3": {"discovery_source": "ccMixter"}}
            with patch("fetch_ccmixter.MANIFEST", path):
                save_manifest(payload)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), payload)
            self.assertFalse(path.with_suffix(".json.tmp").exists())

    def test_corrupt_shared_manifest_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candidate_manifest.json"
            path.write_text("{bad-json", encoding="utf-8")
            with patch("fetch_ccmixter.MANIFEST", path):
                with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
                    load_manifest()
            self.assertEqual(path.read_text(encoding="utf-8"), "{bad-json")

    def test_generic_attribution_metadata_is_canonicalized_to_https_cc_by(self):
        self.assertEqual(
            normalize_commercial_license(
                "http://creativecommons.org/licenses/by/2.5/",
                "Attribution",
            ),
            ("CC BY 2.5", "https://creativecommons.org/licenses/by/2.5/"),
        )
        self.assertEqual(
            normalize_commercial_license(
                "http://creativecommons.org/licenses/by/3.0/",
                "Attribution (3.0)",
            ),
            ("CC BY 3.0", "https://creativecommons.org/licenses/by/3.0/"),
        )

    def test_license_normalization_rejects_noncanonical_or_unsafe_urls(self):
        self.assertIsNone(normalize_commercial_license(
            "http://creativecommons.org/licenses/by-nc/3.0/",
            "Attribution-NonCommercial",
        ))
        self.assertIsNone(normalize_commercial_license(
            "https://evil.example/licenses/by/3.0/",
            "CC BY 3.0",
        ))
        self.assertIsNone(normalize_commercial_license(
            "https://creativecommons.org/licenses/by/3.0/?redirect=evil",
            "CC BY 3.0",
        ))


if __name__ == "__main__":
    unittest.main()
