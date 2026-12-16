"""Opt-in integration check with disposable Firefox profiles and generated local media."""
import io
import shutil
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend import companion
from tests.test_media import TransferFixture, URL, YoutubeIE


class FirefoxTransfer(TransferFixture):
    def test_disposable_profile(self):
        firefox = shutil.which("firefox") or r"C:\Program Files\Mozilla Firefox\firefox.exe"
        if not Path(firefox).is_file():
            self.skipTest("Firefox is required for the browser integration test")
        profiles = Path(self.enterContext(TemporaryDirectory()))
        # Restrict yt-dlp's search to these disposable profiles, even on test failure.
        self.enterContext(patch("yt_dlp.cookies._firefox_browser_dirs", return_value=[str(profiles)]))
        for name, page in (("test-profile", "/test-session"), ("different-profile", "/signed-out")):
            profile = profiles / name
            profile.mkdir()
            subprocess.run([firefox, "-no-remote", "-profile", str(profile), "-headless",
                            "-screenshot", str(profiles / f"{name}.png"), YoutubeIE.root + page],
                           check=True, timeout=60, capture_output=True)

        protected = URL[:-1] + "P"
        self.check_protected_transfers(protected)
        # A second profile cannot inherit the first profile's local test authorization.
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors, \
                patch("builtins.input", side_effect=["firefox", "different-profile", "YES"]):
            self.assertEqual(companion.main([protected, "audio"]), 1)
        self.assertIn("No active YouTube session", errors.getvalue())
        self.assertFalse(list((self.home / "Downloads").iterdir()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
