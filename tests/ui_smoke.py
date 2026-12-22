"""Optional headless browser test. Requires Playwright and Chrome."""
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from backend import app


def fixture(identifier, quality, folder, *, progress):
    if identifier != "abcdefghijk":
        raise app.DownloadError("YouTube requested verification.", 429)
    path = folder / "fixture.bin"
    path.write_text(quality)
    return path, "fixture.bin"


def check(browser, width, height, origin):
    page = browser.new_page(viewport={"width": width, "height": height})
    page.emulate_media(reduced_motion="reduce")
    page.set_default_timeout(10000)
    # Accelerate polling and exercise AbortController without a 30-second delay.
    page.add_init_script("""const delay = window.setTimeout;
        window.setTimeout = (fn, ms, ...args) =>
          delay(fn, window.testTimeout && ms === 30000 ? 300 :
            [3000, 1500].includes(ms) ? 250 : ms, ...args);""")
    mode = "ok"
    posts = []
    stalled = []
    polls = 0
    provider = "https://save.brianrianrehan.com"

    def respond(route):
        nonlocal polls
        request = route.request
        if not request.url.startswith(provider + "/"):
            return route.abort()
        headers = {"Access-Control-Allow-Origin": "*", "Access-Control-Expose-Headers": "Retry-After"}
        if request.method == "OPTIONS":
            return route.fulfill(status=204, headers={**headers, "Access-Control-Allow-Methods": "GET, POST",
                                                     "Access-Control-Allow-Headers": "content-type"})
        assert "cookie" not in request.all_headers() and "referer" not in request.all_headers()
        if request.url == provider + "/api/v1/info":
            return route.fulfill(status=503, headers=headers, json={"error": "PRIVATE_MARKER"})
        if request.method == "POST":
            assert request.url == provider + "/api/v1/download?wait=false"
            posts.append(request.post_data_json)
            if mode == "timeout":
                stalled.append(route)
                return
            if mode == "format":
                return route.fulfill(status=500, headers=headers,
                                     json={"error": "No compatible format is available for this media. PRIVATE_MARKER"})
            if isinstance(mode, int):
                return route.fulfill(status=mode, headers={**headers, "Retry-After": "90"},
                                     json={"error": "PRIVATE_MARKER"})
            polls = 0
            data = {"downloadId": "job-1", "status": "pending"}
        elif request.url.endswith("/api/v1/download/job-1"):
            polls += 1
            if mode == "expired":
                return route.fulfill(status=410, headers=headers, json={})
            if polls == 1:
                data = {"status": "downloading", "progress": 37.589}
            else:
                host = "https://invalid.example" if mode == "unsafe" else provider
                data = {"status": "completed", "fileAvailable": True,
                        "downloadUrl": host + "/api/download/job-1/file?token=fixture"}
        else:
            assert request.url == provider + "/api/download/job-1/file?token=fixture"
            return route.fulfill(body="provider", headers={"Content-Disposition": "attachment; filename=converted.mp4"})
        route.fulfill(json={"success": True, "data": data}, headers=headers)

    page.route("https://**/*", respond)
    requests = []
    errors = []
    page.on("request", lambda request: requests.append(request.url))
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(origin)
    assert not page.locator("#demo-link, #demo-source").count()
    assert not page.locator(".privacy p").is_visible()
    page.locator(".privacy summary").click()
    assert "third-party" in page.locator(".privacy p").inner_text()
    assert "webdownloader" not in page.locator("body").inner_text().lower()
    assert not page.locator(".privacy a").count()
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    page.locator(".privacy summary").click()
    page.locator("#url-input").fill("https://youtu.be/abcdefghijk?ignored=123")
    assert not page.locator("#local-mode, #local-steps").count()
    page.locator("#submit-button").click()
    assert page.locator("#quality-hint").is_visible()
    page.keyboard.press("Escape")
    assert not posts and page.evaluate("document.documentElement.scrollWidth") <= width

    def start(quality):
        page.locator("#submit-button").click()
        page.get_by_role("button", name="MP3" if quality == "mp3" else quality, exact=True).click()

    def expect_message(fragment):
        page.locator("#helper-text").filter(has_text=fragment).wait_for()
        assert "PRIVATE_MARKER" not in page.locator("#helper-text").inner_text()
        assert "webdownloader" not in page.locator("#helper-text").inner_text().lower()
        assert page.locator("#submit-button").is_enabled()

    for quality in ("480p", "720p", "1080p", "mp3"):
        with page.expect_download(timeout=8000) as output:
            start(quality)
            page.get_by_text("37.5%", exact=False).wait_for()
        assert Path(output.value.path()).read_text() == "provider"
        expected = {"url": "https://www.youtube.com/watch?v=abcdefghijk"}
        if quality == "mp3":
            expected.update(format="audio", outputFormat="mp3")
        else:
            expected.update(format="video", quality=quality, outputFormat="mp4")
        assert posts[-1] == expected
        assert page.url == origin and len(page.context.pages) == 1
        assert page.evaluate("document.documentElement.scrollWidth") <= width
    assert all("/jobs" not in u for u in requests)
    with page.expect_download():
        page.locator("#recovery").click()
    assert len(posts) == 4
    mode = "expired"
    page.locator("#recovery").click()
    expect_message("expired")
    assert len(posts) == 4
    mode = "unsafe"
    start("720p")
    expect_message("invalid download link")
    assert all("invalid.example" not in u for u in requests)
    mode = 403
    start("480p")
    expect_message("denied")
    assert not page.locator("#recovery").is_visible()
    for mode, fragment in (("format", "compatible format"), (500, "StreamVault downloads"),
                           (504, "StreamVault timed out")):
        count = len(posts)
        start("720p")
        expect_message(fragment)
        assert len(posts) == count + 1 and page.locator("#recovery").is_visible()
    mode = "timeout"
    page.evaluate("window.testTimeout = true")
    start("720p")
    expect_message("timed out")
    stalled.pop().abort()
    page.evaluate("window.testTimeout = false")
    page.get_by_role("button", name="Reset").click()
    assert not page.locator("#url-input").input_value()
    mode = 503
    page.locator("#url-input").fill("https://www.youtube.com/watch?v=abcdefghijk")
    for quality in ("480p", "720p", "1080p", "mp3"):
        start(quality)
        expect_message("temporarily unavailable")
        with page.expect_download() as output:
            page.locator("#recovery").click()
        assert Path(output.value.path()).read_text() == quality
        assert page.url == origin and len(page.context.pages) == 1
    page.locator("#url-input").fill("https://youtu.be/abcdefghijX")
    start("720p")
    page.locator("#recovery").click()
    expect_message("YouTube requested verification.")
    mode = 429
    start("480p")
    expect_message("Request limit")
    assert not page.locator("#recovery").is_visible()
    count = len(posts)
    start("720p")
    expect_message("Request limit")
    assert len(posts) == count
    assert all(("token=" not in u and "abcdefghijk" not in u) for u in requests if u.startswith(origin))
    assert not errors, errors
    print(f"{width}x{height} passed")
    page.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, patch.object(app, "DOWNLOAD_FOLDER", Path(tmp)), \
            patch.object(app, "fetch_media", fixture), \
            make_server("127.0.0.1", 0, app.app) as server, sync_playwright() as playwright:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            for width, height in ((320, 568), (390, 844), (1024, 768), (1440, 900)):
                with patch.object(app, "youtube_resume_at", 0.0):
                    check(browser, width, height, f"http://127.0.0.1:{server.server_port}/")
        finally:
            browser.close()
            server.shutdown()
