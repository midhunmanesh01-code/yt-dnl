import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(shutil.which("node"), "Static build uses Node")
class StaticBuildTests(unittest.TestCase):
    def test_copy_only_publish_boundary(self):
        config = json.loads(Path("vercel.json").read_text(encoding="utf-8"))
        self.assertEqual(config["installCommand"], "")
        self.assertEqual(config["buildCommand"], "node build-frontend.mjs")
        files = {"index.html", "static/favicon.svg", "static/styles.css", "static/history.js",
                 "static/providers.js", "static/script.js", "static/video.js"}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree("frontend", root / "frontend")
            shutil.copy("build-frontend.mjs", root)
            for name in [".env", "app.py", "frontend/.env", "frontend/static/private.txt"]:
                (root / name).write_text("excluded")
            build = ["node", "build-frontend.mjs"]
            subprocess.run(build, cwd=root, check=True)
            out = root / config["outputDirectory"]
            self.assertEqual({p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}, files)
            for name in files:
                self.assertEqual((out / name).read_bytes(), Path("frontend", name).read_bytes())
            index = (out / "index.html").read_text(encoding="utf-8")
            for marker in ["{{", "{%", "url_for("]:
                self.assertNotIn(marker, index)
            (out / "static/.env").write_text("stale")
            result = subprocess.run(build, cwd=root, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
