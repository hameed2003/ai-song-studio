import tempfile
import unittest
from pathlib import Path

import used_tracks


class UsedTracksTests(unittest.TestCase):
    def test_record_and_match(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            song = {"sha256": "ab", "title": "T", "source_url": "https://x/1/"}
            used_tracks.record(root, [song], "run-1")
            used_tracks.record(root, [song], "run-2")
            tracks = used_tracks.load(root)
            self.assertEqual(len(tracks), 1)
            self.assertIn("https://x/1", used_tracks.keys(tracks))

    def test_damaged_ledger_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / used_tracks.LEDGER_NAME).write_text("{}")
            with self.assertRaises(RuntimeError):
                used_tracks.load(Path(directory))

    def test_title_artist_identity_is_recorded_across_videos(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            song = {"sha256": "cd", "title": "A Song", "artist": "The Singer",
                    "source_url": "https://ccmixter.org/files/x/1"}
            used_tracks.record(root, [song], "video-1")
            keys = used_tracks.keys(used_tracks.load(root))
            self.assertIn(used_tracks.identity_key("A Song", "The Singer"), keys)

    def test_supplied_chromaprint_is_kept_in_the_ledger(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            song = {"sha256": "ef", "title": "Fingerprint test", "artist": "Performer",
                    "source_url": "https://example.org/fingerprint",
                    "audio_fingerprint": "sample-fingerprint-123"}
            used_tracks.record(root, [song], "video-1")
            keys = used_tracks.keys(used_tracks.load(root))
            self.assertIn("fingerprint:sample-fingerprint-123", keys)


if __name__ == "__main__":
    unittest.main()
