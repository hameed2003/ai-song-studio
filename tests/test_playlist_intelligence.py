import json
import tempfile
import unittest
from pathlib import Path

from playlist_intelligence import build_playlist_report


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
            "commercial_use_allowed": True,
            "compilation_redistribution_allowed": True,
            "content_type": "vocal_with_instrumental",
        }

    def write_manifest(self, tracks):
        path = self.root / "songs" / "approved_tracks.json"
        path.write_text(json.dumps({"schema_version": 1, "tracks": tracks}), encoding="utf-8")
        return path

    def fake_probe(self, path):
        relative = path.relative_to(self.root).as_posix()
        return {"duration_seconds": self.durations[relative]}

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

    def test_same_source_page_with_different_file_bytes_is_rejected(self):
        first = self.add_track("first-copy.mp3", 80, artist="Singer One",
                               source="https://ccmixter.org/files/artist/12345?utm_source=one")
        second = self.add_track("second-copy.mp3", 80, artist="Singer Two",
                                source="https://ccmixter.org/files/artist/12345/")
        self.write_manifest([first, second])
        report = build_playlist_report(self.root, target_seconds=120, probe=self.fake_probe)
        self.assertEqual(len(report.selected), 1)
        self.assertIn("Duplicate source recording page", report.rejected[0]["reason"])

    def test_same_title_and_performer_with_different_source_is_rejected(self):
        first = self.add_track("first-release.mp3", 80, artist="Singer One",
                               source="https://ccmixter.org/files/artist/111")
        second = self.add_track("mirror-copy.mp3", 80, artist="SINGER ONE",
                                source="https://archive.org/details/mirror-copy")
        second["title"] = "  SAME   TITLE! "
        first["title"] = "same title"
        self.write_manifest([first, second])
        report = build_playlist_report(self.root, target_seconds=120, probe=self.fake_probe)
        self.assertEqual(len(report.selected), 1)
        self.assertIn("Duplicate song title and performer identity", report.rejected[0]["reason"])

    def test_same_performer_with_different_titles_is_allowed(self):
        first = self.add_track("first-song.mp3", 70, artist="Singer One",
                               source="https://ccmixter.org/files/artist/211")
        second = self.add_track("second-song.mp3", 70, artist="Singer One",
                                source="https://ccmixter.org/files/artist/212")
        second["title"] = "A Different Song"
        self.write_manifest([first, second])
        report = build_playlist_report(self.root, target_seconds=120, probe=self.fake_probe)
        self.assertEqual(report.status, "ready")
        self.assertEqual(len(report.selected), 2)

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
