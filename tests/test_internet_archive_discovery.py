import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fetch_internet_archive import (
    allowed_license,
    download_url,
    eligible_audio_files,
    parse_duration,
    save_manifest,
    has_blocked_archive_metadata,
    SEARCHES,
    SEARCH_ROUTES,
)


class InternetArchiveDiscoveryTests(unittest.TestCase):
    def test_archive_searches_have_separate_genre_and_vocal_routes(self):
        self.assertEqual(len(SEARCH_ROUTES), 48)
        self.assertEqual(len(SEARCHES), 48)
        self.assertTrue(all("licenseurl:" in query for query in SEARCHES))
        self.assertTrue(any('title:"cowboy"' in query for query in SEARCHES))
        self.assertTrue(any('title:"male vocals"' in query for query in SEARCHES))
        self.assertTrue(any('title:"female vocals"' in query for query in SEARCHES))
        self.assertTrue(all("genre" in route and "vocal_profile" in route for route in SEARCH_ROUTES))
        self.assertFalse(any(route.get("classification_confirmed", False) for route in SEARCH_ROUTES))

    def test_preferred_styles_appear_first_and_gospel_is_not_searched(self):
        self.assertEqual(
            [(r["genre"], r["vocal_profile"]) for r in SEARCH_ROUTES[:4]],
            [
                ("romantic", "male"),
                ("romantic", "female"),
                ("country_western", "male"),
                ("country_western", "female"),
            ],
        )
        self.assertFalse(any("gospel" in query or "spiritual" in query for query in SEARCHES))
        self.assertTrue(any('title:"love song"' in query for query in SEARCHES))

    def test_cc_by_and_public_domain_licenses_are_allowed(self):
        allowed = [
            "https://creativecommons.org/licenses/by/2.0/",
            "https://creativecommons.org/licenses/by/2.5/",
            "https://creativecommons.org/licenses/by/3.0/",
            "https://creativecommons.org/licenses/by/4.0/",
            "https://creativecommons.org/publicdomain/zero/1.0/",
            "https://creativecommons.org/publicdomain/mark/1.0/",
            "http://creativecommons.org/licenses/by/3.0/",
        ]
        for url in allowed:
            with self.subTest(url=url):
                self.assertTrue(allowed_license(url))

    def test_restrictive_or_unknown_licenses_are_rejected(self):
        rejected = [
            "https://creativecommons.org/licenses/by-nc/4.0/",
            "https://creativecommons.org/licenses/by-sa/4.0/",
            "https://creativecommons.org/licenses/by-nd/4.0/",
            "https://creativecommons.org/licenses/sampling+/1.0/",
            "",
            "not a license",
        ]
        for url in rejected:
            with self.subTest(url=url):
                self.assertFalse(allowed_license(url))

    def test_duration_parser_accepts_seconds_and_clock_values(self):
        self.assertEqual(parse_duration(245), 245.0)
        self.assertEqual(parse_duration("4:05"), 245.0)
        self.assertEqual(parse_duration("1:04:05"), 3845.0)
        self.assertEqual(parse_duration("unknown"), 0.0)

    def test_audio_files_are_duration_checked_and_deduplicated_by_encoding(self):
        files = [
            {"name": "track01.ogg", "format": "OGG VORBIS", "size": "2000000", "length": "180"},
            {"name": "track01.mp3", "format": "VBR MP3", "size": "3000000", "length": "180"},
            {"name": "track02.mp3", "format": "MP3", "size": "2500000", "length": "4:10"},
            {"name": "too_short.mp3", "format": "MP3", "size": "1000", "length": "0:30"},
            {"name": "too_long.mp3", "format": "MP3", "size": "1000", "length": "20:00"},
            {"name": "video.mp4", "format": "MPEG4", "size": "1000", "length": "180"},
            {"name": "private.mp3", "format": "MP3", "size": "1000", "length": "180", "private": True},
        ]
        result = eligible_audio_files(files)
        names = [item["name"] for item in result]
        self.assertEqual(names, ["track02.mp3", "track01.mp3"])
        self.assertEqual(len(names), len(set(names)))

    def test_archive_download_url_encodes_item_and_filename_safely(self):
        self.assertEqual(
            download_url("sample item", "Disc 1/track one.mp3"),
            "https://archive.org/download/sample%20item/Disc%201/track%20one.mp3",
        )

    def test_archive_screens_out_speeches_covers_and_obvious_mirrors(self):
        self.assertTrue(has_blocked_archive_metadata(
            "Upasana Ke Kshan 06", "Bhagwan Rajneesh", ["Hindi audio"]
        ))
        self.assertTrue(has_blocked_archive_metadata(
            "Song", "Unknown uploader", "Aking Pagmamahal MASHUP Cover"
        ))
        self.assertTrue(has_blocked_archive_metadata(
            "Official topic", "YouTube", "lyrics video"
        ))
        self.assertFalse(has_blocked_archive_metadata(
            "Bedtime Blues", "A known independent musician", ["CC BY music", "vocals"]
        ))
        self.assertFalse(has_blocked_archive_metadata(
            "Rich", "Hans Atom feat. Adisa McKenzie", ["song", "soul"]
        ))
        self.assertTrue(has_blocked_archive_metadata(
            "Byrd 4-Part Mass - Sanctus", "Ensemble Morales", ["choral music"]
        ))
        self.assertTrue(has_blocked_archive_metadata(
            "Old Hymn", "Unknown", ["guitar", "female vocals"]
        ))

    def test_manifest_is_atomically_persisted_for_later_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest_path = Path(folder) / "candidate_manifest.json"
            payload = {
                "ia_test_track.mp3": {
                    "discovery_source": "Internet Archive",
                    "approval_status": "UNREVIEWED - DO NOT PUBLISH",
                }
            }
            with patch("fetch_internet_archive.MANIFEST", manifest_path):
                save_manifest(payload)
            self.assertEqual(json.loads(manifest_path.read_text(encoding="utf-8")), payload)
            self.assertFalse(manifest_path.with_suffix(".json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
