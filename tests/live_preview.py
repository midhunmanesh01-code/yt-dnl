"""Check one real open movie preview and capture UI states without a conversion."""
import logging
from pathlib import Path
import threading

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from backend import app
from tests.live_provider import VIDEO

SCREENS = Path("screenshots")


def capture(page, name, width, height):
    page.set_viewport_size({"width": width, "height": height})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=SCREENS / f"{name}.png", full_page=not page.locator("dialog[open]").count())


if __name__ == "__main__":
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with make_server("127.0.0.1", 0, app.app) as server, sync_playwright() as playwright:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = playwright.chromium.launch(channel="chrome")
        try:
            page = browser.new_page()
            page.emulate_media(reduced_motion="reduce")
            page.on("pageerror", lambda error: print(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            capture(page, "desktop", 1440, 900)
            capture(page, "compact", 320, 568)
            page.locator("#url-input").fill(VIDEO)
            page.locator("#preview:not(.loading)").wait_for(timeout=22000)
            print(page.locator("#preview").inner_text(), flush=True)
            assert page.locator("#video-title").inner_text() == "Big Buck Bunny"
            page.locator("#preview img").evaluate("img => img.decode()", timeout=10000)
            assert "/YE7VzlLtp-4/" in page.locator("#preview img").get_attribute("src")
            page.locator("#url-input").blur()
            capture(page, "mobile", 390, 844)
            capture(page, "tablet", 768, 1024)
            page.locator("#submit-button").click()
            print(page.locator("#quality-modal").inner_text())
            capture(page, "formats", 1440, 900)
            capture(page, "compact-formats", 320, 568)
            page.keyboard.press("Escape")
            page.locator("#theme").click()
            capture(page, "dark", 1280, 800)
            page.locator("#theme").click()
            # Exercise a populated layout in this disposable browser context only.
            page.evaluate("""url => historyList.record({
                url, ...metadata, startedAt: Date.now(), quality: '720p'
            })""", VIDEO)
            page.locator("[type=reset]").click()
            page.locator("#url-input").blur()
            page.locator("#entries img").evaluate("img => img.decode()", timeout=10000)
            capture(page, "sample-history", 1280, 800)
            capture(page, "sample-history-mobile", 390, 844)
        finally:
            browser.close()
            server.shutdown()
