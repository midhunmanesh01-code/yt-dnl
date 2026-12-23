"""Deterministic failure and race coverage for independent preview requests."""
from playwright.sync_api import expect, sync_playwright

from tests.static_site import RENDER, static_site
from tests.ui_enhancements import FIRST, SECOND, FORMATS, PROVIDER

IMAGE = '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180"/>'
CORS = {"Access-Control-Allow-Origin": "*"}


def check(browser, site):
    page = browser.new_page(reduced_motion="reduce")
    page.set_default_timeout(6000)
    errors, info, images, held = [], [], [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.add_init_script("""const delay = window.setTimeout;
        window.setTimeout = (fn,ms,...args) => delay(fn,ms === 18000 ? 1200 : ms,...args);""")
    mode = "retry"

    def respond(route):
        url = route.request.url
        if url.startswith(site):
            return route.continue_()
        if url == RENDER + "/healthz":
            return route.abort()
        if url.startswith("https://i.ytimg.com/vi/"):
            images.append(url)
            if mode in ("stall-image", "change") and url.endswith("mqdefault.jpg"):
                held.append(route)
                return
            if mode == "denied-image":
                return route.fulfill(status=403)
            return route.fulfill(headers=CORS, content_type="image/svg+xml", body=IMAGE)
        if route.request.method == "OPTIONS":
            return route.fulfill(status=204, headers={**CORS, "Access-Control-Allow-Methods": "POST",
                                                       "Access-Control-Allow-Headers": "content-type"})
        assert url == PROVIDER + "/api/v1/info"
        identifier = route.request.post_data_json["url"].split("=")[1]
        info.append(identifier)
        if mode == "stall-info":
            held.append(route)
            return
        if mode == "denied":
            return route.fulfill(status=403, headers=CORS, json={})
        if (mode == "retry" and len(info) == 1) or mode == "outage":
            return route.fulfill(status=503, headers=CORS, json={})
        data = dict(id=identifier, title="Video " + identifier, uploader="Channel",
                    duration="1:05", formats=FORMATS)
        route.fulfill(headers=CORS, json=dict(success=True, data=data))

    page.route("**/*", respond)
    page.goto(site)
    field = page.locator("#url-input")
    cover = page.locator("#preview img.loaded")
    title = page.locator("#video-title")
    url = "https://youtu.be/" + FIRST
    field.fill(url)
    expect(cover).to_be_visible()
    expect(title).to_have_text("Video " + FIRST)
    assert info == [FIRST, FIRST]
    for variant in ("https://www.youtube.com/watch?v=", "https://www.youtube.com/shorts/",
                    "https://www.youtube.com/embed/", "https://www.youtube.com/live/"):
        field.fill("")
        field.fill(variant + FIRST)
        expect(title).to_have_text("Video " + FIRST)
        assert page.locator("#estimate-720p").text_content()
        assert page.locator("#duration").text_content() == "1:05"
    assert info == [FIRST, FIRST]
    page.evaluate("() => {const now=Date.now(); Date.now=()=>now+301000}")
    field.fill("")
    field.fill(url)
    expect(title).to_have_text("Video " + FIRST)
    assert len(info) == 3

    # A slow image cannot delay the text. Its next resolution can recover.
    mode = "stall-image"
    page.reload()
    field.fill(url)
    expect(title).to_have_text("Video " + FIRST)
    assert not cover.count() and len(held) == 1
    expect(cover).to_be_visible(timeout=5500)
    assert cover.get_attribute("src").endswith("/hqdefault.jpg")
    held.pop().abort()

    # An obsolete response cannot replace the current video.
    mode = "change"
    page.reload()
    field.fill(url)
    # Wait for the independent details to render while the route holds the image.
    expect(title).to_have_text("Video " + FIRST)
    assert len(held) == 1
    mode = "ok"
    field.fill("https://youtu.be/" + SECOND)
    expect(cover).to_be_visible()
    held.pop().fulfill(headers=CORS, content_type="image/svg+xml", body=IMAGE)
    expect(title).to_have_text("Video " + SECOND)
    assert f"/{SECOND}/" in cover.get_attribute("src")

    # Successful images survive both permanent and temporary provider failures.
    for mode, calls in [("denied", 1), ("outage", 2), ("stall-info", 1)]:
        info.clear()
        page.reload()
        field.fill(url)
        expect(cover).to_be_visible()
        expect(title).to_have_text("Preview unavailable")
        assert len(info) == calls and cover.is_visible()
        assert page.locator("#submit-button").is_enabled()
        if held:
            held.pop().abort()
        mode = "ok"
        field.fill("")
        field.fill(url)
        expect(title).to_have_text("Video " + FIRST)
        assert len(info) == calls + 1

    mode = "denied-image"
    images.clear()
    page.reload()
    field.fill(url)
    expect(title).to_have_text("Video " + FIRST)
    expect(page.locator("#preview img")).to_have_count(0)
    assert len(images) == 3
    assert not errors, errors
    page.close()
    print("Preview retry, timeout, cache, expiry, cancellation and isolation passed.")


if __name__ == "__main__":
    with static_site() as origin, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        try:
            check(browser, origin)
        finally:
            browser.close()
