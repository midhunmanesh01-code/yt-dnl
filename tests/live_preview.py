"""Check one real open movie preview and capture UI states without a conversion."""
import argparse
from contextlib import contextmanager
import logging
from pathlib import Path
import threading

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from backend import app
from tests.live_provider import VIDEO
from tests.static_site import block_render, static_site

SCREENS = Path("screenshots/refinement")


def capture(page, name, width, height):
    page.set_viewport_size({"width": width, "height": height})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=SCREENS / f"{name}.png", full_page=not page.locator("dialog[open]").count())


def compare_themes(page, state):
    for theme in ("dark", "light"):
        page.mouse.move(0, 0)
        for device, width, height in (("desktop", 1440, 900), ("tablet", 768, 1024), ("mobile", 390, 844)):
            capture(page, f"{state}-{theme}-{device}", width, height)
        page.locator("#theme").click()


@contextmanager
def rollback_site():
    with make_server("127.0.0.1", 0, app.app) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--static", action="store_true")
    args = parser.parse_args()
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with (static_site() if args.static else rollback_site()) as origin, sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        try:
            page = browser.new_page()
            page.emulate_media(reduced_motion="reduce")
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            if args.static:
                block_render(page)
            page.goto(origin)
            compare_themes(page, "empty")
            capture(page, "compact", 320, 568)
            page.locator("#url-input").fill(VIDEO)
            page.locator("#url-input").blur()
            capture(page, "loading", 1280, 860)
            page.locator("#preview:not(.loading)").wait_for(timeout=22000)
            print(page.locator("#preview").inner_text(), flush=True)
            assert page.locator("#video-title").inner_text() == "Big Buck Bunny"
            assert "Blender" in page.locator("#video-info").inner_text()
            assert page.locator("#duration").inner_text()
            image = page.locator("#preview img.loaded")
            image.evaluate("img => img.decode()", timeout=12000)
            primary = image.get_attribute("src")
            assert "/YE7VzlLtp-4/" in primary
            compare_themes(page, "preview")
            page.locator("#submit-button").click()
            print(page.locator("#quality-modal").inner_text())
            capture(page, "formats", 1440, 900)
            capture(page, "compact-formats", 320, 568)
            page.keyboard.press("Escape")
            # Exercise a populated layout in this disposable browser context only.
            page.evaluate("""([url, thumbnail]) => historyList.record({
                url, ...metadata, thumbnail, startedAt: Date.now(), quality: '720p'
            })""", [VIDEO, primary])
            page.locator("[type=reset]").click()
            page.locator("#url-input").blur()
            page.locator("#entries img.loaded").evaluate("img => img.decode()", timeout=12000)
            capture(page, "sample-history", 1280, 800)
            capture(page, "sample-history-mobile", 390, 844)
            # A fresh document avoids reusing the successfully decoded primary.
            # Only its failure is simulated. The fallback is a real YouTube image.
            rejected = []

            def missing(route):
                rejected.append(route.request.url)
                route.fulfill(status=404, headers={"Access-Control-Allow-Origin": "*"})

            page.route(primary, missing)
            page.reload()
            fallback = page.locator("#entries img.loaded")
            fallback.evaluate("img => img.decode()", timeout=12000)
            assert rejected == [primary]
            assert fallback.get_attribute("src") != primary
            assert "/YE7VzlLtp-4/" in fallback.get_attribute("src")
            print("Recovered with", fallback.get_attribute("src"))
            assert not errors, errors
        finally:
            browser.close()
