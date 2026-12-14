"""Optional headless browser test. Requires Playwright and Chrome."""
import threading
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from backend.app import app


def check(browser, width, height, origin):
    page = browser.new_page(viewport={"width": width, "height": height})
    page.route("https://**/*", lambda route: route.abort())
    requests = []
    errors = []
    page.on("request", lambda request: requests.append(request.url))
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("window.open = (url) => { window.openedUrl = url; };")
    page.goto(origin)
    page.locator("#url-input").fill("https://youtu.be/abcdefghijk?ignored=123")
    page.locator("#local-mode").check()
    page.locator("#submit-button").click()
    page.keyboard.press("Escape")
    assert not page.locator("#quality-modal").is_visible()
    page.locator("#submit-button").click()
    page.get_by_role("button", name="1080p").click()
    assert page.locator("#local-command").text_content() == 'python companion.py "https://youtu.be/abcdefghijk" 1080p'
    page.locator("summary").click()
    assert not page.evaluate("window.openedUrl")
    assert all("abcdefghijk" not in url and "/download" not in url for url in requests)
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    page.get_by_role("button", name="Reset").click()
    assert not page.locator("#local-steps").is_visible()
    assert not page.locator("#local-mode").is_checked()
    page.locator("#url-input").fill("https://www.youtube.com/watch?v=abcdefghijk")
    page.locator("#submit-button").click()
    page.get_by_role("button", name="Audio Only").click()
    target = urlsplit(page.evaluate("window.openedUrl"))
    assert target.path == "/download"
    assert parse_qs(target.query) == {"url": ["https://youtu.be/abcdefghijk"], "quality": ["audio"]}
    assert not errors, errors
    print(f"{width}x{height} passed")
    page.close()


if __name__ == "__main__":
    with make_server("127.0.0.1", 0, app) as server, sync_playwright() as playwright:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            for width, height in ((320, 568), (390, 844), (1024, 768), (1440, 900)):
                check(browser, width, height, f"http://127.0.0.1:{server.server_port}/")
        finally:
            browser.close()
            server.shutdown()
