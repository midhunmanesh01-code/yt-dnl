"""Serve the Vercel output and its headers without starting Flask."""
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread

RENDER = "https://streamvault-e2b4.onrender.com"


@contextmanager
def static_site(backend=RENDER):
    config = json.loads(Path("vercel.json").read_text())
    subprocess.run(["node", "build-frontend.mjs"], check=True)
    with TemporaryDirectory() as folder:
        shutil.copytree(config["outputDirectory"], folder, dirs_exist_ok=True)
        if backend != RENDER:
            index = Path(folder, "index.html")
            index.write_bytes(index.read_bytes().replace(RENDER.encode(), backend.encode()))

        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args):
                super().__init__(*args, directory=folder)

            def end_headers(self):
                for header in config["headers"][0]["headers"]:
                    self.send_header(header["key"], header["value"].replace(RENDER, backend))
                super().end_headers()

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                yield f"http://localhost:{server.server_port}/"
            finally:
                server.shutdown()


def block_render(page):
    requests = []

    def offline(route):
        requests.append((route.request.method, route.request.url))
        route.abort()

    page.route(RENDER + "/**", offline)
    return requests
