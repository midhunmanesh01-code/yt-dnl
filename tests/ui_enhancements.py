"""Offline Chrome coverage for previews, estimates, storage and fresh conversions."""
import json
import logging
import threading
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from backend import app
from tests.static_site import RENDER

PROVIDER = "https://save.brianrianrehan.com"
KEY = "streamvault.history.v1"
FIRST = "abcdefghijk"
SECOND = "12345678901"
URL = f"https://www.youtube.com/shorts/{SECOND}"
TITLE = "A video <b>with markup</b> & accents"
FORMATS = [
    dict(ext="mp4", height=480, hasVideo=True, hasAudio=True, filesize=10_000_000),
    dict(ext="mp4", height=720, hasVideo=True, hasAudio=False, filesizeApprox=20_000_000),
    dict(ext="mp4", height=720, hasVideo=True, hasAudio=False, filesize=30_000_000),
    dict(ext="m4a", hasVideo=False, hasAudio=True, filesize=2_000_000),
    dict(ext="mp4", height=1080, hasVideo=True, hasAudio=False, filesize=-1),
]


def check(browser, origin):
    context = browser.new_context(viewport={"width": 390, "height": 844})
    page = context.new_page()
    page.emulate_media(reduced_motion="reduce")
    errors, previews, conversions, app_paths, delayed = [], [], [], [], []
    page.set_default_timeout(5000)
    page.on("pageerror", lambda error: errors.append(str(error)))
    mode = "hold"
    thumbnails = []

    def respond(route):
        request = route.request
        if request.url.startswith(origin):
            app_paths.append(urlsplit(request.url).path)
            return route.continue_()
        if request.url == RENDER + "/healthz" and request.method == "GET":
            return route.abort()
        headers = {"Access-Control-Allow-Origin": "*"}
        if request.method == "OPTIONS":
            return route.fulfill(status=204, headers={**headers, "Access-Control-Allow-Methods": "POST",
                                                        "Access-Control-Allow-Headers": "content-type"})
        assert "referer" not in request.all_headers() and "cookie" not in request.all_headers()
        if request.url.startswith("https://i.ytimg.com/"):
            assert request.url.startswith(tuple(f"https://i.ytimg.com/vi/{i}/" for i in (FIRST, SECOND)))
            assert "?" not in request.url
            thumbnails.append(request.url.rsplit("/", 1)[-1])
            if mode == "missing" or thumbnails[-1] == "maxresdefault.jpg":
                return route.fulfill(status=404, headers=headers)
            if mode == "tiny" and thumbnails[-1] == "mqdefault.jpg":
                return route.fulfill(headers=headers, content_type="image/svg+xml",
                                     body='<svg xmlns="http://www.w3.org/2000/svg" width="120" height="90"/>')
            return route.fulfill(headers=headers, content_type="image/svg+xml",
                                 body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180"/>')
        if request.url == PROVIDER + "/api/v1/info":
            body = request.post_data_json
            previews.append(body)
            if mode == "hold":
                delayed.append(route)
                return
            if mode == "limit":
                return route.fulfill(status=429, headers=headers, json={"retryAfterSeconds": 60})
            data = dict(id=SECOND, title=TITLE, formats=FORMATS, uploader="Uploader", duration="1:05",
                        thumbnail=f"https://i.ytimg.com/vi/{SECOND}/maxresdefault.jpg?token=PRIVATE")
        elif request.url == PROVIDER + "/api/v1/download?wait=false":
            conversions.append(request.post_data_json)
            data = dict(status="completed", fileAvailable=True, downloadId="fixture", sizeBytes=24000000,
                        downloadToken="PRIVATE", title="Server title",
                        downloadUrl=PROVIDER + "/api/download/fixture/file?token=PRIVATE")
        else:
            assert request.url == PROVIDER + "/api/download/fixture/file?token=PRIVATE"
            return route.fulfill(body="fixture", headers={"Content-Disposition": "attachment; filename=test.mp4"})
        return route.fulfill(headers=headers, json={"success": True, "data": data})

    context.route("**/*", respond)
    page.goto(origin)
    assert not page.locator(".splash").is_visible()
    theme = page.locator("#theme")
    for step, dark in enumerate((True, False, True)):
        if step:
            theme.click()
        assert page.evaluate("document.documentElement.classList.contains('dark')") == dark
        assert theme.get_attribute("aria-pressed") == str(dark).lower()
    field = page.locator("#url-input")
    submit = page.locator("#submit-button")
    rows = page.locator("#entries li")
    assert not page.locator("#preview").is_visible() and page.locator("#empty").is_visible()
    page.evaluate("""Object.defineProperty(navigator, 'clipboard', {
        value: {readText: async () => 'https://youtu.be/abcdefghijk'}
    })""")
    # Exercise paste and immediate reset without depending on the duration of
    # two Playwright mouse actions relative to the 450 ms debounce.
    pasted = page.evaluate("""async () => {
        document.querySelector('#paste').click();
        await Promise.resolve();
        const value = document.querySelector('#url-input').value;
        document.querySelector('[type=reset]').click();
        return value;
    }""")
    assert pasted == "https://youtu.be/" + FIRST and not field.input_value()
    assert not page.locator("#preview").is_visible()
    for invalid in ("not a URL", "https://youtube.com.evil.test/watch?v=" + FIRST,
                    "https://youtube.com/playlist?list=123", "https://user:pass@youtu.be/" + FIRST,
                    "https://youtube.com/watch?v=" + FIRST + "&v=" + SECOND):
        field.fill(invalid)
        submit.click()
        assert field.get_attribute("aria-invalid") == "true"
    field.fill(URL)
    field.fill("https://youtu.be/" + FIRST)
    page.wait_for_timeout(650)
    assert previews == [{"url": "https://www.youtube.com/watch?v=" + FIRST}], (previews, errors)
    assert page.locator("#preview").get_attribute("aria-busy") == "true"
    page.locator("#preview img.loaded").wait_for()
    assert page.locator("#preview img").get_attribute("src").endswith(f"/{FIRST}/mqdefault.jpg")
    thumbnails.clear()
    assert submit.is_enabled()
    mode = "ok"
    field.fill(URL)
    field.fill(URL + "?token=PRIVATE#other")
    page.locator("#video-title").filter(has_text=TITLE).wait_for()
    delayed.pop().fulfill(headers={"Access-Control-Allow-Origin": "*"},
                          json={"success": True, "data": {"id": FIRST, "title": "Stale"}})
    page.wait_for_timeout(500)
    assert page.locator("#video-title").inner_text() == TITLE
    assert not page.locator("#video-title b").count()
    page.locator("#preview img.loaded").wait_for()
    assert all(name == "mqdefault.jpg" for name in thumbnails)
    assert page.locator("#preview img").get_attribute("src").endswith(f"/{SECOND}/mqdefault.jpg")
    assert page.locator("#preview").get_attribute("aria-busy") == "false"
    assert page.locator("#duration").inner_text() == "1:05"
    assert page.locator("#video-info").inner_text() == "Uploader"
    assert page.locator("#video-source").get_attribute("href") == "https://www.youtube.com/watch?v=" + SECOND
    for width in (320, 390, 768, 1440):
        page.set_viewport_size({"width": width, "height": 844})
        box = page.locator("#preview img").bounding_box()
        assert abs(box["width"] / box["height"] - 16 / 9) < .02
        assert box["width"] > 150
    assert len(previews) == 2 and not conversions
    submit.click()
    assert page.locator("#estimate-480p").inner_text() == "Est. 10 MB"
    assert page.locator("#estimate-720p").inner_text() == "Est. 22–32 MB"
    assert not page.locator("#estimate-1080p").inner_text()
    assert not page.locator("#estimate-mp3").inner_text()
    mp3 = dict(ext="mp3", hasAudio=True, hasVideo=False, filesize=1000000)
    assert page.evaluate("track => estimateSize([track], 'mp3')", mp3) == "Est. 1 MB"
    assert not page.evaluate("track => estimateSize([track], '720p')", FORMATS[1])
    portrait = {**FORMATS[0], "height": 1280, "resolution": "720x1280"}
    assert page.evaluate("track => estimateSize([track], '720p')", portrait) == "Est. 10 MB"
    assert not page.evaluate("track => estimateSize([track], '720p')", {**portrait, "hasAudio": "false"})
    with page.expect_download():
        page.locator('[data-quality="720p"]').click()
    assert "Actual size 24 MB" in page.locator("#helper-text").inner_text()
    assert "completed" not in page.locator("body").inner_text().lower()
    assert len(conversions) == 1
    stored = page.evaluate("key => localStorage.getItem(key)", KEY)
    assert "PRIVATE" not in stored and PROVIDER not in stored
    entry, = json.loads(stored)
    assert set(entry) == {"title", "thumbnail", "url", "quality", "format", "startedAt", "sizeBytes"}
    assert entry["url"] == URL and entry["title"] == TITLE and entry["sizeBytes"] == 24000000
    assert entry["thumbnail"].endswith("/mqdefault.jpg")
    page.reload()
    assert rows.count() == 1 and TITLE in rows.inner_text()
    with page.expect_download():
        rows.locator(".again").click()
    assert conversions == [{"url": "https://www.youtube.com/watch?v=" + SECOND,
                            "format": "video", "outputFormat": "mp4", "quality": "720p"}] * 2
    assert len(previews) == 2 and rows.count() == 2
    rows.first.locator(".remove").click()
    page.reload()
    assert rows.count() == 1
    page.locator("#clear").click()
    page.keyboard.press("Escape")
    assert rows.count() == 1
    page.locator("#clear").click()
    page.locator('[value="clear"]').click()
    page.locator("#empty").wait_for()
    assert not page.evaluate("key => localStorage.getItem(key)", KEY)

    # Reset Chrome's per-document image cache before changing the same URL's response.
    page.reload()
    mode = "tiny"
    thumbnails.clear()
    page.evaluate("id => showCover(document.querySelector('#preview .cover'), id, 'https://evil.test')", SECOND)
    page.locator("#preview img.loaded").wait_for(state="attached")
    assert thumbnails == ["mqdefault.jpg", "hqdefault.jpg"], thumbnails
    page.reload()
    mode = "missing"
    thumbnails.clear()
    field.fill(URL)
    page.locator("#video-title").filter(has_text=TITLE).wait_for()
    page.locator("#preview .cover:not(.fetching)").wait_for()
    assert thumbnails == ["mqdefault.jpg", "hqdefault.jpg", "maxresdefault.jpg"], thumbnails
    assert not page.locator("#preview img").count()
    submit.click()
    with page.expect_download():
        page.locator('[data-quality="480p"]').click()
    assert rows.count() == 1

    def seed(value):
        page.evaluate("([key, value]) => localStorage.setItem(key, value)", [KEY, value])
        page.reload()

    seed("broken JSON")
    assert page.locator("#empty").is_visible()
    seed(json.dumps([None, {"url": "javascript:alert(1)"}, {**entry, "thumbnail": "https://evil.test/",
                                                           "claim": "PRIVATE"}]))
    assert rows.count() == 1 and not rows.locator("img").count()
    seed(json.dumps([{**entry, "title": str(i), "thumbnail": ""} for i in range(50)]))
    with page.expect_download():
        rows.first.locator(".again").click()
    page.reload()
    assert rows.count() == 50 and rows.last.locator("a").inner_text() == "48"
    for width in (320, 390, 768, 1440):
        page.set_viewport_size({"width": width, "height": 800})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.evaluate("""() => {
        Storage.prototype.setItem = () => { throw new DOMException('full', 'QuotaExceededError') };
    }""")
    with page.expect_download():
        rows.first.locator(".again").click()
    assert "unavailable" in page.locator("#storage-note").inner_text()
    assert rows.count() == 50
    page.add_init_script("""Object.defineProperty(window, 'localStorage', {
        get() {throw new DOMException('blocked', 'SecurityError');}
    })""")
    page.reload()
    assert "unavailable" in page.locator("#storage-note").inner_text()
    mode = "limit"
    field.fill("https://www.youtube.com/watch?v=" + FIRST)
    page.get_by_text("Preview unavailable").wait_for()
    field.fill(URL)
    page.wait_for_timeout(650)
    assert len(previews) == 4
    submit.click()
    with page.expect_download():
        page.locator('[data-quality="mp3"]').click()
    assert rows.count() == 1 and "Server title" in rows.inner_text()
    assert all(path == "/" or path.startswith("/static/") for path in app_paths)
    assert not errors, errors
    context.close()
    print("Preview, estimate, history, privacy and recovery checks passed.")


if __name__ == "__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with make_server("127.0.0.1", 0, app.app) as server, sync_playwright() as playwright:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = playwright.chromium.launch(channel="chrome")
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
        finally:
            browser.close()
            server.shutdown()
