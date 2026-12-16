"""Exercise real yt-dlp transfers, FFmpeg merging and ffprobe without a real account."""
import io
import shutil
import subprocess
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from functools import partial
from http.cookiejar import Cookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from yt_dlp.cookies import YoutubeDLCookieJar
from yt_dlp.extractor.common import InfoExtractor

from backend import app, companion, media
from tests.live_public import probe

URL = "https://youtu.be/abcdefghijk"
SIZES = {480: 854, 720: 1280, 1080: 1920}


class MediaHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path in ("/test-session", "/signed-out"):
            self.send_response(200)
            if self.path == "/test-session":
                self.send_header("Set-Cookie", "fixture=allowed; Path=/; Max-Age=300; HttpOnly")
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<title>StreamVault loopback test</title>")
            return
        if self.path == "/throttle":
            self.server.hits += 1
            self.send_response(429)
            self.send_header("Retry-After", "1200")
            self.end_headers()
            return
        protected = self.path.startswith("/protected/")
        if protected != (self.headers.get("Cookie") == "fixture=allowed"):
            self.send_error(403)
            return
        self.path = self.path.removeprefix("/protected")
        if self.path not in {"/audio.m4a", "/480.mp4", "/720.mp4", "/1080.mp4"}:
            self.send_error(404)
            return
        super().do_GET()


def simulated_browser(browser, profile, logger, **kwargs):
    # A loopback-only test marker. No real browser or YouTube session is loaded.
    assert (browser, profile, kwargs["container"]) == ("firefox", "test-profile", "none")
    jar = YoutubeDLCookieJar()
    jar.set_cookie(Cookie(0, "fixture", "allowed", None, False, "127.0.0.1", False,
                          False, "/", True, False, None, True, None, None, {}))
    return jar


class YoutubeIE(InfoExtractor):
    _VALID_URL = r"https://www\.youtube\.com/watch\?v=(?P<id>[\w-]{11})"

    @property
    def is_authenticated(self):
        return bool(self._downloader.cookiejar)

    def _real_extract(self, url):
        if self._match_id(url) == "abcdefghijT":
            self._download_webpage(self.root + "/throttle", "abcdefghijT")
        root = self.root + ("/protected" if self._match_id(url) == "abcdefghijP" else "")
        formats = [{
            "url": f"{root}/{height}.mp4", "height": height, "width": width,
            "vcodec": "h264", "acodec": "none", "format_id": str(height),
        } for height, width in SIZES.items()]
        formats.append({"url": f"{root}/audio.m4a", "vcodec": "none",
                        "acodec": "aac", "format_id": "audio"})
        return {"id": self._match_id(url), "title": "Fixture", "formats": formats}


class TestDownloader(media.StreamVaultYoutubeDL):
    def __init__(self, opts):
        super().__init__({**opts, "proxy": ""}, auto_init=False)
        self.add_info_extractor(YoutubeIE())


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class TransferFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        ffmpeg = ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i"]
        for height, width in SIZES.items():
            subprocess.run(ffmpeg + [
                f"color=c=red:s={width}x{height}:r=10:d=0.6", "-c:v", "libx264",
                "-preset", "ultrafast", str(cls.root / f"{height}.mp4"),
            ], check=True)
        subprocess.run(ffmpeg + ["sine=duration=0.6", str(cls.root / "audio.m4a")], check=True)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(MediaHandler, directory=tmp.name))
        YoutubeIE.root = f"http://127.0.0.1:{httpd.server_port}"
        cls.httpd = httpd
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        cls.addClassCleanup(httpd.server_close)
        cls.addClassCleanup(httpd.shutdown)

    def setUp(self):
        tmp = TemporaryDirectory(dir=self.root)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.public = self.home / "public"
        self.public.mkdir()
        self.enterContext(patch.object(app, "DOWNLOAD_FOLDER", self.public))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.object(media, "StreamVaultYoutubeDL", TestDownloader))

    def verify(self, quality, path):
        streams = probe(path)
        self.assertEqual(sum(s["codec_type"] == "audio" for s in streams), 1)
        sizes = [(s["width"], s["height"]) for s in streams if s["codec_type"] == "video"]
        if quality in ("audio", "mp3"):
            if quality == "mp3":
                self.assertEqual(streams[0]["codec_name"], "mp3")
            self.assertEqual(sizes, [])
        else:
            height = int(quality[:-1])
            self.assertEqual(sizes, [(SIZES[height], height)])

    def check_protected_transfers(self, protected):
        for quality in media.QUALITIES:
            with self.subTest(quality=quality), redirect_stdout(io.StringIO()), \
                    patch("builtins.input", side_effect=["firefox", "test-profile", "YES"]):
                self.assertEqual(companion.main([protected, quality]), 0)
                output = self.home / "Downloads"
                path, = output.iterdir()
                self.verify(quality, path)
                path.unlink()


class TransferTests(TransferFixture):
    def setUp(self):
        super().setUp()
        self.browser = self.enterContext(patch("yt_dlp.cookies.extract_cookies_from_browser",
                                               side_effect=simulated_browser))

    def test_public_downloads(self):
        for quality in media.QUALITIES:
            with self.subTest(quality=quality):
                with app.app.test_client().get("/download", query_string={
                    "url": URL, "quality": quality,
                }) as response:
                    self.assertEqual(response.status_code, 200)
                    path = self.home / quality
                    path.write_bytes(response.data)
                    self.verify(quality, path)
                self.assertEqual(list(self.public.iterdir()), [])
        self.browser.assert_not_called()

    def test_first_http_429_stops_requests_and_preserves_retry_after(self):
        self.httpd.hits = 0
        with patch.object(app, "youtube_resume_at", 0.0):
            client = app.app.test_client()
            query = {"url": URL[:-1] + "T", "quality": "480p"}
            response = client.get("/download", query_string=query)
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.headers["Retry-After"], "1200")
            self.assertEqual(client.post("/jobs", json=query).status_code, 429)
            self.assertEqual(self.httpd.hits, 1)
            self.assertFalse(list(self.public.iterdir()))

    def test_local_throttling_stops_immediately(self):
        self.httpd.hits = 0
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors, \
                patch("builtins.input", side_effect=["firefox", "test-profile", "YES"]):
            self.assertEqual(companion.main([URL[:-1] + "T", "720p"]), 1)
        self.assertEqual(self.httpd.hits, 1)
        self.assertIn("verification", errors.getvalue())
        self.assertNotIn("server", errors.getvalue())
        self.assertFalse(list((self.home / "Downloads").iterdir()))

    def test_protected_downloads(self):
        protected = URL[:-1] + "P"
        with app.app.test_client().get("/download", query_string={
            "url": protected, "quality": "480p",
        }) as response:
            self.assertEqual(response.status_code, 403)
        self.browser.assert_not_called()
        self.assertEqual(list(self.public.iterdir()), [])
        self.check_protected_transfers(protected)
        self.assertEqual(self.browser.call_count, len(media.QUALITIES))
