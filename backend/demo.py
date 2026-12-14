"""One disclosed project sample, served from the publisher's own files."""
import hashlib
import subprocess
from urllib.error import URLError
from urllib.request import urlopen

if __package__:
    from .media import DownloadError
else:
    from media import DownloadError

VIDEO = "HOfdboHvshg"
SOURCE = "https://download.blender.org/durian/trailer/sintel_trailer-{}.mp4"
FILES = {
    "480p": (4372373, "b670602fa00934ca27c4351bb0efe7ea7a07fae57284e44226025eeed7c51254"),
    "720p": (7608204, "cb0fe73fc0a7d543459996c0cdab730997e6eac1013d3ede18796f777cb7f273"),
    "1080p": (14621544, "34bbd52a4b89fdf63c8ace50b268da26653a59508288100cd3c23de276db7931"),
}


def trailer(identifier, quality, folder, *, progress):
    source = "480p" if quality == "audio" else quality
    if identifier != VIDEO or source not in FILES:
        raise DownloadError("Unknown demo format.", 400)
    size, digest = FILES[source]
    clip = folder / "trailer.mp4"
    checksum = hashlib.sha256()
    try:
        with urlopen(SOURCE.format(source), timeout=25) as stream, clip.open("wb") as out:
            while chunk := stream.read(65536):
                if out.tell() + len(chunk) > size:
                    raise DownloadError("The original trailer has changed. Try later.")
                out.write(chunk)
                checksum.update(chunk)
                progress({"status": "downloading", "downloaded_bytes": out.tell()})
    except (URLError, TimeoutError, ConnectionError):
        raise DownloadError("The Blender trailer is unavailable. Try later.") from None
    if checksum.hexdigest() != digest:
        raise DownloadError("Could not verify the original trailer. Try later.")
    progress({"status": "finished"})
    audio = quality == "audio"
    result = folder / ("sample.m4a" if audio else "sample.mp4")
    credit = ("Sintel trailer © Blender Foundation | www.sintel.org | "
              "https://creativecommons.org/licenses/by/3.0/ | "
              + ("Audio extracted" if audio else "Remuxed") + " by StreamVault")
    try:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(clip),
                        "-map", "0:a:0" if audio else "0", "-c", "copy",
                        "-metadata", "comment=" + credit, str(result)],
                       check=True, timeout=30, stderr=subprocess.DEVNULL)
    except (subprocess.SubprocessError, FileNotFoundError):
        raise DownloadError("Could not prepare the trailer. Try later.") from None
    clip.unlink()
    return result, f"Sintel Trailer - Blender Foundation [{quality}]{result.suffix}"
