"""Opt-in public smoke test with Blender Foundation's Sintel trailer (CC BY 3.0)."""
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote

from backend.app import app


def probe(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,codec_name",
        "-of", "json", str(path),
    ]))["streams"]


if __name__ == "__main__":
    url = "https://www.youtube.com/watch?v=HOfdboHvshg"
    with TemporaryDirectory() as folder:
        for quality in ("480p", "720p", "1080p", "audio"):
            response = app.test_client().get("/download", query_string={"url": url, "quality": quality})
            with response:
                if response.status_code != 200:
                    from html import unescape
                    message = response.text.split("<p>")[1].split("</p>")[0]
                    raise SystemExit(f"{quality} HTTP {response.status_code} {unescape(message)}")
                path = Path(folder) / quality
                path.write_bytes(response.data)
                streams = probe(path)
                print(quality, path.stat().st_size, streams, flush=True)
                filename = unquote(response.headers["Content-Disposition"])
                assert any(s["codec_type"] == "audio" for s in streams)
                heights = [s["height"] for s in streams if s["codec_type"] == "video"]
                if quality == "audio":
                    assert not heights
                    assert "[audio]" in filename
                else:
                    assert len(heights) == 1 and 0 < heights[0] <= int(quality[:-1])
                    assert f"[{heights[0]}p].mp4" in filename
