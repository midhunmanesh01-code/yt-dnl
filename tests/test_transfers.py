"""Run identical offline transfer checks against main and the integration branch."""
import json
import shutil
import subprocess
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import yt_dlp
from yt_dlp.extractor.common import InfoExtractor
from backend import app

SIZES = {480: 854, 720: 1280, 1080: 1920}


class MediaHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class YoutubeIE(InfoExtractor):
    _VALID_URL = r"https://www\.youtube\.com/watch\?v=(?P<id>[\w-]{11})"

    def _real_extract(self, url):
        root = self.root
        formats = [{
            "url": f"{root}/{height}.mp4", "height": height, "width": width,
            "vcodec": "h264", "acodec": "none", "format_id": str(height),
        } for height, width in SIZES.items()]
        formats.append({"url": f"{root}/audio.m4a", "vcodec": "none",
                        "acodec": "aac", "format_id": "audio"})
        if self._match_id(url).endswith("F"):
            formats = [{"url": root + "/combined.mp4", "height": 720, "width": 1280,
                        "vcodec": "h264", "acodec": "aac", "format_id": "combined"}]
        return {"id": self._match_id(url), "title": "Fixture", "formats": formats}


class FixtureDownloader(yt_dlp.YoutubeDL):
    def __init__(self, opts):
        super().__init__({**opts, "proxy": ""}, auto_init=False)
        self.add_info_extractor(YoutubeIE())


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class TransferTests(unittest.TestCase):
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
        subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(cls.root / "720.mp4"),
                        "-i", str(cls.root / "audio.m4a"), "-c", "copy",
                        str(cls.root / "combined.mp4")], check=True)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(MediaHandler, directory=tmp.name))
        YoutubeIE.root = f"http://127.0.0.1:{httpd.server_port}"
        cls.httpd = httpd
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        cls.addClassCleanup(httpd.server_close)
        cls.addClassCleanup(httpd.shutdown)

    def test_fresh_transfers(self):
        self.check_transfers(fresh=True)

    def test_same_title_transfers(self):
        self.check_transfers(fresh=False)

    def check_transfers(self, fresh):
        with TemporaryDirectory() as folder, patch.object(app, "DOWNLOAD_FOLDER", Path(folder)), \
                patch.object(yt_dlp, "YoutubeDL", FixtureDownloader):
            for quality in ("480p", "720p", "1080p", "audio", "fallback"):
                with self.subTest(quality=quality):
                    if fresh:
                        app.DOWNLOAD_FOLDER = Path(folder) / quality
                        app.DOWNLOAD_FOLDER.mkdir()
                    fallback = quality == "fallback"
                    url = "https://www.youtube.com/watch?v=abcdefghij" + ("F" if fallback else "k")
                    query = {"url": url, "quality": "480p" if fallback else quality}
                    with app.app.test_client().get("/download", query_string=query) as response:
                        self.assertEqual(response.status_code, 200)
                        self.assertIn("attachment", response.headers["Content-Disposition"])
                        path = self.root / "output"
                        path.write_bytes(response.data)
                    streams = json.loads(subprocess.check_output([
                        "ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height",
                        "-of", "json", str(path)]))["streams"]
                    video = [(s["width"], s["height"]) for s in streams if s["codec_type"] == "video"]
                    self.assertEqual(sum(s["codec_type"] == "audio" for s in streams), 1)
                    if quality == "audio":
                        self.assertFalse(video)
                    else:
                        height = 720 if fallback else int(quality[:-1])
                        self.assertEqual(video, [(SIZES[height], height)])
                    print(quality, video, "audio OK", "remaining files", len(list(app.DOWNLOAD_FOLDER.iterdir())))
                    self.assertEqual(list(app.DOWNLOAD_FOLDER.iterdir()), [])
