import json
import tempfile
import unittest
from pathlib import Path

from discovery_history import DiscoveryHistory


class DiscoveryHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root / "discovery_history.json"
        self.history = DiscoveryHistory(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_source_id_is_remembered_between_instances(self):
        self.history.remember(
            "ccMixter", "12345", title="Night Drive", creator="Singer",
            query="tags:female_vocals", status="seen",
        )
        self.history.save()

        reloaded = DiscoveryHistory(self.path)
        self.assertEqual(
            reloaded.find_match("ccmixter", "12345", title="Night Drive", creator="Singer"),
            "ccmixter:12345",
        )

    def test_sha256_deduplicates_recordings_across_sources(self):
        digest = "a" * 64
        self.history.remember("ccmixter", "123", sha256=digest, status="candidate")
        self.assertEqual(
            self.history.find_match("openverse", "uuid-1", sha256=digest),
            "ccmixter:123",
        )

    def test_stable_page_and_media_urls_ignore_query_strings(self):
        self.history.remember(
            "openverse", "uuid-1",
            page_url="https://example.org/song/42?utm_source=one",
            media_url="https://cdn.example.org/audio/42.mp3?token=old",
        )
        self.assertEqual(
            self.history.find_match(
                "another-source", "different-id",
                page_url="https://example.org/song/42?utm_source=two",
            ),
            "openverse:uuid-1",
        )
        self.assertEqual(
            self.history.find_match(
                "another-source", "different-id",
                media_url="https://cdn.example.org/audio/42.mp3?token=new",
            ),
            "openverse:uuid-1",
        )

    def test_stable_query_identifiers_are_not_discarded(self):
        self.history.remember(
            "openverse", "one",
            media_url="https://cdn.example.org/audio?item_id=123&token=old",
        )
        self.assertIsNone(
            self.history.find_match(
                "openverse", "two",
                media_url="https://cdn.example.org/audio?item_id=456&token=new",
            )
        )

    def test_normalized_title_and_creator_identify_same_song(self):
        self.history.remember(
            "ccmixter", "123", title="The Midnight-Train!",
            creator="The Artist", status="candidate",
        )
        self.assertEqual(
            self.history.find_match(
                "openverse", "abc", title="the midnight train",
                creator="the artist",
            ),
            "ccmixter:123",
        )

    def test_approved_manifest_is_seeded_into_history(self):
        approved = self.root / "approved.json"
        approved.write_text(json.dumps({
            "song.mp3": {
                "title": "Approved Song",
                "artist": "Original Artist",
                "page_url": "https://ccmixter.org/files/uploader/4567",
                "direct_url": "https://ccmixter.org/content/uploader/song.mp3",
                "sha256": "b" * 64,
            }
        }), encoding="utf-8")

        self.assertEqual(self.history.seed_approved_manifest(approved), 1)
        self.assertEqual(
            self.history.find_match("ccmixter", "4567"),
            "ccmixter:4567",
        )
        self.assertEqual(self.history.records["ccmixter:4567"]["status"], "approved")

    def test_approved_and_candidate_statuses_are_not_downgraded(self):
        self.history.remember("ccmixter", "1", status="approved")
        self.history.remember("ccmixter", "1", status="duplicate")
        self.history.remember("ccmixter", "1", status="seen")
        self.assertEqual(self.history.records["ccmixter:1"]["status"], "approved")

        self.history.remember("openverse", "2", status="candidate")
        self.history.remember("openverse", "2", status="seen")
        self.assertEqual(self.history.records["openverse:2"]["status"], "candidate")

    def test_query_history_is_unique_and_bounded(self):
        for index in range(15):
            self.history.remember("ccmixter", "1", query=f"query-{index}")
        queries = self.history.records["ccmixter:1"]["queries"]
        self.assertEqual(len(queries), 12)
        self.assertEqual(queries[0], "query-3")
        self.assertEqual(queries[-1], "query-14")

    def test_old_seen_records_can_be_rechecked_once_after_policy_upgrade(self):
        self.history.remember(
            "openverse", "old-id", title="Maybe a Song", creator="Artist",
            status="seen", policy_version=1,
        )
        # Version 2 is allowed to reconsider an old non-terminal result.
        self.assertIsNone(
            self.history.find_match("openverse", "old-id", policy_version=2)
        )
        self.history.remember(
            "openverse", "old-id", title="Maybe a Song", creator="Artist",
            status="rejected", reason="Rechecked with better filters", policy_version=2,
        )
        # Once rechecked under version 2, it is not downloaded/reprocessed again.
        self.assertEqual(
            self.history.find_match("openverse", "old-id", policy_version=2),
            "openverse:old-id",
        )

    def test_candidate_and_approved_records_are_never_reopened_by_policy_change(self):
        self.history.remember("openverse", "candidate-id", status="candidate", policy_version=1)
        self.history.remember("openverse", "approved-id", status="approved", policy_version=1)
        self.assertEqual(
            self.history.find_match("openverse", "candidate-id", policy_version=99),
            "openverse:candidate-id",
        )
        self.assertEqual(
            self.history.find_match("openverse", "approved-id", policy_version=99),
            "openverse:approved-id",
        )

    def test_openverse_post_download_check_ignores_its_own_processing_record(self):
        self.history.remember(
            "openverse", "audio-123", title="A Song", creator="Artist",
            page_url="https://source.example/song", media_url="https://cdn.example/song.mp3",
            status="processing", policy_version=3,
        )
        self.assertIsNone(self.history.find_match(
            "openverse", "audio-123", sha256="f" * 64,
            media_url="https://cdn.example/song.mp3", policy_version=3,
        ))

    def test_source_processing_record_is_excluded_during_own_post_download_check(self):
        for source in ("internet_archive", "jamendo", "uncommon_ear"):
            with self.subTest(source=source):
                # Give each adapter an isolated ledger; otherwise a prior
                # source's identical URL should correctly count as a real duplicate.
                history = DiscoveryHistory(self.root / f"{source}.json")
                source_id = "test-item-123"
                media_url = f"https://media.example/{source}.mp3?token=old"
                history.remember(
                    source, source_id, title="Song", creator="Artist",
                    page_url=f"https://source.example/{source}", media_url=media_url,
                    status="processing", policy_version=3,
                )
                self.assertIsNone(history.find_match(
                    source, source_id, sha256="a" * 64,
                    media_url=f"https://media.example/{source}.mp3?token=refreshed",
                    policy_version=3,
                ))

    def test_retryable_items_can_be_retried_without_policy_change(self):
        self.history.remember("internet_archive", "item:file.mp3", status="retryable", policy_version=2)
        self.assertIsNone(
            self.history.find_match("internet_archive", "item:file.mp3", policy_version=2)
        )

    def test_interrupted_processing_items_can_be_retried_without_policy_change(self):
        self.history.remember("wikimedia_commons", "page-123", status="processing", policy_version=2)
        self.assertIsNone(
            self.history.find_match("wikimedia_commons", "page-123", policy_version=2)
        )

    def test_legacy_incomplete_seen_reason_can_be_rechecked(self):
        self.history.remember(
            "openverse", "legacy-openverse-id",
            status="seen",
            reason="Search result recorded before metadata/audio screening",
            policy_version=2,
        )
        self.assertIsNone(
            self.history.find_match("openverse", "legacy-openverse-id", policy_version=2)
        )

    def test_ordinary_seen_status_remains_terminal(self):
        self.history.remember(
            "openverse", "completed-seen-id",
            status="seen", reason="Metadata fully checked and no further action required",
            policy_version=2,
        )
        self.assertEqual(
            self.history.find_match("openverse", "completed-seen-id", policy_version=2),
            "openverse:completed-seen-id",
        )

    def test_duplicate_status_is_not_downgraded(self):
        self.history.remember("ccmixter", "duplicate-id", status="duplicate")
        self.history.remember("ccmixter", "duplicate-id", status="seen")
        self.history.remember("ccmixter", "duplicate-id", status="processing")
        self.assertEqual(self.history.records["ccmixter:duplicate-id"]["status"], "duplicate")

    def test_malformed_history_fails_closed_instead_of_resetting(self):
        self.path.write_text("{not-json", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "refusing to reset"):
            DiscoveryHistory(self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{not-json")


if __name__ == "__main__":
    unittest.main()
