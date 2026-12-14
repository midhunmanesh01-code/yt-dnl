"""Opt-in, sequential benchmark of the CC BY 3.0 Blender Foundation film Big Buck Bunny.

Run from the project root with python -m tests.compare_downloads.
Test-only dependencies: pytubefix==11.4.0 and psutil==7.2.2.
No credentials, client switching on rejection, or automatic resubmissions.
"""
import contextlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

VIDEO = "YE7VzlLtp-4"
URL = "https://www.youtube.com/watch?v=" + VIDEO
ENGINES = ("pytubefix", "yt-dlp")
HEIGHTS = (480, 720, 1080)


class StopTest(Exception):
    pass


def with_pytubefix(root, height):
    from pytubefix import YouTube

    yt = YouTube(URL, use_oauth=False, allow_oauth_cache=False)
    yt.fallback_clients = []
    streams = yt.streams
    videos = list(streams.filter(res=f"{height}p", only_video=True))
    audios = list(streams.filter(only_audio=True))
    if not videos or not audios:
        raise StopTest("format")
    tracks = []
    for name, candidates in (("picture", videos), ("sound", audios)):
        stream = max(candidates, key=lambda s: (s.is_default_audio_track, s.bitrate or 0))
        tracks.append(stream.download(output_path=str(root), filename=f"{name}.{stream.subtype}",
                                      timeout=25, max_retries=0))
    out = root / "result.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", tracks[0], "-i", tracks[1],
                    "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", str(out)],
                   check=True, timeout=60)
    return out


def with_ytdlp(root, height):
    from backend import media
    import yt_dlp

    class Monitor(media.QuietLogger):
        def warning(self, message):
            super().warning(message)
            if self.signals & {"http error 429", "not a bot", "http error 403"}:
                raise StopTest("upstream " + ",".join(sorted(self.signals)))

    opts = media.options(root, f"{height}p")
    opts.update(logger=Monitor(), retries=0, fragment_retries=0, match_filter=media.reject_live,
                format=f"bestvideo[height={height}]+bestaudio")
    with yt_dlp.YoutubeDL(opts) as downloader:
        result = downloader.extract_info(URL, download=True)
    return Path(result["requested_downloads"][0]["filepath"])


def run_worker(engine, height, folder):
    import socket
    socket.setdefaulttimeout(25)
    start = time.monotonic()
    try:
        method = with_ytdlp if engine == "yt-dlp" else with_pytubefix
        path = method(folder, height)
        elapsed = time.monotonic() - start
        if path.parent.resolve() != folder.resolve():
            raise StopTest("invalid output")
        path.rename(folder / "verified.mp4")
        return {"status": "saved", "seconds": round(elapsed, 2)}
    except StopTest as exc:
        status = str(exc)
    except Exception as exc:
        msg = str(exc).lower()
        status = type(exc).__name__
        if getattr(exc, "code", None) in (401, 403, 429):
            status += f" HTTP {exc.code}"
        for key in ("http error 429", "http error 403", "http error 400", "not a bot",
                    "sign in", "verification", "requested format", "timed out", "player response",
                    "certificate", "blocked", "unavailable"):
            if key in msg:
                status += " " + key
                break
    return {"status": status, "seconds": round(time.monotonic() - start, 2)}


def trial(engine, height):
    import psutil
    with TemporaryDirectory(prefix="streamvault-test-") as folder:
        root = Path(folder)
        child = subprocess.Popen([sys.executable, "-m", "tests.compare_downloads", "--worker",
                                  engine, str(height), folder], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        parent = psutil.Process(child.pid)
        peak = 0
        deadline = time.monotonic() + 180
        processes = [parent]
        while child.poll() is None:
            with contextlib.suppress(psutil.Error):
                processes = [parent, *parent.children(recursive=True)]
                used = 0
                for process in processes:
                    with contextlib.suppress(psutil.Error):
                        used += process.memory_info().rss
                peak = max(peak, used)
            if time.monotonic() > deadline:
                for process in reversed(processes):
                    with contextlib.suppress(psutil.Error):
                        process.kill()
                child.wait(timeout=10)
                break
            time.sleep(.05)
        record = root / "result.json"
        result = json.loads(record.read_text()) if record.exists() else {"status": "worker stopped"}
        result.update(engine=engine, height=height, peak_MiB=round(peak / 1048576, 1))
        if result["status"] == "saved":
            path = root / "verified.mp4"
            probe = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-show_entries",
                "stream=codec_type,codec_name,width,height,duration", "-of", "json", str(path)
            ], timeout=20))["streams"]
            video, = [s for s in probe if s["codec_type"] == "video"]
            audio, = [s for s in probe if s["codec_type"] == "audio"]
            valid = video["height"] == height and all(
                abs(float(s["duration"]) - 596.5) < 2 for s in [video, audio])
            size = path.stat().st_size
            result.update(status="ok" if valid else "mismatch", bytes=size,
                          MiBs=round(size / 1048576 / result["seconds"], 3),
                          resolution=f"{video['width']}x{video['height']}",
                          codecs=video["codec_name"] + "+" + audio["codec_name"])
    result["clean"] = not root.exists()
    return result


def compare(order=ENGINES):
    stopped = set()
    for i, height in enumerate(HEIGHTS):
        for engine in (order if i % 2 == 0 else order[::-1]):
            if engine in stopped:
                continue
            result = trial(engine, height)
            print("SV comparison", json.dumps(result, separators=(",", ":")), flush=True)
            status = result["status"].lower()
            if not result["clean"] or any(word in status for word in (
                "401", "403", "429", "not a bot", "botdetection", "captcha", "verification",
                "blocked", "login", "sign in", "ratelimit", "agerequired", "upstream"
            )):
                return
            if status != "ok":
                stopped.add(engine)
            time.sleep(8)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        engine, height, folder = sys.argv[2:]
        result = run_worker(engine, int(height), Path(folder))
        (Path(folder) / "result.json").write_text(json.dumps(result))
    else:
        compare()
