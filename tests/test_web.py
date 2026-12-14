import io
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend import app

URL = "https://youtu.be/abcdefghijk?list=ignored&t=30"
QUERY = {"url": URL, "quality": "720p"}


class WebTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(app, "DOWNLOAD_FOLDER", self.root))
        self.client = app.app.test_client()
        self.ydl = self.enterContext(patch.object(app.yt_dlp, "YoutubeDL"))
        self.instance = self.ydl.return_value.__enter__.return_value

    def test_reject_invalid(self):
        for query in ({}, {"url": URL}, {**QUERY, "quality": "720p/best"},
                      {**QUERY, "quality": ["audio", "480p"]}, {**QUERY, "cookies": "bad"},
                      {**QUERY, "url": "https://youtu.be.bad/abcdefghijk"},
                      {**QUERY, "url": "https://www.youtube.com/watch?v=abcdefghijk&v="},
                      {**QUERY, "url": "http://user@youtu.be/abcdefghijk"},
                      {**QUERY, "url": "file:///etc/passwd"}):
            self.assertEqual(self.client.get("/download", query_string=query).status_code, 400)
        self.assertEqual(self.client.head("/download", query_string=QUERY).status_code, 405)
        self.ydl.assert_not_called()

    def test_supported_links(self):
        for url in (URL, "https://m.youtube.com/watch?v=abcdefghijk",
                    "https://youtube.com/shorts/abcdefghijk", "https://youtube.com/embed/abcdefghijk"):
            self.assertEqual(app.youtube_url(url), "https://www.youtube.com/watch?v=abcdefghijk")

    def test_same_title_concurrent_and_disconnect(self):
        def extract(url, download):
            self.assertEqual(url, "https://www.youtube.com/watch?v=abcdefghijk")
            path = Path(self.ydl.call_args.args[0]["outtmpl"]).with_suffix(".mp4")
            path.write_bytes(b"a" * 524288)
            self.instance.prepare_filename.return_value = str(path.with_suffix(".webm"))
            return {"title": "Same title"}

        self.instance.extract_info.side_effect = extract
        one = self.client.get("/download", query_string=QUERY)
        two = self.client.get("/download", query_string=QUERY)
        self.assertIn("Same title.mp4", one.headers["Content-Disposition"])
        self.assertTrue(one.cache_control.no_store)
        self.assertEqual(self.client.get("/storage").text, "1.00 MB")
        one.close()
        self.assertEqual(self.client.get("/storage").text, "0.50 MB")
        self.assertEqual(len(two.data), 524288)
        two.close()
        self.assertFalse(list(self.root.iterdir()))
        with self.client.get("/download", query_string=QUERY, headers={"Range": "bytes=0-7"}) as part:
            self.assertEqual(part.status_code, 206)
            self.assertEqual(part.data, b"a" * 8)
        self.assertFalse(list(self.root.iterdir()))

    def test_partial_cleanup_and_safe_errors(self):
        for reason, code in (("Sign in", 403), ("HTTP Error 429", 429), ("not a bot", 429),
                             ("requested format", 422), ("video unavailable", 404),
                             ("timed out", 504), ("disk full", 507), ("other", 502)):
            def failed(*args, **kwargs):
                opts = self.ydl.call_args.args[0]
                Path(opts["outtmpl"]).with_suffix(".part").write_bytes(b"partial")
                opts["logger"].error("PRIVATE_MARKER")
                raise RuntimeError(reason + " PRIVATE_MARKER")
            self.instance.extract_info.side_effect = failed
            log = io.StringIO()
            with redirect_stdout(log), redirect_stderr(log):
                response = self.client.get("/download", query_string=QUERY)
            self.assertEqual(response.status_code, code)
            self.assertNotIn("PRIVATE_MARKER", response.text + log.getvalue())
            self.assertFalse(list(self.root.iterdir()))

    def test_reject_outside_path(self):
        self.instance.extract_info.return_value = {"title": "invalid"}
        self.instance.prepare_filename.return_value = __file__
        self.assertEqual(self.client.get("/download", query_string=QUERY).status_code, 502)
        self.assertFalse(list(self.root.iterdir()))
