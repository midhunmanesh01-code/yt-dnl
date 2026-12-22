import os
import time
import unittest
from unittest.mock import patch

from backend import app

SITE = "https://streamvault-two.vercel.app"
HEADERS = {"Origin": SITE, "Sec-Fetch-Site": "cross-site"}


class OriginTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, STREAMVAULT_FRONTEND_ORIGIN=SITE))
        self.client = app.app.test_client()

    def assert_cors(self, response, allowed=True):
        self.assertIn("Origin", response.vary)
        self.assertTrue(response.cache_control.no_store)
        self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), SITE if allowed else None)
        self.assertNotIn("Access-Control-Allow-Credentials", response.headers)

    def test_health_and_preflights(self):
        response = self.client.get("/healthz", headers=HEADERS)
        self.assertEqual((response.status_code, response.data), (204, b""))
        self.assert_cors(response)
        for path, method in (("/healthz", "GET"), ("/jobs", "POST"), ("/jobs/status", "POST")):
            headers = {**HEADERS, "Access-Control-Request-Method": method}
            if method == "POST":
                headers["Access-Control-Request-Headers"] = "Content-Type"
            response = self.client.options(path, headers=headers)
            self.assertEqual(response.status_code, 204)
            self.assert_cors(response)
            self.assertEqual(response.headers["Access-Control-Allow-Methods"], method)
            for field in ("Access-Control-Request-Method", "Access-Control-Request-Headers"):
                self.assertIn(field, response.vary)
            for invalid in ({"Access-Control-Request-Method": "PUT"},
                            {"Access-Control-Request-Headers": "content-type, authorization"},
                            {"Origin": SITE + ".example.com"}):
                response = self.client.options(path, headers={**headers, **invalid})
                self.assertEqual(response.status_code, 403)
                self.assert_cors(response, False)
        for path in ("/jobs/file", "/jobs?extra=1"):
            response = self.client.options(path, headers=headers)
            self.assertEqual(response.status_code, 403)
            self.assert_cors(response, False)

    def test_approved_requests_still_validate_payload_and_cooldown(self):
        data = {"url": "https://youtu.be/abcdefghijk", "quality": "720p"}
        for url, payload in (("/jobs?extra=x", data), ("/jobs", {**data, "extra": "x"}),
                             ("/jobs/status", {})):
            response = self.client.post(url, json=payload, headers=HEADERS)
            self.assertEqual(response.status_code, 400)
            self.assert_cors(response)
        with patch.object(app, "youtube_resume_at", time.monotonic() + 60):
            response = self.client.post("/jobs", json=data, headers=HEADERS)
            self.assertEqual(response.status_code, 429)
            self.assert_cors(response)
        self.assertEqual(self.client.get("/download", headers=HEADERS).status_code, 403)
        for path in ("/", "/storage", "/download"):
            self.assertNotIn("Access-Control-Allow-Origin", self.client.get(path, headers=HEADERS).headers)

    def test_disabled_and_invalid_configuration(self):
        for value in ("", "*", "null", SITE + "/", SITE + ",https://example.org",
                      "https://*.vercel.app", "http://example.org"):
            with patch.dict(os.environ, STREAMVAULT_FRONTEND_ORIGIN=value):
                response = self.client.get("/healthz", headers={**HEADERS, "Origin": value or SITE})
                self.assertEqual(response.status_code, 403)
                self.assert_cors(response, False)

    @patch.object(app.jobs, "lookup")
    def test_native_forms_checked_before_claim(self, lookup):
        for origin in ("null", SITE + "/", SITE + ".example.org", SITE + ":444",
                       "https://other.vercel.app", "https://localhost"):
            response = self.client.post("/jobs/file", data={"token": "test"},
                                        headers={"Origin": origin})
            self.assertEqual(response.status_code, 403)
            self.assert_cors(response, False)
        for headers in ({"Sec-Fetch-Site": "cross-site"}, {**HEADERS, "Sec-Fetch-Mode": "cors"}):
            self.assertIn(self.client.post("/jobs/file", data={"token": "test"},
                                           headers=headers).status_code, (400, 403))
        response = self.client.post("/jobs/file", data={"token": ["one", "two"]}, headers=HEADERS)
        self.assertEqual(response.status_code, 400)
        self.assert_cors(response, False)
        lookup.assert_not_called()
        lookup.side_effect = app.DownloadError("Expired", 410)
        response = self.client.post("/jobs/file", data={"token": "test"}, headers=HEADERS)
        self.assertEqual(response.status_code, 410)
        self.assert_cors(response, False)
        lookup.assert_called_once_with("test", claim=True)
