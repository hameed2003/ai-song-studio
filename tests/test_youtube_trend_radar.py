import json
import unittest
from urllib.parse import parse_qs, urlparse

from youtube_trend_radar import fetch_chart


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class YouTubeTrendRadarTests(unittest.TestCase):
    def test_requests_one_music_chart_region_and_preserves_api_order(self):
        seen = {}

        def fake_open(request, timeout=0):
            seen["request"] = request
            seen["timeout"] = timeout
            return FakeResponse({
                "items": [
                    {
                        "id": "video-one",
                        "snippet": {
                            "title": "Official Song Video",
                            "channelTitle": "Artist Channel",
                            "publishedAt": "2026-12-20T12:00:00Z",
                            "defaultAudioLanguage": "en-US",
                            "defaultLanguage": "en",
                            "categoryId": "10",
                            "tags": ["official music video", "pop"],
                        },
                        "contentDetails": {"duration": "PT3M20S"},
                        "statistics": {"viewCount": "123456", "likeCount": "7000"},
                    },
                    {
                        "id": "video-two",
                        "snippet": {
                            "title": "Another Song",
                            "channelTitle": "Another Artist",
                            "publishedAt": "2026-12-21T12:00:00Z",
                        },
                        "statistics": {"viewCount": "99999"},
                    },
                ]
            })

        report = fetch_chart("not-a-real-key", region="US", max_results=50, opener=fake_open)
        query = parse_qs(urlparse(seen["request"].full_url).query)
        self.assertEqual(query["chart"], ["mostPopular"])
        self.assertEqual(query["regionCode"], ["US"])
        self.assertEqual(query["videoCategoryId"], ["10"])
        self.assertEqual(query["maxResults"], ["50"])
        self.assertIn("contentDetails", query["part"][0])
        self.assertEqual(report["items"][0]["video_id"], "video-one")
        self.assertEqual(report["items"][1]["chart_position"], 2)
        self.assertEqual(report["items"][0]["view_count"], "123456")
        self.assertEqual(report["items"][0]["default_audio_language"], "en-US")
        self.assertEqual(report["items"][0]["video_language"], "en")
        self.assertTrue(report["items"][0]["english_language_metadata_signal"])
        self.assertEqual(report["items"][0]["tags"], ["official music video", "pop"])
        self.assertEqual(report["items"][0]["duration"], "PT3M20S")
        self.assertEqual(report["items"][1]["like_count"], None)
        self.assertFalse(report["items"][1]["english_language_metadata_signal"])
        self.assertIsNone(report["items"][1]["default_audio_language"])
        self.assertFalse("audio_url" in report["items"][0])
        self.assertEqual(report["retrieved_results"], 2)

    def test_missing_key_fails_without_network_access(self):
        with self.assertRaisesRegex(ValueError, "YOUTUBE_API_KEY"):
            fetch_chart("")

    def test_invalid_region_and_result_count_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "two-letter"):
            fetch_chart("key", region="USA")
        with self.assertRaisesRegex(ValueError, "between 1 and 50"):
            fetch_chart("key", max_results=51)

    def test_chart_data_is_not_combined_or_given_a_custom_score(self):
        def fake_open(request, timeout=0):
            return FakeResponse({"items": [{
                "id": "video-one",
                "snippet": {"title": "A song", "channelTitle": "Artist"},
                "statistics": {"viewCount": "10"},
            }]})
        report = fetch_chart("key", region="GB", opener=fake_open)
        self.assertEqual(report["region_code"], "GB")
        self.assertNotIn("popularity_score", report["items"][0])
        self.assertNotIn("audio_quality_score", report["items"][0])
        self.assertIn("does not grant music reuse rights", report["important_notice"])
        self.assertIn("lyrics still need listening confirmation", report["important_notice"])


if __name__ == "__main__":
    unittest.main()
