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
    page.add_init_script("""navigator.clipboard.writeText = async text => {
        if (innerWidth === 320) throw new Error('Clipboard disabled');
        window.copied = text;
    }""")
    page.route("https://**/*", lambda route: route.abort())
    requests = []
    errors = []
    page.on("request", lambda request: requests.append(request.url))
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(origin)
    page.locator("#demo-link").click()
    assert page.locator("#demo-source").is_visible()
    page.keyboard.press("Escape")
    page.locator("#url-input").fill("https://youtu.be/abcdefghijk?ignored=123")
    local = page.locator("#local-mode")
    assert not local.is_checked()
    assert not page.locator("#local-steps").is_visible()
    local.check()
    for quality in ("480p", "720p", "1080p", "audio"):
        page.locator("#submit-button").click()
        assert page.locator("#quality-title").inner_text() == "Choose local quality"
        page.get_by_role("button", name="Audio Only" if quality == "audio" else quality).click()
        assert page.locator("#local-steps").is_visible()
        assert page.locator("#local-command").inner_text() == (
            'python companion.py "https://youtu.be/abcdefghijk" ' + quality)
        assert page.evaluate("document.documentElement.scrollWidth") <= width
    page.locator("#copy-command").click()
    page.locator("#copy-status").wait_for(state="visible", timeout=3000)
    if width == 320:
        assert "Select and copy" in page.locator("#copy-status").inner_text()
    else:
        assert page.evaluate("window.copied") == page.locator("#local-command").inner_text()
    page.locator("#url-input").fill("https://youtu.be/HOfdboHvshg")
    assert not page.locator("#local-steps").is_visible()
    assert not page.locator("#local-command").text_content()
    assert not page.locator("#demo-link").is_visible()
    page.locator("#submit-button").click()
    assert not page.locator("#demo-source").is_visible()
    page.keyboard.press("Escape")
    assert all("/jobs" not in url and "/download" not in url and "abcdefghijk" not in url
               and "HOfdboHvshg" not in url for url in requests)
    page.get_by_role("button", name="Reset").click()
    assert not local.is_checked()
    page.locator("#url-input").fill("https://youtu.be/abcdefghijk")
    page.locator("#submit-button").click()
    assert not page.locator("#demo-source").is_visible()
    page.keyboard.press("Escape")
    assert not page.locator("#quality-modal").is_visible()
    assert all("abcdefghijk" not in url and "/jobs" not in url for url in requests)
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    page.get_by_role("button", name="Reset").click()
    assert not page.locator("#url-input").input_value()
    page.locator("#url-input").fill("https://www.youtube.com/watch?v=abcdefghijk")
    for quality in ("480p", "720p", "1080p", "audio"):
        page.locator("#submit-button").click()
        with page.expect_download(timeout=9000) as output:
            page.get_by_role("button", name="Audio Only" if quality == "audio" else quality).click()
        assert output.value.suggested_filename == "fixture.bin"
        assert Path(output.value.path()).read_text() == quality
        assert page.url == origin and len(page.context.pages) == 1
    page.locator("#url-input").fill("https://youtu.be/abcdefghijX")
    page.locator("#submit-button").click()
    page.get_by_role("button", name="720p").click()
    page.get_by_text("YouTube requested verification.", exact=True).wait_for(timeout=9000)
    assert page.locator("#submit-button").is_enabled()
    assert all("token=" not in url and "abcdefghijk" not in url for url in requests)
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
