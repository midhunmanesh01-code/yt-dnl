"""Chrome integration across sites. --live-backup uses the CC BY Sintel trailer."""
import argparse
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from backend import app
from tests.static_site import static_site
from tests.ui_enhancements import FIRST, KEY, PROVIDER, FORMATS, check as check_features
from tests.ui_smoke import fixture


def check(browser, site, backend, awake, traffic, live):
    page = browser.new_page(accept_downloads=True)
    page.set_default_timeout(12000)
    errors, served, attachments = [], [], []
    page.on("pageerror", lambda error: errors.append(error.name))
    page.on("request", lambda req: served.append(urlsplit(req.url).path)
            if req.url.startswith(site) else None)
    identifier = "HOfdboHvshg" if live else FIRST
    outage = False

    def provider(route):
        req = route.request
        path = urlsplit(req.url).path
        headers = {"Access-Control-Allow-Origin": site.rstrip("/")}
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers={**headers, "Access-Control-Allow-Methods": "POST",
                                                      "Access-Control-Allow-Headers": "content-type"})
        assert "referer" not in req.all_headers() and "cookie" not in req.all_headers()
        if path == "/api/v1/info":
            data = dict(id=identifier, title="Open movie", formats=FORMATS)
        elif path == "/api/v1/download":
            if outage:
                return route.fulfill(status=503, headers=headers, json={})
            key = req.post_data_json.get("quality", "mp3")
            data = dict(downloadId=key, status="completed", sizeBytes=len(key),
                        downloadUrl=f"{PROVIDER}/api/download/{key}/file?token=temporary")
        else:
            key = path.split("/")[3]
            assert path == f"/api/download/{key}/file"
            attachments.append(key)
            return route.fulfill(body=key, headers={**headers, "Content-Disposition": "attachment"})
        route.fulfill(headers=headers, json={"success": True, "data": data})

    page.route(PROVIDER + "/**", provider)
    page.route("https://i.ytimg.com/**", lambda route: route.abort())
    page.goto(site)
    expect(page.locator(".splash")).to_be_visible()
    expect(page.locator(".splash")).to_be_hidden(timeout=5500)
    assert [(method, path) for method, path, *_ in traffic] == [("GET", "/healthz")]
    page.fill("#url-input", "bad")
    assert len(traffic) == 1
    page.fill("#url-input", "https://youtu.be/" + identifier)
    expect(page.locator("#video-title")).to_have_text("Open movie")
    helper = page.locator("#helper-text")
    assert not helper.inner_text()
    for quality in ("480p", "720p", "1080p", "mp3"):
        page.click("#submit-button")
        with page.expect_download() as pending:
            page.click(f'[data-quality="{quality}"]')
        download = pending.value
        assert download.url.startswith(PROVIDER + "/api/download/")
        assert Path(download.path()).read_text() == quality
        assert "Actual size" in helper.inner_text()
    assert attachments == ["480p", "720p", "1080p", "mp3"]
    assert all(path == "/" or path.startswith("/static/") for path in served)
    assert [(method, path) for method, path, *_ in traffic] == [("GET", "/healthz")]
    assert not awake.is_set()
    # Changing the link must not trigger a second wake.
    page.fill("#url-input", "")
    page.fill("#url-input", "https://youtu.be/" + identifier)
    outage = True
    expect(page.locator("#video-title")).to_have_text("Open movie")
    page.click("#submit-button")
    page.click('[data-quality="480p"]')
    page.locator("#recovery").wait_for()
    # Chrome must run its own CORS preflights without Playwright interception.
    page.unroute_all(behavior="wait")
    page.click("#recovery")
    expect(helper).to_contain_text("Waking up")
    assert len(traffic) == 1
    with page.expect_download(timeout=150000 if live else 15000) as pending:
        awake.set()
    download = pending.value
    assert download.url == backend + "/jobs/file"
    path = Path(download.path())
    if live:
        assert path.stat().st_size > 10000 and download.suggested_filename.endswith(".mp4")
    else:
        assert path.read_bytes() == b"480p"
    assert page.url == site
    assert all(origin == site.rstrip("/") and not query for _, _, origin, query, _ in traffic)
    assert traffic[-1][-1] == "navigate"
    routes = [(method, path) for method, path, *_ in traffic]
    for route in [("GET", "/healthz"), ("OPTIONS", "/jobs"), ("POST", "/jobs"),
                  ("POST", "/jobs/file")]:
        assert routes.count(route) == 1, routes
    assert ("OPTIONS", "/jobs/status") in routes
    assert ("POST", "/jobs/status") in routes
    history = page.evaluate("key => localStorage.getItem(key)", KEY)
    assert history and "temporary" not in history and "token" not in history
    page.route("https://i.ytimg.com/**", lambda route: route.abort())
    page.reload()
    assert page.evaluate("key => localStorage.getItem(key)", KEY) == history
    expect(page.locator("#entries").first).to_be_visible()
    page.goto(backend)
    assert page.evaluate("key => localStorage.getItem(key)", KEY) is None
    page.unroute_all(behavior="wait")
    with static_site(backend) as untrusted:
        page.goto(untrusted)
        assert page.evaluate("""url => fetch(url + '/jobs', {
            method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'
        }).then(() => false, () => true)""", backend)
        assert traffic[-1][:3] == ("OPTIONS", "/jobs", untrusted.rstrip("/"))
        with page.expect_response(backend + "/jobs/file") as rejected:
            page.evaluate("""url => {
                const form = document.createElement('form');
                form.action = url + '/jobs/file';
                form.method = 'POST';
                document.body.append(form);
                form.submit();
            }""", backend)
        assert rejected.value.status == 403
    assert not errors, errors
    print("Direct formats, one wake, preflights, native backup, history and isolation passed.")


def main(live):
    awake = Event()
    traffic = []

    def delayed(environ, start_response):
        path = environ["PATH_INFO"]
        if path.startswith("/jobs") or path == "/healthz":
            traffic.append((environ["REQUEST_METHOD"], path, environ.get("HTTP_ORIGIN"),
                            environ["QUERY_STRING"], environ.get("HTTP_SEC_FETCH_MODE")))
        if path == "/healthz":
            assert not environ.get("HTTP_REFERER") and not environ.get("HTTP_COOKIE")
            awake.wait(60)
        return app.app(environ, start_response)

    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory() as folder, make_server("127.0.0.1", 0, delayed, threaded=True) as server:
        backend = f"http://127.0.0.1:{server.server_port}"
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with (static_site(backend) as site, sync_playwright() as pw,
                  patch.dict(os.environ, STREAMVAULT_FRONTEND_ORIGIN=site.rstrip("/")),
                  patch.object(app, "DOWNLOAD_FOLDER", Path(folder)),
                  patch.object(app, "fetch_media", app.fetch_media if live else fixture)):
                browser = pw.chromium.launch(channel="chrome")
                try:
                    check(browser, site, backend, awake, traffic, live)
                    assert not list(Path(folder).iterdir())
                    if not live:
                        with static_site() as standalone:
                            check_features(browser, standalone)
                finally:
                    browser.close()
        finally:
            awake.set()
            server.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-backup", action="store_true")
    main(parser.parse_args().live_backup)
