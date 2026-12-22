import math
import os
import re
from time import monotonic
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from flask import Flask, render_template, request, send_file

if __package__:
    from .jobs import Downloads
    from .media import QUALITIES, DownloadError, download as fetch_media, video_id
else:
    from jobs import Downloads
    from media import QUALITIES, DownloadError, download as fetch_media, video_id

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
app = Flask(__name__, static_folder=str(FRONTEND / "static"), static_url_path="/static")
CORS_METHODS = {"/healthz": "GET", "/jobs": "POST", "/jobs/status": "POST"}
FILE_PATH = "/jobs/file"
app.config["MAX_CONTENT_LENGTH"] = 4096
DOWNLOAD_FOLDER = Path("downloads").resolve()
DOWNLOAD_FOLDER.mkdir(exist_ok=True)
# Keep a thread free for health checks on a small single-worker Render instance.
extraction = Lock()
jobs = Downloads(extraction)
youtube_resume_at = 0.0


def check_youtube_access():
    remaining = math.ceil(youtube_resume_at - monotonic())
    if remaining > 0:
        raise DownloadError(
            f"YouTube requested verification or limited this server. "
            f"Please wait at least {remaining} seconds before trying again.", 429)


def youtube_download(*args, **kwargs):
    # Both entry points hold the same extraction lock here. Do not queue a retry.
    global youtube_resume_at
    check_youtube_access()
    try:
        return fetch_media(*args, **kwargs)
    except DownloadError as exc:
        if exc.status == 429:
            youtube_resume_at = monotonic() + (exc.retry_after or 900)
        raise


def approved_origin():
    origin = os.getenv("STREAMVAULT_FRONTEND_ORIGIN", "")
    # One serialized HTTPS origin. Permit loopback HTTP for local browser tests.
    if re.fullmatch(r"(?:https://[a-z0-9.-]+|http://(?:localhost|127\.0\.0\.1))(?::[0-9]{1,5})?", origin):
        return origin
    return None


@app.before_request
def check_frontend():
    path = request.path
    if path not in CORS_METHODS and path != FILE_PATH:
        return
    origin = request.headers.get("Origin")
    approved = bool(origin and origin == approved_origin())
    site = request.headers.get("Sec-Fetch-Site")
    if request.method == "OPTIONS":
        method = CORS_METHODS.get(path)
        fields = request.headers.get("Access-Control-Request-Headers", "")
        requested = {key.strip().lower() for key in fields.split(",") if key.strip()}
        if (not approved or not method or request.args
                or request.headers.get("Access-Control-Request-Method") != method
                or requested - ({"content-type"} if method == "POST" else set())):
            return "", 403
        headers = {"Access-Control-Allow-Methods": method, "Access-Control-Max-Age": "600"}
        if requested:
            headers["Access-Control-Allow-Headers"] = "Content-Type"
        return "", 204, headers

    # A native form bypasses preflight. Check it before parsing or claiming a token.
    if approved:
        if path == FILE_PATH and request.headers.get("Sec-Fetch-Mode", "navigate") != "navigate":
            return "", 403
        return
    if site in ("same-site", "cross-site"):
        return "", 403 if origin else 400
    # The rollback page uses no-referrer, which can suppress a POST's Origin.
    if origin is not None and origin != request.host_url.rstrip("/"):
        if site != "same-origin" or origin not in ("null", "https://" + request.host):
            return "", 403


@app.after_request
def response_headers(response):
    if request.path in CORS_METHODS or request.path == FILE_PATH:
        response.vary.add("Origin")
        response.cache_control.no_store = True
        if request.method == "OPTIONS":
            response.vary.update(["Access-Control-Request-Method", "Access-Control-Request-Headers"])
        origin = approved_origin()
        if (request.path in CORS_METHODS and origin and request.headers.get("Origin") == origin
                and (request.method == CORS_METHODS[request.path]
                     or request.method == "OPTIONS" and response.status_code == 204)):
            response.headers["Access-Control-Allow-Origin"] = origin
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if response.mimetype == "text/html":
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
            "form-action 'self'; connect-src 'self' https://save.brianrianrehan.com; "
            "img-src 'self' https://i.ytimg.com; style-src 'self'; font-src 'self'"
        )
    if response.status_code == 429:
        remaining = math.ceil(youtube_resume_at - monotonic())
        if remaining > 0:
            response.headers["Retry-After"] = str(remaining)
        response.cache_control.no_store = True
    return response


