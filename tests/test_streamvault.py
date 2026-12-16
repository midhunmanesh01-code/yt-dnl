import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from yt_dlp.cookies import YoutubeDLCookieJar

from backend import app, companion, media

ID = "abcdefghijk"
URL = "https://youtu.be/" + ID


class AppTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(app, "youtube_resume_at", 0.0))
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(app, "DOWNLOAD_FOLDER", self.root))
        self.client = app.app.test_client()

    def test_canonical_ids(self):
        for url in (URL, URL + "?t=22", "https://music.youtube.com/watch?list=ignored&v=" + ID,
                    "https://youtube.com/shorts/" + ID, "https://m.youtube.com/live/" + ID):
            self.assertEqual(media.video_id(url), ID)

    @patch("backend.media.StreamVaultYoutubeDL")
    def test_bad_requests_never_reach_downloader(self, ydl):
        self.assertEqual(self.client.head("/download", query_string={
            "url": URL, "quality": "720p"}).status_code, 405)
        self.assertEqual(self.client.get("/download", query_string={
            "url": URL, "quality": ["720p", "audio"]}).status_code, 400)
        for params in ({}, {"url": URL}, {"url": URL, "quality": "720p/best"},
                       {"url": "https://youtu.be.example/" + ID, "quality": "720p"},
                       {"url": "https://name@youtu.be/" + ID, "quality": "720p"},
                       {"url": "https://youtube.com/watch?v=" + ID + "&v=", "quality": "720p"},
                       {"url": URL + "?" + "a" * 4096, "quality": "720p"},
                       {"url": URL, "quality": "audio", "browser": "firefox"},
                       {"url": URL, "quality": "audio", "cookiesfrombrowser": "chrome"}):
            self.assertEqual(self.client.get("/download", query_string=params).status_code, 400)
        self.assertEqual(self.client.post("/download").status_code, 405)
        ydl.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_busy_server_and_live_streams(self):
        with app.extraction:
            response = self.client.get("/download", query_string={"url": URL, "quality": "480p"})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(self.client.get("/").status_code, 200)
        self.assertFalse(app.extraction.locked())
        self.assertEqual(list(self.root.iterdir()), [])
        for status in ("is_live", "is_upcoming"):
            with self.assertRaisesRegex(media.DownloadError, "live stream"):
                media.reject_live({"live_status": status})
        self.assertIsNone(media.reject_live({"live_status": "was_live"}))

    def test_companion_is_opt_in_and_bundle_contains_only_distributable_files(self):
        page = self.client.get("/").text.lower()
        self.assertIn('id="local-mode"', page)
        self.assertIn('href="/companion.zip"', page)
        self.assertNotIn('type="password"', page)
        self.assertEqual(self.client.post("/companion.zip").status_code, 405)
        with self.client.get("/companion.zip") as response:
            self.assertIn("attachment", response.headers["Content-Disposition"])
            with ZipFile(io.BytesIO(response.data)) as bundle:
                self.assertCountEqual(bundle.namelist(), [
                    "companion.py", "media.py", "check_runtime.py", "media-requirements.txt",
                    "COMPANION.md"])
                bundle.extractall(self.root)
        run = subprocess.run([sys.executable, "companion.py", URL, "720p"], cwd=self.root,
                             input="firefox\ntest-profile\n\n", text=True, capture_output=True,
                             timeout=30, check=True)
        self.assertIn("Cancelled", run.stdout)

    @patch("backend.media.shutil.which", return_value=None)
    def test_no_merger_keeps_quality_cap(self, which):
        self.assertEqual(media.options(self.root, "720p")["format"], "best[height<=720][ext=mp4]")
        self.assertEqual(media.options(self.root, "audio")["format"], "bestaudio")

    def test_ytdlp_detects_deno(self):
        import yt_dlp_ejs
        self.assertIsNotNone(yt_dlp_ejs)
        with media.yt_dlp.YoutubeDL(media.options(self.root, "audio")) as ydl:
            self.assertTrue(ydl._js_runtimes["deno"].info.supported)

    def test_storage_isolation_and_close_cleanup(self):
        def fake_download(identifier, quality, directory):
            path = directory / "media.mp4"
            path.write_bytes(b"a" * 524288)
            return path, "same.mp4"

        with patch.object(app, "fetch_media", side_effect=fake_download):
            query = {"url": URL, "quality": "720p"}
            one = self.client.get("/download", query_string=query)
            two = self.client.get("/download", query_string=query)
            self.assertEqual(self.client.get("/storage").text, "1.00 MB")
            one.close()  # Interrupted stream.
            self.assertEqual(self.client.get("/storage").text, "0.50 MB")
            self.assertEqual(len(two.data), 524288)
            two.close()
            self.assertEqual(self.client.get("/storage").text, "0.00 MB")
            self.assertEqual(list(self.root.iterdir()), [])

    @patch("backend.media.StreamVaultYoutubeDL")
    def test_public_challenge_is_sanitized_and_not_retried(self, ydl):
        instance = ydl.return_value.__enter__.return_value
        instance.extract_info.side_effect = RuntimeError("Sign in to confirm you're not a bot PRIVATE_MARKER")
        output = io.StringIO()
        with redirect_stderr(output), redirect_stdout(output):
            response = self.client.get("/download", query_string={"url": URL, "quality": "720p"})
            opts = ydl.call_args.args[0]
            for method in ("warning", "debug", "info", "error"):
                getattr(opts["logger"], method)("PRIVATE_MARKER")
        self.assertEqual(response.status_code, 429)
        self.assertIn("verification", response.text)
        self.assertNotIn("PRIVATE_MARKER", response.text + output.getvalue())
        self.assertNotIn("cookiesfrombrowser", opts)
        self.assertNotIn("cookiefile", opts)
        self.assertEqual(opts["extractor_retries"], 0)
        self.assertEqual(set(opts["js_runtimes"]), {"deno"})
        instance.extract_info.assert_called_once()
        self.assertEqual(list(self.root.iterdir()), [])

    @patch("backend.media.StreamVaultYoutubeDL")
    def test_upstream_throttling_wrapped_in_player_failure(self, ydl):
        instance = ydl.return_value.__enter__.return_value

        def denied(*args, **kwargs):
            logger = ydl.call_args.args[0]["logger"]
            logger.warning("Unable to download: HTTP Error 403 PRIVATE_MARKER")
            logger.warning("HTTP Error 429 PRIVATE_MARKER")
            raise RuntimeError("Failed to extract any player response")

        instance.extract_info.side_effect = denied
        response = self.client.get("/download", query_string={"url": URL, "quality": "720p"})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["Retry-After"], "900")
        self.assertEqual(self.client.post("/jobs", json={"url": URL, "quality": "audio"}).status_code, 429)
        self.assertNotIn("PRIVATE_MARKER", response.text)
        instance.extract_info.assert_called_once()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_retry_after_date_and_invalid_values(self):
        with patch("backend.media.time.time", return_value=0):
            self.assertEqual(media.retry_delay("Thu, 01 Jan 1970 00:02:20 GMT"), 140)
        for value in ("0", "-10", None, "invalid", "1.5"):
            self.assertIsNone(media.retry_delay(value))

    def test_failures(self):
        self.assertEqual(media.failure("All player responses are invalid").status, 403)
        logger = media.QuietLogger()
        logger.classify("http error 403: PRIVATE_MARKER")
        self.assertEqual(logger.signals, {"http error 403"})
        for reason, status in (("Requested format is not available", 422),
                               ("Your session expired", 401), ("Sign in to continue", 401),
                               ("Private video", 403), ("HTTP Error 429", 429),
                               ("No space left", 507), ("Timed out", 504), ("unknown", 502)):
            self.assertEqual(media.failure(reason, local=True).status, status)
        with self.assertRaisesRegex(media.DownloadError, "expired"):
            media.QuietLogger().warning("The provided YouTube account cookies are no longer valid.")


class CompanionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(redirect_stderr(io.StringIO()))

    @patch("backend.media.StreamVaultYoutubeDL")
    def test_no_access_without_explicit_consent_and_profile(self, ydl):
        for answers in (["firefox", "test", ""], ["edge", "Default", "yes"],
                        ["firefox", "../test"], ["firefox", ""], ["unknown"]):
            with patch("builtins.input", side_effect=answers):
                companion.main([URL, "720p"])
        ydl.assert_not_called()

    @patch("backend.media.StreamVaultYoutubeDL")
    def test_unreadable_or_signed_out_stops_before_transfer(self, ydl):
        instance = ydl.return_value.__enter__.return_value
        for browser, profile in (("edge", "Default"), ("chrome", "Profile 2")):
            if browser == "edge":
                instance.get_info_extractor.return_value.is_authenticated = False
            else:
                instance.get_info_extractor.side_effect = RuntimeError("PRIVATE_MARKER")
            with TemporaryDirectory() as home, patch.object(Path, "home", return_value=Path(home)), \
                    patch("builtins.input", side_effect=[browser, profile, "YES"]):
                self.assertEqual(companion.main([URL, "audio"]), 1)
                self.assertEqual(list((Path(home) / "Downloads").iterdir()), [])
                opts = ydl.call_args.args[0]
                self.assertEqual(opts["cookiesfrombrowser"], (browser, profile, None, None))
                self.assertNotIn("cookiefile", opts)
                self.assertFalse(opts["cachedir"])
        instance.extract_info.assert_not_called()
        self.assertIn("No active", self.errors.getvalue())
        self.assertIn("Cannot open", self.errors.getvalue())
        self.assertNotIn("PRIVATE_MARKER", self.errors.getvalue())

    @patch.dict(os.environ, RENDER="true")
    @patch("builtins.input")
    def test_refuse_hosted_execution(self, prompt):
        self.assertEqual(companion.main([URL, "720p"]), 1)
        prompt.assert_not_called()

    @patch("backend.media.StreamVaultYoutubeDL.urlopen")
    @patch("yt_dlp.cookies.extract_cookies_from_browser", return_value=YoutubeDLCookieJar())
    def test_youtube_extractor_rejects_empty_session_offline(self, browser, network):
        with TemporaryDirectory() as home, patch.object(Path, "home", return_value=Path(home)), \
                patch("builtins.input", side_effect=["firefox", "test-profile", "YES"]):
            self.assertEqual(companion.main([URL, "audio"]), 1)
            self.assertIn("No active YouTube session", self.errors.getvalue())
            self.assertFalse(list((Path(home) / "Downloads").iterdir()))
        browser.assert_called_once()
        network.assert_not_called()

    def test_local_challenge_warning_is_sanitized(self):
        logger = media.QuietLogger(local=True)
        with self.assertRaises(media.DownloadError) as result:
            logger.warning("Please verify your identity PRIVATE_MARKER")
        self.assertEqual(result.exception.status, 429)
        self.assertNotIn("PRIVATE_MARKER", str(result.exception))

    @patch("backend.media.StreamVaultYoutubeDL")
    def test_local_failure_does_not_leak_or_fall_back(self, ydl):
        instance = ydl.return_value.__enter__.return_value
        instance.get_info_extractor.return_value.is_authenticated = True
        for reason, expected in (("Sign in to confirm you're not a bot", "verification"),
                                 ("This session has expired", "expired"),
                                 ("Requested format is not available", "matching stream"),
                                 ("Private video", "profile lacks access")):
            with self.subTest(reason=reason), TemporaryDirectory() as home, \
                    patch.object(Path, "home", return_value=Path(home)), \
                    patch("builtins.input", side_effect=["firefox", "test-profile", "YES"]):
                instance.extract_info.reset_mock()
                self.errors.seek(0)
                self.errors.truncate()
                instance.extract_info.side_effect = RuntimeError(reason + " PRIVATE_MARKER")
                self.assertEqual(companion.main([URL, "720p"]), 1)
                instance.extract_info.assert_called_once()
                self.assertIn(expected, self.errors.getvalue())
                self.assertNotIn("PRIVATE_MARKER", self.errors.getvalue())
                self.assertEqual(list((Path(home) / "Downloads").iterdir()), [])

    def test_existing_file_preserved(self):
        with TemporaryDirectory() as folder:
            first = Path(folder) / "title.mp4"
            first.write_bytes(b"original")
            source = Path(folder) / "media.mp4"
            source.write_bytes(b"new")
            saved = companion.save(source, first)
            self.assertEqual(saved.name, "title (1).mp4")
            self.assertEqual(first.read_bytes(), b"original")
            self.assertEqual(saved.read_bytes(), b"new")
