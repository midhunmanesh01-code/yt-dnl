"""Single-video downloads shared by Flask and the local companion."""
from email.utils import parsedate_to_datetime
import math
import os
import re
import shutil
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import yt_dlp
from deno import find_deno_bin
from yt_dlp.networking.exceptions import HTTPError
from yt_dlp.utils import sanitize_filename

QUALITIES = ("480p", "720p", "1080p", "audio", "mp3")
VIDEO_ID = re.compile(r"[a-zA-Z0-9_-]{11}")
YOUTUBE = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}


class DownloadError(Exception):
    """Only fixed, user-facing messages may cross the downloader boundary."""

    def __init__(self, message, status=502, *, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def retry_delay(value):
    """Parse either form of HTTP Retry-After without exposing response headers."""
    if not value:
        return None
    try:
        value = value.strip()
        if value.isascii() and value.isdecimal():
            seconds = int(value)
        else:
            seconds = math.ceil(parsedate_to_datetime(value).timestamp() - time.time())
        return seconds if 0 < seconds <= 2**53 else None
    except (ValueError, TypeError, OverflowError, OSError):
        return None


class StreamVaultYoutubeDL(yt_dlp.YoutubeDL):
    """Stop network activity on the first 429, including inside a single extraction."""
    throttled = False
    retry_after = None

    def urlopen(self, req):
        if not self.throttled:
            try:
                return super().urlopen(req)
            except HTTPError as exc:
                if exc.status != 429:
                    raise
                self.throttled = True
                self.retry_after = retry_delay(exc.response.headers.get("Retry-After"))
                exc.close()
        error = failure("HTTP Error 429", local=bool(self.params.get("cookiesfrombrowser")))
        error.retry_after = self.retry_after
        raise error from None


def video_id(url):
    if not isinstance(url, str) or len(url) > 4096:
        raise DownloadError("Enter a link to a single YouTube video.", 400)
    try:
        parsed = urlsplit(url)
        host = parsed.netloc.lower()
        if parsed.scheme in ("https", "http"):
            if host in YOUTUBE and parsed.path == "/watch":
                ids = parse_qs(parsed.query, keep_blank_values=True).get("v", [])
                if len(ids) == 1 and VIDEO_ID.fullmatch(ids[0]):
                    return ids[0]
            elif host in YOUTUBE or host == "youtu.be":
                prefix = "/" if host == "youtu.be" else "/(?:shorts|embed|live)/"
                match = re.fullmatch(prefix + r"([\w-]{11})/?", parsed.path, re.ASCII)
                if match:
                    return match[1]
    except ValueError:
        pass
    raise DownloadError("Enter a link to a single YouTube video.", 400)


def failure(error, local=False):
    message = str(error).lower()

    def mentions(*terms):
        return any(term in message for term in terms)

    if mentions("not a bot", "not a robot", "captcha", "verify your", "verification",
                "unusual traffic", "confirm your identity", "too many requests", "http error 429",
                "confirm you’re human", "confirm you're human"):
        if not local:
            return DownloadError(
                "YouTube requested verification or rate-limited the StreamVault server. "
                "Please try later. Signing in on this page cannot resolve this check.", 429)
        return DownloadError(
            "YouTube requested verification or limited requests. Open YouTube in your browser, "
            "complete any checks and try again later.", 429)
    if local and mentions("no longer valid", "session expired", "session has expired",
                          "cookies expired", "rotated"):
        return DownloadError(
            "Your YouTube session expired. Sign in again in the selected browser profile.", 401)
    if mentions("all player responses are invalid", "ip is likely being blocked", "ip address is blocked"):
        return DownloadError(
            "YouTube rejected playback from this network. Check playback on your own device.", 403)
    if mentions("private video", "members-only", "members only", "join this channel"):
        if local:
            return DownloadError(
                "This profile lacks access. Check that you can play the video in the selected profile.", 403)
        return DownloadError(
            "This video is restricted. Choose a publicly available video.", 403)
    if mentions("sign in", "login required", "log in", "authentication required", "http error 401"):
        if local:
            return DownloadError(
                "YouTube did not accept this session. Sign in again and check the selected profile.", 401)
        return DownloadError("This video requires sign-in. Choose a publicly available video.", 401)
    if mentions("requested format", "no video formats", "no suitable formats", "no formats"):
        return DownloadError(
            "No matching stream is available. Choose another quality or try audio only.", 422)
    if mentions("no space left", "disk full", "not enough space"):
        return DownloadError("There is insufficient storage for this download.", 507)
    if mentions("ffmpeg", "ffprobe", "postprocessing"):
        return DownloadError("Media processing failed. Check that FFmpeg and ffprobe are installed.")
    if mentions("video unavailable", "video is unavailable", "has been removed", "not available in"):
        return DownloadError("This video is unavailable. Check the link and playback on YouTube.", 404)
    if mentions("timed out", "timeout"):
        return DownloadError("The connection timed out. Check your connection and try again later.", 504)
    if mentions("http error 403"):
        return DownloadError("YouTube denied this request. Check playback and try again later.", 403)
    if mentions("not available on this app", "not available on this client", "player response"):
        return DownloadError("YouTube did not provide a playable stream to this client.", 502)
    if mentions("certificate verify", "unable to download", "network is unreachable",
                "name resolution", "connection reset", "connection refused"):
        return DownloadError("The downloader could not connect to YouTube. Try again later.", 502)
    return DownloadError("Download failed. Check playback on YouTube and try again later.")


class QuietLogger:
    # Upstream messages may contain sensitive data. Never forward them.
    def debug(self, message):
        pass

    info = error = debug

    def __init__(self, local=False):
        self.local = local
        self.signals = set()

    def warning(self, message):
        text = str(message).lower()
        if "account cookies are no longer valid" in text:
            raise failure(message, local=True)
        if self.local:
            error = failure(text, local=True)
            if error.status == 429:
                raise error
        self.classify(text)

    def classify(self, text):
        self.signals.update(term for term in (
            "sign in", "not a bot", "http error 429", "http error 403", "http error 400",
            "signature solving failed", "challenge solving failed", "no supported javascript",
            "unable to download", "timed out", "player response", "po token", "no title",
            "ssl", "certificate", "connection reset", "not available", "blocked", "sabr",
            "only images", "no formats", "no video", "incomplete data", "no such file",
            "permission denied", "connection aborted", "network is unreachable", "name resolution",
        ) if term in text)


def options(directory, quality, *, local=False):
    if quality not in QUALITIES:
        raise DownloadError("Select 480p, 720p, 1080p or audio only.", 400)
    try:
        deno = find_deno_bin()
    except FileNotFoundError:
        raise DownloadError("Deno is missing. Reinstall the StreamVault requirements.") from None
    opts = {
        "js_runtimes": {"deno": {"path": deno}},
        "outtmpl": str(directory / "media.%(ext)s"),
        "noplaylist": True,
        "cachedir": False,
        "quiet": True,
        "noprogress": True,
        "logger": QuietLogger(local),
        "match_filter": reject_live,
        "retries": 2,
        "fragment_retries": 2,
        "extractor_retries": 0,
        "skip_unavailable_fragments": False,
        "socket_timeout": 25,
        "format": "bestaudio",
    }
    if quality == "mp3":
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            raise DownloadError("MP3 conversion requires FFmpeg and ffprobe.", 422)
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                                   "preferredquality": "192"}]
    elif quality != "audio":
        limit = f"[height<={quality[:-1]}]"
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            # A single progressive MP4 still works without a local merger.
            opts["format"] = f"best{limit}[ext=mp4]"
            return opts
        opts.update({
            "format": f"bestvideo*{limit}+bestaudio/best{limit}",
            "merge_output_format": "mp4",
            "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}],
        })
    return opts