@app.route("/")
def home():
    # Serve the same document with same-origin backup routes on Render.
    page = (FRONTEND / "index.html").read_text(encoding="utf-8")
    page = re.sub(r' data-backend="[^"]*"', "", page, count=1)
    if os.getenv("STREAMVAULT_PROVIDER") == "ytdlp":
        page = page.replace('data-provider="direct"', 'data-provider="ytdlp"', 1)
    return page, 200, {"Cache-Control": "no-cache"}


@app.get("/healthz")
def health():
    return "", 204


def attachment(path, name, folder):
    response = send_file(path, as_attachment=True, download_name=name,
                         conditional=False, etag=False)
    response.cache_control.no_store = True
    # Werkzeug closes the file wrapper before invoking close callbacks.
    response.direct_passthrough = False
    response.call_on_close(folder.cleanup)
    return response


@app.post("/jobs")
@app.post("/jobs/status")
@app.post("/jobs/file")
def background_download():
    headers = {"Cache-Control": "no-store"}
    try:
        if request.args:
            raise DownloadError("Invalid request.", 400)
        if request.path == "/jobs/file":
            if (request.mimetype != "application/x-www-form-urlencoded"
                    or set(request.form) != {"token"} or len(request.form.getlist("token")) != 1):
                raise DownloadError("Invalid download request.", 400)
            job = jobs.lookup(request.form["token"], claim=True)
            try:
                return attachment(job.path, job.name, job.folder)
            except Exception:
                job.folder.cleanup()
                raise DownloadError("The prepared file is unavailable.", 410) from None

        data = request.get_json(silent=True)
        fields = {"url", "quality"} if request.path == "/jobs" else {"token"}
        if (not isinstance(data, dict) or set(data) != fields
                or not all(isinstance(value, str) for value in data.values())):
            raise DownloadError("Invalid download request.", 400)
        if request.path == "/jobs/status":
            result, status = jobs.lookup(data["token"])
            return result, status, headers
        identifier = video_id(data["url"])
        if data["quality"] not in QUALITIES:
            raise DownloadError("Choose one of the listed formats.", 400)
        check_youtube_access()
        token = jobs.start(youtube_download, identifier, data["quality"], DOWNLOAD_FOLDER)
        return {"token": token}, 202, headers
    except DownloadError as exc:
        if request.path == "/jobs/file":
            return render_template("error.html", message=str(exc)), exc.status, headers
        return {"state": "failed", "message": str(exc)}, exc.status, headers


@app.route("/download")
def download():
    job = None
    try:
        if request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
            raise DownloadError("Start your download on StreamVault.", 403)
        if request.method == "HEAD":
            return "", 405, {"Allow": "GET, OPTIONS"}
        if set(request.args) != {"url", "quality"} or any(
                len(request.args.getlist(key)) != 1 for key in request.args):
            raise DownloadError("Only the video URL and quality are accepted.", 400)
        identifier = video_id(request.args.get("url"))
        quality = request.args.get("quality")
        if quality not in QUALITIES:
            raise DownloadError("Choose one of the listed formats.", 400)
        check_youtube_access()
        if not extraction.acquire(blocking=False):
            raise DownloadError("Another video is being prepared. Please try again shortly.", 503)
        try:
            job = TemporaryDirectory(dir=DOWNLOAD_FOLDER)
            path, name = youtube_download(identifier, quality, Path(job.name))
        finally:
            extraction.release()
        return attachment(path, name, job)
    except DownloadError as exc:
        message, status = str(exc), exc.status
    except OSError:
        message, status = "Temporary storage is unavailable. Try again later.", 507
    except Exception:
        message, status = "Download failed. Try again later.", 500
    if job:
        job.cleanup()
    return render_template("error.html", message=message), status


@app.route("/storage")
def storage():
    total = 0
    for root, _, files in os.walk(DOWNLOAD_FOLDER):
        for file in files:
            try:
                total += (Path(root) / file).stat().st_size
            except FileNotFoundError:
                continue  # A concurrent download finished.
    return f"{total / 1024 / 1024:.2f} MB"


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
