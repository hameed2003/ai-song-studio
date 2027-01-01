import json
import tempfile
import unittest
from pathlib import Path

from playlist_intelligence import DEFAULT_TARGET_SECONDS, build_playlist_report


class PlaylistIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "songs" / "human").mkdir(parents=True)
        (self.root / "output").mkdir()
        self.durations = {}

    def tearDown(self):
        self.temp.cleanup()

    def add_track(self, filename, seconds=60, folder="human", artist="Artist",
                  source="https://commons.wikimedia.org/wiki/File:track"):
        relative = f"songs/{folder}/{filename}"
        path = self.root / relative
        path.write_bytes(filename.encode("utf-8"))
        self.durations[relative] = seconds
        return {
            "id": Path(filename).stem,
            "path": relative,
            "title": Path(filename).stem,
            "artist": artist,
            "source_url": source,
            "license": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "approved": True,
            "human_reviewed": True,
            "rights_verified": True,
            "rights_reviewed": True,
            "rights_review_basis": "Test fixture: owner reviewed source recording and composition rights.",
            "commercial_use_allowed": True,
            "compilation_redistribution_allowed": True,
            "content_type": "vocal_with_instrumental",
            "english_vocals_confirmed": True,
            "non_religious_content_confirmed": True,
            "music_genre": "pop",
            "vocal_profile": "male",
            "package_id": "pop__male",
            "package_classification_confirmed_by_owner": True,
        }

    def write_manifest(self, tracks):
        path = self.root / "songs" / "approved_tracks.json"
        path.write_text(json.dumps({"schema_version": 1, "tracks": tracks}), encoding="utf-8")
        return path

    def fake_probe(self, path):
        relative = path.relative_to(self.root).as_posix()
        return {"duration_seconds": self.durations[relative]}

    def test_default_target_is_15_minutes(self):
        self.assertEqual(DEFAULT_TARGET_SECONDS, 900)

    def test_valid_distinct_tracks_make_ready_playlist(self):
        tracks = [
            self.add_track("one.mp3", 70, artist="Singer One",
                           source="https://commons.wikimedia.org/a"),
            self.add_track("two.mp3", 70, artist="Singer Two",
                           source="https://archive.org/b"),
        ]
        self.write_manifest(tracks)
        report = build_playlist_report(self.root, target_seconds=120, probe=self.fake_probe)
        self.assertEqual(report.status, "ready")
        self.assertEqual(len(report.selected), 2)
        self.assertGreaterEqual(report.selected_duration_seconds, 120)


    def test_different_genres_and_vocal_profiles_are_never_combined(self):
        male_pop = self.add_track("male-pop.mp3", 80, artist="Pop Singer")
        female_jazz = self.add_track("female-jazz.mp3", 90, artist="Jazz Singer")
        female_jazz.update({
            "music_genre": "jazz",
            "vocal_profile": "female",
            "package_id": "jazz__female",
        })
        self.write_manifest([male_pop, female_jazz])
        report = build_playlist_report(self.root, target_seconds=150, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertEqual(report.selected_duration_seconds, 90)
        self.assertEqual(len(report.selected), 1)
        self.assertEqual(len({item["package_id"] for item in report.selected}), 1)
        self.assertTrue(any("Other package minutes" in note for note in report.notes))

    def test_auto_selects_one_complete_package_and_does_not_mix(self):
        male_pop = self.add_track("male-pop-one.mp3", 80, artist="Pop Singer One")
        male_pop_two = self.add_track("male-pop-two.mp3", 70, artist="Pop Singer Two",
                                      source="https://archive.org/pop-two")
        female_jazz = self.add_track("female-jazz.mp3", 170, artist="Jazz Singer")
        female_jazz.update({
            "music_genre": "jazz",
            "vocal_profile": "female",
            "package_id": "jazz__female",
        })
        self.write_manifest([male_pop, male_pop_two, female_jazz])
        report = build_playlist_report(self.root, target_seconds=150, probe=self.fake_probe)
        self.assertEqual(report.status, "ready")
        self.assertEqual({item["package_id"] for item in report.selected}, {"jazz__female"})

    def test_explicit_package_selects_only_that_group(self):
        male_pop = self.add_track("male-pop.mp3", 140)
        female_jazz = self.add_track("female-jazz.mp3", 180)
        female_jazz.update({
            "music_genre": "jazz",
            "vocal_profile": "female",
            "package_id": "jazz__female",
        })
        self.write_manifest([male_pop, female_jazz])
        report = build_playlist_report(
            self.root, target_seconds=120, probe=self.fake_probe, package="pop__male"
        )
        self.assertEqual(report.status, "ready")
        self.assertEqual({item["package_id"] for item in report.selected}, {"pop__male"})

    def test_mismatched_package_fields_are_rejected(self):
        track = self.add_track("wrong-package.mp3")
        track["package_id"] = "jazz__female"
        self.write_manifest([track])
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertIn("does not match", report.rejected[0]["reason"])

    def test_english_vocals_must_be_confirmed_by_listening_not_metadata(self):
        for value in (None, False):
            with self.subTest(value=value):
                track = self.add_track("not-confirmed.mp3")
                if value is None:
                    track.pop("english_vocals_confirmed", None)
                else:
                    track["english_vocals_confirmed"] = value
                self.write_manifest([track])
                report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
                self.assertEqual(report.status, "insufficient_music")
                self.assertIn("English lyrics/vocals", report.rejected[0]["reason"])

    def test_non_religious_content_must_be_confirmed(self):
        for value in (None, False):
            with self.subTest(value=value):
                track = self.add_track("religion-not-confirmed.mp3")
                if value is None:
                    track.pop("non_religious_content_confirmed", None)
                else:
                    track["non_religious_content_confirmed"] = value
                self.write_manifest([track])
                report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
                self.assertEqual(report.status, "insufficient_music")
                self.assertIn("Non-religious content", report.rejected[0]["reason"])

    def test_clearly_religious_metadata_is_rejected_even_with_confirmation(self):
        track = self.add_track("sanctus.mp3")
        track["title"] = "Byrd 4-Part Mass - Sanctus"
        self.write_manifest([track])
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertIn("religious", report.rejected[0]["reason"])

    def test_acapella_is_rejected(self):
        track = self.add_track("solo.mp3")
        track["content_type"] = "acapella"
        self.write_manifest([track])
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertIn("a cappella", report.rejected[0]["reason"])

    def test_missing_redistribution_right_is_rejected(self):
        track = self.add_track("restricted.mp3")
        track["compilation_redistribution_allowed"] = False
        self.write_manifest([track])
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertIn("redistribution", report.rejected[0]["reason"])

    def test_exact_duplicate_audio_is_not_counted_twice(self):
        first = self.add_track("first.mp3", 80)
        second = self.add_track("second.mp3", 80)
        (self.root / second["path"]).write_bytes((self.root / first["path"]).read_bytes())
        self.write_manifest([first, second])
        report = build_playlist_report(self.root, target_seconds=120, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertEqual(len(report.selected), 1)
        self.assertIn("Duplicate audio content", report.rejected[0]["reason"])

    def test_path_traversal_is_rejected(self):
        track = self.add_track("valid.mp3")
        track["path"] = "../../outside.mp3"
        self.write_manifest([track])
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertIn("must be inside", report.rejected[0]["reason"])

    def test_ai_generated_song_path_is_rejected(self):
        ai_dir = self.root / "songs" / "ai"
        ai_dir.mkdir(parents=True)
        track = self.add_track("generated.mp3", folder="ai")
        self.write_manifest([track])
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertIn("must be inside songs/human", report.rejected[0]["reason"])
    def test_unreviewed_track_is_rejected(self):
        track = self.add_track("unreviewed.mp3")
        track["human_reviewed"] = False
        self.write_manifest([track])
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertIn("manually reviewed", report.rejected[0]["reason"])

    def test_automatic_owner_policy_cannot_bypass_review(self):
        track = self.add_track("automatic.mp3")
        track["approval_mode"] = "automatic_owner_policy"
        track["human_reviewed"] = False
        track["rights_verified"] = False
        self.write_manifest([track])
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertTrue(any("manually reviewed" in item["reason"] for item in report.rejected))

    def test_missing_written_rights_review_is_rejected(self):
        track = self.add_track("rights-not-reviewed.mp3")
        track["rights_reviewed"] = False
        track["rights_review_basis"] = ""
        self.write_manifest([track])
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertIn("explicitly reviewed", report.rejected[0]["reason"])

    def test_noncommercial_or_sharealike_licence_is_rejected(self):
        track = self.add_track("restricted-license.mp3")
        track["license"] = "CC BY-NC-SA 4.0"
        track["license_url"] = "https://creativecommons.org/licenses/by-nc-sa/4.0/"
        self.write_manifest([track])
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertIn("commercial-use", report.rejected[0]["reason"])

    def test_same_title_and_artist_is_not_counted_twice(self):
        first = self.add_track("cover-one.mp3", 80, artist="Same Performer")
        second = self.add_track("cover-two.mp3", 80, artist="Same Performer")
        second["title"] = first["title"]
        self.write_manifest([first, second])
        report = build_playlist_report(self.root, target_seconds=120, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertEqual(len(report.selected), 1)
        self.assertIn("title/artist identity", report.rejected[0]["reason"])

    def test_short_library_is_not_repeated(self):
        track = self.add_track("short.mp3", 90)
        self.write_manifest([track])
        report = build_playlist_report(self.root, target_seconds=180, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertEqual(len(report.selected), 1)
        self.assertEqual(report.selected_duration_seconds, 90)
        self.assertTrue(any("No track is repeated" in note for note in report.notes))

    def test_missing_manifest_is_blocked(self):
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "blocked")
        self.assertIn("manifest not found", report.rejected[0]["reason"])

    def test_non_object_manifest_is_blocked_cleanly(self):
        path = self.root / "songs" / "approved_tracks.json"
        path.write_text(json.dumps([{"id": "not-a-manifest"}]), encoding="utf-8")
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "blocked")
        self.assertIn("root must be a JSON object", report.rejected[0]["reason"])

    def test_duplicate_track_ids_are_rejected(self):
        first = self.add_track("first.mp3", 80, artist="Singer One")
        second = self.add_track("second.mp3", 80, artist="Singer Two",
                                source="https://archive.org/second")
        second["id"] = first["id"]
        self.write_manifest([first, second])
        report = build_playlist_report(self.root, target_seconds=120, probe=self.fake_probe)
        self.assertEqual(report.status, "insufficient_music")
        self.assertIn("Duplicate track id", report.rejected[0]["reason"])

    def test_aac_extension_is_supported(self):
        track = self.add_track("aac-track.aac", 60)
        self.write_manifest([track])
        report = build_playlist_report(self.root, target_seconds=30, probe=self.fake_probe)
        self.assertEqual(report.status, "ready")


if __name__ == "__main__":
    unittest.main()
