"""Fail deployment early when yt-dlp cannot use the installed media tools."""
import subprocess
from importlib.metadata import version
from pathlib import Path

import yt_dlp
import yt_dlp_ejs

if __package__:
    from .media import options
else:
    from media import options


def main():
    for tool in ("ffmpeg", "ffprobe"):
        try:
            result = subprocess.run([tool, "-version"], capture_output=True, text=True,
                                    check=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            raise SystemExit(f"Install {tool} on PATH and run the check again.") from None
        print(result.stdout.splitlines()[0])

    opts = options(Path.cwd(), "720p")
    with yt_dlp.YoutubeDL(opts) as ydl:
        runtime = ydl._js_runtimes.get("deno")
        if not runtime or not runtime.info or not runtime.info.supported:
            raise SystemExit("yt-dlp did not detect a supported Deno runtime")
        try:
            result = subprocess.run([opts["js_runtimes"]["deno"]["path"], "run", "--no-config",
                                     "--no-prompt", "-"], input="console.log(Deno.version.deno)",
                                    capture_output=True, text=True, check=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            raise SystemExit("Deno could not execute JavaScript. Check your installation.") from None
        if result.stdout.strip() != runtime.info.version:
            raise SystemExit("Deno version does not match the runtime detected by yt-dlp.")
        print(f"StreamVault runtime OK | yt-dlp {version('yt-dlp')} | "
              f"EJS {yt_dlp_ejs.version} | Deno {runtime.info.version}", flush=True)


if __name__ == "__main__":
    main()
