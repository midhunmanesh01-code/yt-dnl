"""Opt-in signed-download check through the real StreamVault UI, using Blender's Big Buck Bunny."""
import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, TimeoutError as BrowserTimeout
from werkzeug.serving import make_server

from backend import app
from tests.static_site import RENDER, block_render, static_site

STAGING = "https://streamvault-staging.onrender.com/"
PRODUCTION = "https://streamvault-e2b4.onrender.com/"
PROVIDER = "save.brianrianrehan.com"
VIDEO = "https://www.youtube.com/watch?v=YE7VzlLtp-4"
SIZES = {"480p": (854, 480), "720p": (1280, 720), "1080p": (1920, 1080), "mp3": None}


def check_media(path, quality):
    opts = ["-v", "error", "-protocol_whitelist", "file", "-format_whitelist", "mov,mp3"]
    info = json.loads(subprocess.check_output([
        "ffprobe", *opts, "-show_entries", "format=duration:stream=codec_type,codec_name,width,height",
        "-of", "json", str(path)], timeout=30))
    assert abs(float(info["format"]["duration"]) - 596.5) < 2, info
    tracks = info["streams"]
    audio, = [t for t in tracks if t["codec_type"] == "audio"]
    dimensions = [(t["width"], t["height"]) for t in tracks if t["codec_type"] == "video"]
    assert dimensions == ([SIZES[quality]] if SIZES[quality] else []), tracks
    if quality == "mp3":
        assert audio["codec_name"] == "mp3"
    print("  ffprobe", tracks, flush=True)
    subprocess.run(["ffmpeg", "-nostdin", *opts, "-xerror", "-threads", "4", "-i", str(path),
                    "-map", "0:a", "-map", "0:v?", "-f", "null", "-"], check=True, timeout=300)
    print("  Full decode passed", flush=True)


def verify(browser, origin, quality, mobile):
    page = browser.new_page(accept_downloads=True, is_mobile=mobile, has_touch=mobile,
                            viewport={"width": 390, "height": 844} if mobile else {"width": 1440, "height": 900})
    origin_host = urlsplit(origin).hostname
    render_requests = block_render(page) if origin_host == "localhost" else None
    served, observed, errors = [], [], []
    sizes = []
    started = []
    page.on("pageerror", lambda error: errors.append(error.name))

    def record(request):
        target = urlsplit(request.url)
        if target.hostname == origin_host:
            served.append(target.path)
        if target.hostname == PROVIDER:
            if target.path.startswith("/api/download/"):
                started.append(monotonic())
            elif target.path == "/api/v1/download" and request.method == "POST":
                observed.append(request.post_data_json)

    def status(response):
        target = urlsplit(response.url)
        if target.hostname == PROVIDER and target.path.startswith("/api/v1/download/") and response.ok:
            data = response.json().get("data", {})
            if data.get("status") == "completed" and data.get("sizeBytes"):
                sizes.append(int(data["sizeBytes"]))

    page.on("request", record)
    page.on("response", status)
    try:
        page.goto(origin, wait_until="domcontentloaded", timeout=120000)
        assert page.locator('[data-provider="direct"]').count(), "Direct download build is not live"
        assert "webdownloader" not in page.locator("body").text_content().lower()
        assert page.locator(".privacy summary").count() == 1 and not page.locator("#demo-link").count()
        page.locator("#url-input").fill(VIDEO)
        page.locator("#submit-button").click()
        print(quality, "mobile" if mobile else "desktop", "starting", flush=True)
        begin = monotonic()
        downloads = []
        page.on("download", downloads.append)
        page.get_by_role("button", name="MP3" if quality == "mp3" else quality, exact=True).click()
        last = None
        while not downloads and monotonic() - begin < 960:
            message = page.locator("#helper-text").inner_text()
            if message != last:
                print(" ", message, flush=True)
                last = message
            if page.locator("#submit-button").is_enabled() and not downloads:
                try:
                    page.wait_for_event("download", timeout=12000)
                except BrowserTimeout:
                    if not downloads:
                        raise AssertionError("No automatic attachment: " + message) from None
            page.wait_for_timeout(500)
        assert len(downloads) == 1, "Expected one automatic download"
        download = downloads[0]
        assert urlsplit(download.url).hostname == PROVIDER
        assert download.suggested_filename.lower().endswith(".mp3" if quality == "mp3" else ".mp4")
        path = Path(download.path())
        end = monotonic()
        size = path.stat().st_size
        assert started and (not sizes or sizes[-1] == size), (sizes, size)
        assert len(observed) == 1 and observed[0]["url"] == VIDEO
        assert all(p == "/" or p.startswith("/static/") for p in served), served
        if render_requests is not None:
            assert render_requests == [("GET", RENDER + "/healthz")]
        assert page.url == origin, f"Unexpected navigation to host {urlsplit(page.url).hostname}"
        assert len(page.context.pages) == 1, "Unexpected new browser tab"
        assert not errors, errors
        if page.locator("#entries").count():
            entry = page.evaluate("JSON.parse(localStorage.getItem('streamvault.history.v1'))[0]")
            assert entry["url"] == VIDEO and entry["quality"] == quality
            if sizes:
                assert entry["sizeBytes"] == size and "Actual size" in page.locator("#helper-text").inner_text()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        print(f"  {size} bytes, ready {started[0]-begin:.1f}s, total {end-begin:.1f}s, "
              f"{size/1048576/(end-started[0]):.2f} MiB/s, app paths: {served}", flush=True)
        check_media(path, quality)
    finally:
        page.close()


def test_origin(origin, formats):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            for quality in formats:
                verify(browser, origin, quality, quality in ("480p", "mp3"))
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--staging", action="store_true")
    target.add_argument("--production", action="store_true")
    target.add_argument("--static", action="store_true")
    parser.add_argument("--formats", nargs="+", choices=SIZES, default=list(SIZES))
    args = parser.parse_args()
    if args.static:
        with static_site() as origin:
            test_origin(origin, args.formats)
    elif args.staging or args.production:
        test_origin(STAGING if args.staging else PRODUCTION, args.formats)
    else:
        with TemporaryDirectory() as tmp, make_server("127.0.0.1", 0, app.app) as server:
            app.DOWNLOAD_FOLDER = Path(tmp)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                test_origin(f"http://127.0.0.1:{server.server_port}/", args.formats)
                assert not list(app.DOWNLOAD_FOLDER.iterdir())
            finally:
                server.shutdown()
