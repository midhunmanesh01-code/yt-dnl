"""Short-lived downloads for StreamVault's single Flask worker."""
from dataclasses import dataclass
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from threading import Lock, Thread, Timer
import time

if __package__:
    from .media import DownloadError
else:
    from media import DownloadError


@dataclass
class Job:
    state: str = "preparing"
    message: str = "Checking available formats…"
    status: int = 200
    folder: TemporaryDirectory | None = None
    path: Path | None = None
    name: str = ""
    size_bytes: int | None = None
    expires: float = 0
    timer: Timer | None = None


class Downloads:
    def __init__(self, extraction, lifetime=300):
        self.extraction = extraction
        self.lifetime = lifetime
        self.lock = Lock()
        self.jobs = {}

    def start(self, fetch, identifier, quality, root):
        token = secrets.token_urlsafe(32)
        job = Job()
        with self.lock:
            if (len(self.jobs) >= 32 or sum(j.state == "ready" for j in self.jobs.values()) >= 2
                    or not self.extraction.acquire(blocking=False)):
                raise DownloadError("The server is busy. Please try again shortly.", 503)
            self.jobs[token] = job
            try:
                Thread(target=self._run, args=(token, job, fetch, identifier, quality, root),
                       daemon=True).start()
            except RuntimeError:
                self.jobs.pop(token)
                self.extraction.release()
                raise DownloadError("The server is busy. Please try again shortly.", 503) from None
        return token

    def _run(self, token, job, fetch, identifier, quality, root):
        try:
            self._prepare(token, job, fetch, identifier, quality, root)
        finally:
            self.extraction.release()

    def _prepare(self, token, job, fetch, identifier, quality, root):
        folder = None
        started = time.monotonic()

        def progress(event):
            if time.monotonic() - started > 900:
                raise DownloadError("Download timed out. Choose a shorter video.", 504)
            size = event.get("downloaded_bytes") or 0
            if size > 512 * 1024 * 1024:
                raise DownloadError("This track exceeds the 512 MiB download limit.", 413)
            with self.lock:
                if event.get("status") == "downloading":
                    job.message = f"Downloading track… {size / 1048576:.1f} MiB received."
                elif event.get("status") == "finished":
                    job.message = "Processing media…"

        try:
            folder = TemporaryDirectory(dir=root)
            path, name = fetch(identifier, quality, Path(folder.name), progress=progress)
        except DownloadError as exc:
            status, message = exc.status, str(exc)
        except OSError:
            status, message = 507, "Temporary storage is unavailable. Try again later."
        except Exception:
            status, message = 502, "Could not prepare the file. Please try again later."
        else:
            status, message = 200, "Your file is ready."
            job.folder, job.path, job.name = folder, path, name
            try:
                job.size_bytes = path.stat().st_size
            except OSError:
                pass  # Optional metadata must never prevent collection.
        if folder and not job.folder:
            try:
                folder.cleanup()
            except OSError:
                status, message = 507, "Temporary storage is unavailable. Try again later."

        with self.lock:
            job.status, job.message = status, message
            job.state = "ready" if status == 200 else "failed"
            job.expires = time.monotonic() + self.lifetime
            job.timer = Timer(self.lifetime, self.expire, (token,))
            job.timer.daemon = True
            job.timer.start()

    def expire(self, token):
        with self.lock:
            job = self.jobs.pop(token, None)
        if job and job.folder:
            job.folder.cleanup()

    def lookup(self, token, *, claim=False):
        with self.lock:
            job = self.jobs.get(token)
            if not job or (job.expires and time.monotonic() >= job.expires):
                raise DownloadError("This download has expired. Start a new download.", 410)
            if claim:
                if job.state != "ready":
                    raise DownloadError("The file is not ready.", 409)
                job.timer.cancel()
                return self.jobs.pop(token)
            result = {"state": job.state, "message": job.message}
            if job.state == "ready" and job.size_bytes:
                result["sizeBytes"] = job.size_bytes
            return result, job.status
