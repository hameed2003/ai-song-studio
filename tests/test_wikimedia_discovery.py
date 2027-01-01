import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fetch_human_tracks import (
    allowed_license,
    allowed_download_redirect,
    load_candidate_manifest,
    validate_approval,
    supported_audio_mime,
    CATEGORIES,
)


class WikimediaDiscoveryTests(unittest.TestCase):
    def test_discovery_categories_cover_general_and_varied_vocal_music(self):
        required = {
            "Audio files of songs",
            "Audio files of vocal music",
            "Audio files of male vocalists",
            "Audio files of female vocalists",
            "Audio files of folk music",
            "Audio files of traditional music",
        }
        self.assertTrue(required.issubset(set(CATEGORIES)))
        self.assertNotIn("Audio files of a cappella music", CATEGORIES)
        self.assertNotIn("Audio files of choral music", CATEGORIES)
        self.assertNotIn("Audio files of singing synthesizers", CATEGORIES)

    def test_english_song_category_is_searched_first(self):
        self.assertEqual(CATEGORIES[0], "Audio files of songs in English")

    def test_cc_by_and_cc0_are_allowed_but_restrictive_licenses_are_not(self):
        self.assertTrue(allowed_license(
            "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/"
        ))
        self.assertTrue(allowed_license(
            "CC0 1.0", "https://creativecommons.org/publicdomain/zero/1.0/"
        ))
        self.assertFalse(allowed_license(
            "CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/"
        ))
        self.assertFalse(allowed_license(
            "CC BY-NC 4.0", "https://creativecommons.org/licenses/by-nc/4.0/"
        ))

    def test_ogg_application_mime_is_accepted_only_for_ogg_extensions(self):
        self.assertTrue(supported_audio_mime("application/ogg", ".ogg"))
        self.assertTrue(supported_audio_mime("application/x-ogg", ".oga"))
        self.assertTrue(supported_audio_mime("audio/ogg", ".ogg"))
        self.assertFalse(supported_audio_mime("application/ogg", ".mp3"))
        self.assertFalse(supported_audio_mime("audio/midi", ".mid"))

    def test_shared_candidate_manifest_is_loaded_without_clearing_other_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest = Path(folder) / "candidate_manifest.json"
            existing = {
                "ccmixter_123_song.mp3": {"discovery_source": "ccMixter"},
                "openverse_456_track.ogg": {"discovery_source": "Openverse"},
            }
            manifest.write_text(json.dumps(existing), encoding="utf-8")
            with patch("fetch_human_tracks.MANIFEST", manifest):
                loaded = load_candidate_manifest()
            self.assertEqual(loaded, existing)
            self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), existing)

    def test_corrupt_shared_manifest_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest = Path(folder) / "candidate_manifest.json"
            manifest.write_text("{broken", encoding="utf-8")
            with patch("fetch_human_tracks.MANIFEST", manifest):
                with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
                    load_candidate_manifest()
            self.assertEqual(manifest.read_text(encoding="utf-8"), "{broken")

    def valid_jamendo_approval(self):
        return {
            "approval_status": "APPROVED BY OWNER",
            "approved": True,
            "human_reviewed": True,
            "rights_verified": True,
            "rights_reviewed": True,
            "rights_review_basis": "Test fixture represents explicit owner rights review.",
            "commercial_use_allowed": True,
            "compilation_redistribution_allowed": True,
            "content_type": "vocal_with_instrumental",
            "english_vocals_confirmed": True,
            "non_religious_content_confirmed": True,
            "music_genre": "pop",
            "vocal_profile": "male",
            "package_id": "pop__male",
            "package_classification_confirmed_by_owner": True,
            "direct_url": "https://prod-1.storage.jamendo.com/download/track/12345/mp32/",
            "page_url": "https://www.jamendo.com/track/12345",
            "sha256": "a" * 64,
            "license": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "title": "Test Song",
            "artist": "Test Artist",
        }

    def test_internet_archive_approved_downloads_and_redirects_are_supported(self):
        self.assertTrue(allowed_download_redirect(
            "https://archive.org/download/item/song.mp3",
            "https://ia800.us.archive.org/0/items/item/song.mp3",
        ))
        item = {
            "approval_status": "APPROVED BY OWNER",
            "approved": True,
            "human_reviewed": True,
            "rights_verified": True,
            "rights_reviewed": True,
            "rights_review_basis": "Test-only explicit recording and composition rights review.",
            "commercial_use_allowed": True,
            "compilation_redistribution_allowed": True,
            "content_type": "vocal_with_instrumental",
            "english_vocals_confirmed": True,
            "non_religious_content_confirmed": True,
            "music_genre": "pop",
            "vocal_profile": "male",
            "package_id": "pop__male",
            "package_classification_confirmed_by_owner": True,
            "discovery_source": "Internet Archive",
            "direct_url": "https://archive.org/download/item/song.mp3",
            "page_url": "https://archive.org/details/item",
            "sha256": "c" * 64,
            "license": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "title": "Test Song",
            "artist": "Test Artist",
        }
        validate_approval("archive_song.mp3", item)

    def test_uncommon_ear_originals_must_use_same_public_https_host(self):
        self.assertTrue(allowed_download_redirect(
            "https://freepd.com/files/song.mp3",
            "https://freepd.com/files/song.mp3",
        ))
        self.assertFalse(allowed_download_redirect(
            "https://freepd.com/files/song.mp3",
            "https://cdn.example/song.mp3",
        ))
        self.assertFalse(allowed_download_redirect(
            "https://127.0.0.1/song.mp3",
            "https://127.0.0.1/song.mp3",
        ))

    def test_uncommon_ear_owner_approval_requires_same_public_source_page_host(self):
        item = {
            "approval_status": "APPROVED BY OWNER",
            "approved": True,
            "human_reviewed": True,
            "rights_verified": True,
            "rights_reviewed": True,
            "rights_review_basis": "Test-only explicit recording and composition rights review.",
            "commercial_use_allowed": True,
            "compilation_redistribution_allowed": True,
            "content_type": "vocal_with_instrumental",
            "english_vocals_confirmed": True,
            "non_religious_content_confirmed": True,
            "music_genre": "pop",
            "vocal_profile": "male",
            "package_id": "pop__male",
            "package_classification_confirmed_by_owner": True,
            "discovery_source": "Uncommon Ear",
            "direct_url": "https://freepd.com/files/song.mp3",
            "page_url": "https://freepd.com/music/song",
            "sha256": "b" * 64,
            "license": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "title": "Test Song",
            "artist": "Test Artist",
        }
        validate_approval("uncommon_ear_song.mp3", item)
        cross_host = dict(item, direct_url="https://cdn.example/song.mp3")
        with self.assertRaises(ValueError):
            validate_approval("uncommon_ear_song.mp3", cross_host)

    def test_download_redirects_stay_within_the_validated_source_domain(self):
        self.assertTrue(allowed_download_redirect(
            "https://ccmixter.org/content/u/song.mp3",
            "https://ccmixter.org/content/u/song.mp3",
        ))
        self.assertTrue(allowed_download_redirect(
            "https://upload.wikimedia.org/audio/song.ogg",
            "https://upload.wikimedia.org/audio/song.ogg",
        ))
        self.assertTrue(allowed_download_redirect(
            "https://prod-1.storage.jamendo.com/download/track/12345",
            "https://prod-1.storage.jamendo.com/download/track/12345",
        ))
        self.assertFalse(allowed_download_redirect(
            "https://ccmixter.org/content/u/song.mp3",
            "https://evil.example/song.mp3",
        ))
        self.assertFalse(allowed_download_redirect(
            "https://upload.wikimedia.org/audio/song.ogg",
            "https://cdn.example/audio/song.ogg",
        ))
        self.assertFalse(allowed_download_redirect(
            "http://ccmixter.org/content/u/song.mp3",
            "https://ccmixter.org/content/u/song.mp3",
        ))

    def test_religious_metadata_and_missing_confirmation_are_rejected(self):
        religious = self.valid_jamendo_approval()
        religious["title"] = "Byrd 4-Part Mass - Sanctus"
        with self.assertRaisesRegex(ValueError, "religious"):
            validate_approval("jamendo_song.mp3", religious)

        unconfirmed = self.valid_jamendo_approval()
        unconfirmed.pop("non_religious_content_confirmed")
        with self.assertRaisesRegex(ValueError, "Non-religious"):
            validate_approval("jamendo_song.mp3", unconfirmed)

    def test_owner_approved_jamendo_track_uses_strict_official_urls(self):
        validate_approval("jamendo_song.mp3", self.valid_jamendo_approval())

    def test_jamendo_approval_rejects_untrusted_download_or_page_hosts(self):
        bad_download = self.valid_jamendo_approval()
        bad_download["direct_url"] = "https://evil.example/download/track/12345/file.mp3"
        with self.assertRaisesRegex(ValueError, "Direct audio URL"):
            validate_approval("jamendo_song.mp3", bad_download)

        bad_page = self.valid_jamendo_approval()
        bad_page["page_url"] = "https://jamendo.example/track/12345"
        with self.assertRaisesRegex(ValueError, "Source page"):
            validate_approval("jamendo_song.mp3", bad_page)


if __name__ == "__main__":
    unittest.main()
