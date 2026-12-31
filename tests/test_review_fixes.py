import json
import tempfile
import unittest
from pathlib import Path

from discovery_history import DiscoveryHistory
from fetch_ccmixter import explicit_non_song_reason
from fetch_human_tracks import allowed_license
from main import closest_fit
from reconcile_history import reconcile
from review_page import render


class ReviewFixTests(unittest.TestCase):
    def test_review_page_carries_existing_approvals(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "t.html").write_text("const data = __DATA__; const existing = __APPROVED__;")
            (root / "a.json").write_text(json.dumps({"old.mp3": {"title": "__DATA__"}}))
            render({}, root / "t.html", root / "r.html", root / "a.json")
            self.assertIn('"old.mp3": {"title": "__DATA__"}', (root / "r.html").read_text())

    def test_review_page_uses_source_audio_without_local_candidate_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            template = root / "t.html"
            template.write_text(
                "const data = __DATA__; const existing = __APPROVED__; "
                "audio.src = track.direct_url || encodeURIComponent(name);"
            )
            render(
                {"song.mp3": {"title": "Review song", "direct_url": "https://ccmixter.org/content/artist/song.mp3"}},
                template,
                root / "review.html",
                root / "approved.json",
            )
            page = (root / "review.html").read_text(encoding="utf-8")
            self.assertIn("audio.src = track.direct_url || encodeURIComponent(name);", page)
            self.assertIn("https://ccmixter.org/content/artist/song.mp3", page)

    def test_compact_review_page_can_restore_candidate_manifest_without_audio_files(self):
        from review_page import extract_manifest_from_review_page

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            candidate = {
                "song.mp3": {
                    "title": "Remote review",
                    "direct_url": "https://ccmixter.org/content/artist/song.mp3",
                    "sha256": "a" * 64,
                }
            }
            template = root / "t.html"
            template.write_text("const data = __DATA__; const existing = __APPROVED__;")
            render(candidate, template, root / "review.html", root / "approved.json")
            restored = extract_manifest_from_review_page(root / "review.html")
            self.assertEqual(restored, candidate)

    def test_openverse_licence_label(self):
        self.assertTrue(allowed_license("by 4.0", "https://creativecommons.org/licenses/by/4.0/"))
        self.assertFalse(allowed_license("by-nc 4.0", "https://creativecommons.org/licenses/by-nc/4.0/"))

    def test_stems_rejected_at_discovery(self):
        self.assertIsNotNone(explicit_non_song_reason("Song", "stems", [], "a.mp3"))

    def test_lost_candidate_is_reopened(self):
        with tempfile.TemporaryDirectory() as directory:
            history = DiscoveryHistory(Path(directory) / "h.json")
            history.remember("ccmixter", "1", sha256="ab", status="candidate")
            self.assertEqual(reconcile(history, {}), 1)
            self.assertIsNone(history.find_match("ccmixter", "1"))
            self.assertIsNone(history.find_match(sha256="ab"))

    def test_closest_fit(self):
        tracks = [{"duration_seconds": value} for value in (100, 200, 300)]
        self.assertEqual(sum(t["duration_seconds"] for t in closest_fit(tracks, 350)), 400)


if __name__ == "__main__":
    unittest.main()
