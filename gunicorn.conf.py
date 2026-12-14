"""Temporary, time-limited probe for the existing free staging worker only."""
import os
from pathlib import Path
from threading import Thread
import time


def post_worker_init(worker):
    if (os.environ.get("RENDER_SERVICE_NAME") != "streamvault-staging"
            or os.environ.get("RENDER_GIT_BRANCH") != "feature/user-authentication"
            or time.time() >= 1797264467):
        return
    try:
        Path("/tmp/streamvault-benchmark-1797264467").touch(exist_ok=False)
    except FileExistsError:
        return

    def measure():
        from backend.app import extraction
        from tests.compare_downloads import compare
        with extraction:
            print("SV comparison begin", flush=True)
            try:
                compare()
            except Exception as error:
                print("SV comparison error", type(error).__name__, flush=True)
            finally:
                print("SV comparison end", flush=True)

    Thread(target=measure, daemon=True).start()
