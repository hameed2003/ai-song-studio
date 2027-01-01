import json
import tempfile
import unittest
from pathlib import Path

from record_used_tracks import record_after_upload


class RecordUsedTracksTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "output"
        self.output.mkdir()
        (self.output / "song_compilation_20min.mp4").write_bytes(b"validated video")

    def write_json(self, name, payload):
        (self.output / name).write_text(json.dumps(payload), encoding="utf-8")

    def test_tracks_are_recorded_only_with_confirmed_upload_and_validated_build(self):
        self.write_json("youtube_upload.json", {
            "status": "uploaded", "video_id": "yt-123", "run_id": "456"
        })
        self.write_json("playlist_preflight.json", {
            "status": "ready",
            "selected": [{
                "sha256": "a" * 64, "title": "Song", "artist": "Artist",
                "source_url": "https://source.example/song", "path": "songs/human/song.mp3",
            }],
        })
        self.write_json("validation.json", {"technical_validation": "passed"})
        self.assertEqual(record_after_upload(self.root, "456"), 1)
        ledger = json.loads((self.root / "used_tracks.json").read_text(encoding="utf-8"))
        self.assertEqual(len(ledger["tracks"]), 1)
        self.assertEqual(ledger["tracks"][0]["used_in"], "YouTube private upload yt-123 (GitHub run 456)")

    def test_no_upload_receipt_does_not_mark_any_track_used(self):
        self.write_json("playlist_preflight.json", {
            "status": "ready", "selected": [{"sha256": "a" * 64}]
        })
        self.write_json("validation.json", {"technical_validation": "passed"})
        self.assertEqual(record_after_upload(self.root, "456"), 0)
        self.assertFalse((self.root / "used_tracks.json").exists())

    def test_receipt_from_another_run_is_rejected(self):
        self.write_json("youtube_upload.json", {
            "status": "uploaded", "video_id": "yt-old", "run_id": "old"
        })
        self.write_json("playlist_preflight.json", {
            "status": "ready", "selected": [{"sha256": "a" * 64}]
        })
        self.write_json("validation.json", {"technical_validation": "passed"})
        with self.assertRaisesRegex(RuntimeError, "different GitHub Actions run"):
            record_after_upload(self.root, "new")


if __name__ == "__main__":
    unittest.main()
