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


if __name__ == "__main__":
    unittest.main()
