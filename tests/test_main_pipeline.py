import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg/FFprobe required")
class MediaPipelineTests(unittest.TestCase):
    def test_short_synthetic_tone_builds_and_validates_video_container(self):
        # This is a technical pipeline fixture only, NOT a music track or deliverable.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "songs" / "human" / "synthetic_test_tone.wav"
            source.parent.mkdir(parents=True)
            output = root / "output"
            assets = root / "assets"
            temp_audio = output / "normalized_audio"
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
                "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(source),
            ], check=True)

            track = {
                "id": "synthetic-test-tone",
                "path": "songs/human/synthetic_test_tone.wav",
                "title": "Synthetic test tone (not music)",
                "artist": "Test fixture",
                "source_url": "https://example.invalid/test-fixture",
                "license": "Test fixture only",
                "license_url": "https://example.invalid/test-license",
                "music_genre": "pop", "vocal_profile": "male", "package_id": "pop__male",
                "duration_seconds": 5.0,
                "sha256": "test-fixture-only",
            }
            with (
                patch.object(main, "ROOT", root),
                patch.object(main, "OUT_DIR", output),
                patch.object(main, "ASSET_DIR", assets),
                patch.object(main, "TEMP_DIR", temp_audio),
            ):
                video = main.render_video([track], target_seconds=3)
                validation = main.validate_video(video, minimum_seconds=3)
                self.assertTrue(video.is_file())
                self.assertEqual(validation["resolution"], "1920x1080")
                self.assertGreaterEqual(validation["duration_seconds"], 3)
                self.assertEqual(validation["technical_validation"], "passed")
                self.assertIn("Requires listening review", validation["content_validation"])

    def test_render_keeps_previous_mp4_until_new_render_is_ready(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "songs" / "human" / "synthetic_test_tone.wav"
            source.parent.mkdir(parents=True)
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
                "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(source),
            ], check=True)
            output = root / "output"
            assets = root / "assets"
            temp_audio = output / "normalized_audio"
            output.mkdir(parents=True)
            previous = output / "song_compilation.mp4"
            previous.write_bytes(b"PREVIOUS-VALIDATED-MP4")
            track = {
                "id": "synthetic-test-tone",
                "path": "songs/human/synthetic_test_tone.wav",
                "title": "Synthetic test tone (not music)",
                "artist": "Test fixture",
                "source_url": "https://example.invalid/test-fixture",
                "license": "Test fixture only",
                "license_url": "https://example.invalid/test-license",
                "music_genre": "pop", "vocal_profile": "male", "package_id": "pop__male",
                "duration_seconds": 5.0,
                "sha256": "test-fixture-only",
            }
            with (
                patch.object(main, "ROOT", root),
                patch.object(main, "OUT_DIR", output),
                patch.object(main, "ASSET_DIR", assets),
                patch.object(main, "TEMP_DIR", temp_audio),
            ):
                pending = main.render_video([track], target_seconds=3)
                self.assertEqual(pending.name, "song_compilation.pending.mp4")
                self.assertTrue(pending.is_file())
                self.assertEqual(previous.read_bytes(), b"PREVIOUS-VALIDATED-MP4")
                main.validate_video(pending, minimum_seconds=3)
                self.assertEqual(previous.read_bytes(), b"PREVIOUS-VALIDATED-MP4")

    def test_default_target_is_15_minutes(self):
        self.assertEqual(main.DEFAULT_TARGET_SECONDS, 900)

    def test_timestamp_format(self):
        self.assertEqual(main.format_timestamp(0), "00:00:00")
        self.assertEqual(main.format_timestamp(3661), "01:01:01")


if __name__ == "__main__":
    unittest.main()
