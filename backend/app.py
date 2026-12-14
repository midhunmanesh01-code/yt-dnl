import os
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from zipfile import ZipFile

from flask import Flask, render_template, request, send_file

if __package__:
    from .media import DownloadError, download as fetch_media, video_id
else:
    from media import DownloadError, download as fetch_media, video_id

app = Flask(__name__)
DOWNLOAD_FOLDER = Path("downloads").resolve()
DOWNLOAD_FOLDER.mkdir(exist_ok=True)
# Keep a thread free for health checks on a small single-worker Render instance.
extraction = Lock()


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/companion.zip")
def companion_bundle():
    # Never include the working tree, environment, logs or downloaded files.
    bundle = BytesIO()
    with ZipFile(bundle, "w") as archive:
        for name in ("companion.py", "media.py", "media-requirements.txt"):
            archive.write(Path(app.root_path) / name, name)
    bundle.seek(0)
    return send_file(bundle, download_name="StreamVault-companion.zip", as_attachment=True)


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
        if not extraction.acquire(blocking=False):
            raise DownloadError("Another video is being prepared. Please try again shortly.", 503)
        try:
            job = TemporaryDirectory(dir=DOWNLOAD_FOLDER)
            path, name = fetch_media(identifier, quality, Path(job.name))
        finally:
            extraction.release()
        response = send_file(path, as_attachment=True, download_name=name,
                             conditional=False, etag=False)
        response.cache_control.no_store = True
        # Werkzeug closes the file wrapper before invoking close callbacks.
        response.direct_passthrough = False
        response.call_on_close(job.cleanup)
        return response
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