def reject_live(info, *, incomplete=False):
    # A live stream can hold the only extraction slot and fill temporary storage.
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise DownloadError("Wait for the live stream to finish and become available as a video.", 422)


def download(identifier, quality, directory, browser=None, *, progress=None):
    if not VIDEO_ID.fullmatch(identifier):
        raise DownloadError("Invalid YouTube video ID.", 400)
    opts = options(directory, quality, local=bool(browser))
    if browser:
        opts["cookiesfrombrowser"] = browser
    if progress:
        opts["progress_hooks"] = [progress]
        opts["max_filesize"] = 512 * 1024 * 1024
    ydl = None
    try:
        with StreamVaultYoutubeDL(opts) as ydl:
            if browser:
                try:
                    signed_in = ydl.get_info_extractor("Youtube").is_authenticated
                except Exception:
                    raise DownloadError(
                        "Cannot open that browser profile. Check the folder name, close the "
                        "browser or try a dedicated Firefox profile.", 401) from None
                if not signed_in:
                    raise DownloadError(
                        "No active YouTube session found. Sign in to YouTube in that profile "
                        "and check that your browser supports local access.", 401)
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={identifier}", download=True)
        result = info["requested_downloads"][0]
        path = Path(result["filepath"])
        if path.parent.resolve() != directory.resolve() or not path.is_file() or not path.stat().st_size:
            raise DownloadError("The media file is incomplete. Try another format.")
        title = sanitize_filename(info.get("title") or identifier, restricted=False)[:100]
        title = title.encode("utf-8")[:220].decode("utf-8", "ignore")
        label = quality if quality in ("audio", "mp3") else f"{result['height']}p"
        return path, f"{title} [{label}]{path.suffix}"
    except DownloadError:
        raise
    except Exception as exc:
        # A failed transfer can leave an unread response on the wrapped HTTP error.
        for cause in (exc, exc.__context__):
            if isinstance(cause, HTTPError):
                cause.close()
        logger = opts["logger"]
        if not browser and os.getenv("RENDER_SERVICE_NAME") == "streamvault-staging":
            logger.classify(str(exc).lower())
            # Fixed categories only. Do not log inputs, headers, URLs or exception text.
            print("staging extraction failure", type(exc).__name__, sorted(logger.signals), flush=True)
        error = failure(exc, local=bool(browser))
        # yt-dlp can wrap upstream throttling as a generic player-response failure.
        # Only interpret warnings after the job fails, never abort a usable stream.
        if ydl is not None and ydl.throttled is True:
            error = failure("HTTP Error 429", local=bool(browser))
            error.retry_after = ydl.retry_after
        elif error.status == 502:
            if logger.signals.intersection({"http error 429", "not a bot"}):
                error = failure("HTTP Error 429", local=bool(browser))
            elif "http error 403" in logger.signals:
                error = failure("HTTP Error 403")
        if error.status == 422 and quality not in ("audio", "mp3") and "merge_output_format" not in opts:
            raise DownloadError(
                "No combined MP4 is available. Install FFmpeg and ffprobe for separate streams "
                "or choose audio only.", 422) from None
        raise error from None
