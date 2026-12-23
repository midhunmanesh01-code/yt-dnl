"""Opt-in Chrome timing on real Blender Foundation films, without conversion."""
import argparse
import json
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from tests.static_site import static_site

CASES = ("https://www.youtube.com/watch?v=YE7VzlLtp-4",
         "https://youtu.be/HOfdboHvshg",
         "https://m.youtube.com/watch?v=YE7VzlLtp-4")

# Count the first animation frame with a decoded, visible image, including fade-in.
MEASURE = """url => new Promise(resolve => {
    const input = document.querySelector('#url-input');
    const card = document.querySelector('#preview');
    const title = document.querySelector('#video-title');
    const result = {};
    input.value = url;
    const start = performance.now();
    input.dispatchEvent(new Event('input', {bubbles:true}));
    function sample() {
        const ms = Math.round(performance.now() - start);
        const img = card.querySelector('img.loaded');
        if (img && img.naturalWidth > 120 && Number(getComputedStyle(img).opacity) > 0) {
            result.imageMs ??= ms;
            result.rendition = img.src.split('/').pop();
        }
        if (card.classList.contains('ready')) {
            result.detailsMs ??= ms;
            result.title = title.textContent;
        }
        if (ms > 25000 || (result.detailsMs !== undefined &&
            (result.imageMs !== undefined || !card.querySelector('img')))) {
            resolve(result);
        } else requestAnimationFrame(sample);
    }
    requestAnimationFrame(sample);
})"""


def measure(browser, site, mobile, slow=False):
    page = browser.new_page(is_mobile=mobile, has_touch=mobile,
                            viewport=dict(width=390, height=844) if mobile else dict(width=1440, height=900))
    network, blocked = [], []

    def response(r):
        parsed = urlsplit(r.url)
        if parsed.hostname in ("save.brianrianrehan.com", "i.ytimg.com"):
            network.append([parsed.path.split("/")[-1], r.status,
                            r.headers.get("access-control-allow-origin")])

    page.on("response", response)
    page.on("requestfailed", lambda req: blocked.append([urlsplit(req.url).hostname, req.failure]))
    page.goto(site)
    page.locator(".splash").wait_for(state="hidden")
    if slow:
        session = page.context.new_cdp_session(page)
        session.send("Network.enable")
        session.send("Network.emulateNetworkConditions", dict(
            offline=False, latency=350, downloadThroughput=100000, uploadThroughput=50000))
    for index, url in enumerate(CASES[:1] if slow else CASES):
        network.clear()
        blocked.clear()
        result = page.evaluate(MEASURE, url)
        print(json.dumps(dict(mobile=mobile, slow=slow, case=index, **result, network=network, failed=blocked)),
              flush=True)
        if any(row[1] == 429 for row in network):
            raise RuntimeError("Provider cooldown")
    page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slow", action="store_true", help="Throttle a real mobile preview")
    args = parser.parse_args()
    # Keep Render out of the timing run. No routing or mocking of CDN/provider requests.
    with static_site("http://127.0.0.1:1") as site, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        try:
            if not args.slow:
                measure(browser, site, False)
            measure(browser, site, True, args.slow)
        finally:
            browser.close()
