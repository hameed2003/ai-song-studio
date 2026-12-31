import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from audit_candidates import audit


class CandidateAuditTests(unittest.TestCase):
    def test_manifest_only_candidate_remains_reviewable_via_source_audio(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            candidates = root / "songs" / "candidates"
            candidates.mkdir(parents=True)
            audio = b"fixture candidate audio bytes"
            digest = hashlib.sha256(audio).hexdigest()
            item = {
                "title": "Remote Review Song",
                "artist": "Test Artist",
                "page_url": "https://ccmixter.org/files/testartist/124",
                "direct_url": "https://ccmixter.org/content/testartist/remote-song.mp3",
                "license": "CC BY 4.0",
                "license_url": "https://creativecommons.org/licenses/by/4.0/",
                "sha256": digest,
                "duration_seconds": 180,
                "discovery_source": "ccMixter",
                "metadata_evidence": {"vocal_metadata_level": "high"},
            }
            (candidates / "candidate_manifest.json").write_text(
                json.dumps({"remote.mp3": item}), encoding="utf-8"
            )
            (root / "discovery_history.json").write_text(
                json.dumps({"schema_version": 1, "records": {"ccmixter:124": {"sha256": digest}}}),
                encoding="utf-8",
            )
            (root / "approved.json").write_text("{}", encoding="utf-8")
            report = audit(root, candidates)
            self.assertEqual(report["ready_for_listening"], 1)
            self.assertEqual(report["issue_counts"], {})

    def test_source_importability_simulation_does_not_require_a_real_rights_review(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            candidates = root / "songs" / "candidates"
            candidates.mkdir(parents=True)
            audio = b"fixture candidate audio bytes"
            (candidates / "song.mp3").write_bytes(audio)
            digest = hashlib.sha256(audio).hexdigest()
            item = {
                "title": "Test Song",
                "artist": "Test Artist",
                "page_url": "https://ccmixter.org/files/testartist/123",
                "direct_url": "https://ccmixter.org/content/testartist/song.mp3",
                "license": "CC BY 4.0",
                "license_url": "https://creativecommons.org/licenses/by/4.0/",
                "sha256": digest,
                "duration_seconds": 180,
                "discovery_source": "ccMixter",
                "metadata_evidence": {"vocal_metadata_level": "high"},
            }
            (candidates / "candidate_manifest.json").write_text(
                json.dumps({"song.mp3": item}), encoding="utf-8"
            )
            (root / "discovery_history.json").write_text(
                json.dumps({"schema_version": 1, "records": {"ccmixter:123": {"sha256": digest}}}),
                encoding="utf-8",
            )
            (root / "approved.json").write_text("{}", encoding="utf-8")
            report = audit(root, candidates)
            self.assertEqual(report["total"], 1)
            self.assertEqual(report["ready_for_listening"], 1)
            self.assertNotIn("not_importable", report["issue_counts"])


if __name__ == "__main__":
    unittest.main()
