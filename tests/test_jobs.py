import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from backend import app
from backend.jobs import Downloads


class JobTests(unittest.TestCase):
    request = {"url": "https://youtu.be/abcdefghijk", "quality": "720p"}

    def setUp(self):
        self.enterContext(patch.object(app, "youtube_resume_at", 0.0))
        self.client = app.app.test_client()
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(app, "DOWNLOAD_FOLDER", self.root))
        self.enterContext(patch.object(app, "jobs", Downloads(app.extraction)))
        self.fetch = self.enterContext(patch.object(app, "fetch_media"))

    def start(self):
        res = self.client.post("/jobs", json=self.request)
        self.assertEqual(res.status_code, 202)
        self.assertTrue(res.cache_control.no_store)
        return res.json

    def wait(self, key):
        for _ in range(200):
            result = self.client.post("/jobs/status", json=key)
            if result.json["state"] != "preparing":
                return result
            time.sleep(.01)
        self.fail("Job did not finish")

    def test_input_boundaries(self):
        for body in ([], None, {"url": "bad", "quality": "720p"},
                     {**self.request, "quality": ["720p"]}, {**self.request, "quality": "best"},
                     {**self.request, "cookies": "rejected"}):
            self.assertEqual(self.client.post("/jobs", json=body).status_code, 400)
        self.assertEqual(self.client.post("/jobs", json=self.request,
                         headers={"Sec-Fetch-Site": "cross-site"}).status_code, 400)
        self.assertEqual(self.client.get("/jobs/file").status_code, 405)
        self.fetch.assert_not_called()

    def test_background_isolation_and_one_time_claim(self):
        started, finish = Event(), Event()
        def fetch(identifier, quality, folder, *, progress):
            progress({"status": "downloading", "downloaded_bytes": 1048576})
            started.set()
            finish.wait(3)
            path = folder / "clip.mp4"
            path.write_bytes(b"clip")
            return path, "clip.mp4"

        self.fetch.side_effect = fetch
        key = self.start()
        try:
            self.assertTrue(started.wait(2))
            self.assertIn("1.0 MiB", self.client.post("/jobs/status", json=key).json["message"])
            self.assertEqual(self.client.post("/jobs/file", data=key).status_code, 409)
            self.assertEqual(self.client.post("/jobs", json=self.request).status_code, 503)
            self.assertEqual(self.client.get("/").status_code, 200)
        finally:
            finish.set()
        self.assertEqual(self.wait(key).json["state"], "ready")
        self.assertEqual(self.client.post("/jobs/file", data={"token": "wrong"}).status_code, 410)
        with self.client.post("/jobs/file", data=key) as response:
            self.assertTrue(response.cache_control.no_store)
            self.assertIn("attachment", response.headers["Content-Disposition"])
            self.assertEqual(response.data, b"clip")
            self.assertEqual(self.client.post("/jobs/file", data=key).status_code, 410)
        self.assertFalse(list(self.root.iterdir()))

    def test_failure_cleanup_and_no_retry(self):
        def blocked(identifier, quality, folder, *, progress):
            (folder / "temp.part").write_bytes(b"partial")
            raise app.DownloadError("Verification required", 429)
        self.fetch.side_effect = blocked
        result = self.wait(self.start())
        self.assertEqual(result.status_code, 429)
        self.assertEqual(result.json["message"], "Verification required")
        self.fetch.assert_called_once()
        self.assertFalse(list(self.root.iterdir()))

    def test_trailer_must_match_publisher_checksum(self):
        with patch("backend.demo.urlopen") as source:
            source.return_value.__enter__.return_value.read.side_effect = [b"wrong", b""]
            res = self.client.post("/jobs", json={**self.request, "url": "https://youtu.be/HOfdboHvshg"})
            status = self.wait(res.json)
            self.assertEqual(status.status_code, 502)
            self.assertIn("verify", status.json["message"])
            self.assertFalse(list(self.root.iterdir()))
            self.fetch.assert_not_called()

    def test_shared_cooldown_prevents_both_routes_from_retrying(self):
        self.fetch.side_effect = app.DownloadError("Rate limited", 429, retry_after=1800)
        with patch.object(app, "monotonic", return_value=10) as clock:
            failed = self.wait(self.start())
            self.assertEqual(failed.headers["Retry-After"], "1800")
            clock.return_value = 110
            other = {"url": "https://youtu.be/abcdefghijX", "quality": "audio"}
            for res in (self.client.post("/jobs", json=other),
                        self.client.get("/download", query_string=other)):
                self.assertEqual(res.status_code, 429)
                self.assertEqual(res.headers["Retry-After"], "1700")
                self.assertTrue(res.cache_control.no_store)
            clock.return_value = 1811
            self.fetch.assert_called_once()
            self.fetch.side_effect = app.DownloadError("Unavailable", 404)
            self.assertEqual(self.wait(self.start()).status_code, 404)
            self.assertEqual(self.fetch.call_count, 2)

    def test_abandoned_job_expires(self):
        app.jobs.lifetime = .15
        self.fetch.return_value = (self.root / "clip", "clip")
        key = self.start()
        self.assertEqual(self.wait(key).json["state"], "ready")
        for _ in range(100):
            if not list(self.root.iterdir()):
                break
            time.sleep(.01)
        self.assertFalse(list(self.root.iterdir()))
        self.assertEqual(self.client.post("/jobs/status", json=key).status_code, 410)
