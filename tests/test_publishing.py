import tempfile
import unittest
from pathlib import Path

from analyze_analytics import rank
from visuals import publish_files, scene


class PublishingTests(unittest.TestCase):
    def test_files_and_long_names(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            track = {"title": "Long " * 80, "artist": "A" * 300, "license": "CC BY 3.0"}
            scene(track, 1, 1, out / "s.png")
            publish_files(out, [track], 1265.0)
            self.assertLessEqual(len((out / "title.txt").read_text().strip()), 100)
            self.assertTrue((out / "thumbnail.jpg").stat().st_size > 0)

    def test_analytics_ranking(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "t.csv"
            path.write_text("Video title,Views,Average view duration\nTotal,,\nA,10,0:01:00\nB,5,0:02:00\n")
            self.assertEqual(rank(str(path))[0][0], "B")
