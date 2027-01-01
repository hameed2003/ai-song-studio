import io
import json
import tempfile
import unittest
from pathlib import Path

import upload_youtube

ENV = {name: "x" for name in upload_youtube.CREDENTIALS}


class Reply(io.BytesIO):
    def __init__(self, payload=b"", headers=None):
        super().__init__(payload)
        self.headers = headers or {}


class UploadTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        (self.out / "title.txt").write_text("Mix\n", encoding="utf-8")
        (self.out / "description.txt").write_text("Credits <here>\n", encoding="utf-8")
        (self.out / "song_compilation_20min.mp4").write_bytes(b"video")

    def test_uploads_as_private(self):
        requests = []
        replies = [Reply(b'{"access_token": "t"}'),
                   Reply(headers={"Location": "https://upload.example/session"}),
                   Reply(b'{"id": "abc"}')]

        def opener(request, timeout):
            requests.append(request)
            return replies.pop(0)

        self.assertEqual(upload_youtube.upload(self.out, ENV, opener), "abc")
        sent = json.loads(requests[1].data)
        self.assertEqual(sent["status"]["privacyStatus"], "private")
        self.assertEqual(sent["snippet"]["description"], "Credits (here)")
        self.assertEqual(requests[2].get_method(), "PUT")

    def test_missing_credentials_remove_stale_upload_receipt(self):
        receipt = self.out / "youtube_upload.json"
        receipt.write_text('{"status": "uploaded", "video_id": "old"}', encoding="utf-8")
        original_out = upload_youtube.OUT
        original_receipt = upload_youtube.UPLOAD_RECEIPT
        try:
            upload_youtube.OUT = self.out
            upload_youtube.UPLOAD_RECEIPT = receipt
            from unittest.mock import patch
            with patch.dict("os.environ", {}, clear=True):
                self.assertEqual(upload_youtube.main(), 0)
            self.assertFalse(receipt.exists())
        finally:
            upload_youtube.OUT = original_out
            upload_youtube.UPLOAD_RECEIPT = original_receipt

    def test_successful_upload_writes_receipt(self):
        receipt = self.out / "youtube_upload.json"
        original_out = upload_youtube.OUT
        original_receipt = upload_youtube.UPLOAD_RECEIPT
        try:
            upload_youtube.OUT = self.out
            upload_youtube.UPLOAD_RECEIPT = receipt
            from unittest.mock import patch
            with patch.dict("os.environ", {
                "YOUTUBE_CLIENT_ID": "id",
                "YOUTUBE_CLIENT_SECRET": "secret",
                "YOUTUBE_REFRESH_TOKEN": "refresh",
                "GITHUB_RUN_ID": "789",
            }, clear=True), patch("upload_youtube.upload", return_value="video-789"):
                self.assertEqual(upload_youtube.main(), 0)
            payload = json.loads(receipt.read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "uploaded")
            self.assertEqual(payload["video_id"], "video-789")
            self.assertEqual(payload["run_id"], "789")
        finally:
            upload_youtube.OUT = original_out
            upload_youtube.UPLOAD_RECEIPT = original_receipt

    def test_refuses_to_cut_credits(self):
        (self.out / "description.txt").write_text("a" * 5001, encoding="utf-8")
        with self.assertRaises(RuntimeError):
            upload_youtube.metadata(self.out)


if __name__ == "__main__":
    unittest.main()
