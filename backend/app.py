import math
import os
from io import BytesIO
from time import monotonic
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from zipfile import ZIP_DEFLATED, ZipFile

from flask import Flask, render_template, request, send_file

if __package__:
    from . import demo
    from .jobs import Downloads
    from .media import QUALITIES, DownloadError, download as fetch_media, video_id
else:
    import demo
    from jobs import Downloads
    from media import QUALITIES, DownloadError, download as fetch_media, video_id

app = Flask(__name__)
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


@app.after_request
def include_retry_after(response):
    if response.status_code == 429:
        remaining = math.ceil(youtube_resume_at - monotonic())
        if remaining > 0:
            response.headers["Retry-After"] = str(remaining)
        response.cache_control.no_store = True
    return response


@app.route("/")
def home():
    return render_template("index.html")


@app.get("/companion.zip")
def companion_bundle():
    # Identical source files for every visitor. Never walk the project or pack user data.
    bundle = BytesIO()
    with ZipFile(bundle, "w", compression=ZIP_DEFLATED) as archive:
        for name in ("companion.py", "media.py", "media-requirements.txt",
                     "check_runtime.py", "COMPANION.md"):
            archive.write(Path(app.root_path) / name, name)
    bundle.seek(0)
    return send_file(bundle, download_name="StreamVault-companion.zip", as_attachment=True)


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
        if request.args or request.headers.get("Sec-Fetch-Site") == "cross-site":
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
        if identifier == demo.VIDEO:
            fetch = demo.trailer
        else:
            check_youtube_access()
            fetch = youtube_download
        token = jobs.start(fetch, identifier, data["quality"], DOWNLOAD_FOLDER)
        return {"token": token}, 202, headers
    except DownloadError as exc:
        if request.path == "/jobs/file":
            return render_template("error.html", message=str(exc)), exc.status, headers
        return {"state": "failed", "message": str(exc)}, exc.status, headers


@app.route("/download")
def download():
    job = None
    try:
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
            if os.name == "posix" and os.getenv("RENDER_SERVICE_NAME") == "streamvault-staging":
                # Cumulative service peak, including Deno and FFmpeg, when available.
                try:
                    peak = int(Path("/sys/fs/cgroup/memory.peak").read_text())
                    print(f"staging memory peak {peak / 1048576:.1f} MiB", flush=True)
                except (OSError, ValueError):
                    import resource
                    for label, who in (("worker", resource.RUSAGE_SELF), ("child", resource.RUSAGE_CHILDREN)):
                        print(f"staging {label} peak {resource.getrusage(who).ru_maxrss / 1024:.1f} MiB",
                              flush=True)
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
