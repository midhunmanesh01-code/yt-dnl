"""Fail deployment early when yt-dlp cannot use the installed media tools."""
import subprocess
from importlib.metadata import version
from pathlib import Path

import yt_dlp
import yt_dlp_ejs

from .media import options


def main():
    for tool in ("ffmpeg", "ffprobe"):
        result = subprocess.run([tool, "-version"], capture_output=True, text=True,
                                check=True, timeout=15)
        print(result.stdout.splitlines()[0])

    with yt_dlp.YoutubeDL(options(Path.cwd(), "720p")) as ydl:
        runtime = ydl._js_runtimes.get("deno")
        if not runtime or not runtime.info or not runtime.info.supported:
            raise SystemExit("yt-dlp did not detect a supported Deno runtime")
        print(f"StreamVault runtime OK | yt-dlp {version('yt-dlp')} | "
              f"EJS {yt_dlp_ejs.version} | Deno {runtime.info.version}", flush=True)


if __name__ == "__main__":
    main()
