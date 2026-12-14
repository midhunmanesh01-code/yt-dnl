from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
import os
import re

from flask import Flask, render_template, request, send_file
from werkzeug.exceptions import RequestedRangeNotSatisfiable
import yt_dlp
from yt_dlp.utils import sanitize_filename


app = Flask(__name__)
DOWNLOAD_FOLDER = Path("downloads").resolve()
DOWNLOAD_FOLDER.mkdir(exist_ok=True)
QUALITIES = ("480p", "720p", "1080p", "audio")


def youtube_url(value):
    """Pass only a validated video ID to the extractor, never a caller's host or parameters."""
    if not value or len(value) > 4096:
        return None
    try:
        url = urlsplit(value)
    except ValueError:
        return None
    if url.scheme not in ("http", "https"):
        return None
    host = url.netloc.lower()
    if host == "youtu.be":
        identifier = url.path.removeprefix("/").removesuffix("/")
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        if url.path == "/watch":
            ids = parse_qs(url.query, keep_blank_values=True).get("v", [])
            identifier = ids[0] if len(ids) == 1 else ""
        else:
            match = re.fullmatch(r"/(?:shorts|embed|live)/([a-zA-Z0-9_-]{11})/?", url.path)
            identifier = match[1] if match else ""
    else:
        return None
    if re.fullmatch(r"[a-zA-Z0-9_-]{11}", identifier):
        return "https://www.youtube.com/watch?v=" + identifier
    return None


class QuietLogger:
    # Do not forward yt-dlp URLs, headers or exception strings to application logs.
    throttled = False

    def debug(self, message):
        pass

    def warning(self, message):
        if "http error 429" in str(message).lower():
            self.throttled = True

    error = warning
    info = debug


def options(quality, folder):
    # Keep the production selector, fallback, headers, client and retries.
    ydl_opts = {
        'format': 'bestaudio' if quality == 'audio' else
            f'bestvideo[height<={quality[:-1]}]+bestaudio/best',
        'outtmpl': str(folder / 'media.%(ext)s'),
        'http_headers': {
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/120.0.0.0 Safari/537.36'
            ),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
        },
        'extractor_args': {
            'youtube': {
                'player_client': ['android']
            }
        },

        'geo_bypass': True,
        'noplaylist': True,
        'quiet': True,
        'no_warnings': True,
        'retries': 5,
        'extractor_retries': 5
    }
    if quality != "audio":
        ydl_opts["merge_output_format"] = "mp4"
    ydl_opts["logger"] = QuietLogger()
    return ydl_opts


def failure(message, status):
    return render_template("error.html", message=message), status, {"Cache-Control": "no-store"}


def download_failure(exc, logger):
    text = str(exc).lower()
    if logger.throttled or any(term in text for term in ("http error 429", "too many requests",
                                                        "not a bot", "verification", "captcha")):
        return failure("YouTube requested verification or limited requests from this server. Try later.", 429)
    if any(term in text for term in ("private video", "members-only", "sign in", "http error 403")):
        return failure("YouTube denied access. Check that the video is public and available.", 403)
    if "requested format" in text or "no video formats" in text:
        return failure("That format is unavailable. Try another quality or audio only.", 422)
    if "video unavailable" in text or "has been removed" in text:
        return failure("This video is unavailable. Check the link.", 404)
    if "timed out" in text or "timeout" in text:
        return failure("The connection to YouTube timed out. Try again later.", 504)
    if "no space left" in text or "disk full" in text:
        return failure("Temporary storage is full. Try again later.", 507)
    if "ffmpeg" in text or "postprocessing" in text:
        return failure("The server could not process the media. Try another format.", 502)
    return failure("The download could not be completed. Check the link and try later.", 502)


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/download")
def download():
    if request.method == "HEAD":
        return "", 405, {"Allow": "GET, OPTIONS"}
    if set(request.args) != {"url", "quality"} or any(
            len(request.args.getlist(key)) != 1 for key in request.args):
        return failure("Supply one video URL and one quality.", 400)
    url = youtube_url(request.args["url"])
    quality = request.args["quality"]
    if not url or quality not in QUALITIES:
        return failure("Choose a single YouTube video and a listed quality.", 400)

    job = None
    try:
        job = TemporaryDirectory(dir=DOWNLOAD_FOLDER)
        folder = Path(job.name)
        opts = options(quality, folder)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                predicted = Path(ydl.prepare_filename(info))
        except Exception as exc:
            return download_failure(exc, opts["logger"])

        # Post-processing can change the extension after filename prediction.
        candidates = [Path(item["filepath"]) for item in info.get("requested_downloads") or []
                      if item.get("filepath")]
        candidates.extend((predicted, folder / "media.mp4", folder / "media.webm"))
        path = next((p for p in candidates if p.resolve().parent == folder.resolve()
                     and p.is_file() and p.stat().st_size), None)
        if not path:
            return failure("The media file is incomplete. Try another format.", 502)
        title = sanitize_filename(info.get("title") or "video", restricted=False)
        title = title.encode("utf-8")[:220].decode("utf-8", "ignore") or "video"
        response = send_file(path, as_attachment=True, download_name=title + path.suffix)
        response.cache_control.no_store = True
        # Close the stream before deleting it, including on a client disconnect.
        response.direct_passthrough = False
        response.call_on_close(job.cleanup)
        job = None
        return response
    except RequestedRangeNotSatisfiable:
        raise
    except OSError:
        return failure("Temporary storage is unavailable. Try again later.", 507)
    except Exception:
        return failure("Unable to prepare this file. Try another format.", 502)
    finally:
        if job is not None:
            job.cleanup()


@app.route("/storage")
def storage():
    total = 0
    for root, _, files in os.walk(DOWNLOAD_FOLDER):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except FileNotFoundError:
                pass  # Another response just finished.
    return f"{total / 1024 / 1024:.2f} MB"


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
