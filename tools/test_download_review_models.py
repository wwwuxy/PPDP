#!/usr/bin/env python3
"""Exercise downloads against an actual local HTTP server; no model downloads."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

try:
    import download_review_models as downloader
except ModuleNotFoundError:
    downloader = None


class DownloadTests(unittest.TestCase):
    def setUp(self):
        local_network = patch.dict(
            os.environ, {"NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
        )
        local_network.start()
        self.addCleanup(local_network.stop)
        self.payload = bytes(range(256)) * 1024
        self.chunk_size = 65536
        self.ranges = []
        self.fail_starts = set()
        self.fail_once = set()
        self.ignore_range = False
        self.http_status = None
        self.metadata = None
        self.auth_headers = []
        self.temp = tempfile.TemporaryDirectory()
        self.output = Path(self.temp.name)
        state = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == "/health":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"ok")
                    return
                state.auth_headers.append(self.headers.get("Authorization"))
                if self.path.startswith("/api/"):
                    data = json.dumps(state.metadata).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if state.http_status:
                    self.send_response(state.http_status)
                    self.end_headers()
                    self.wfile.write(b"credential_or_signed_url_must_not_be_printed")
                    return
                value = self.headers.get("Range")
                if value:
                    start, end = map(int, value.removeprefix("bytes=").split("-"))
                    state.ranges.append((start, end))
                else:
                    start, end = 0, len(state.payload) - 1
                if start in state.fail_starts:
                    self.send_response(503)
                    self.end_headers()
                    return
                if state.ignore_range or value is None:
                    data = state.payload
                    self.send_response(200)
                else:
                    data = state.payload[start : end + 1]
                    self.send_response(206)
                    self.send_header(
                        "Content-Range", f"bytes {start}-{end}/{len(state.payload)}"
                    )
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if start in state.fail_once:
                    state.fail_once.remove(start)
                    self.wfile.write(data[: len(data) // 2])
                    self.close_connection = True
                else:
                    self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}"
        # Confirm the fixture is a running HTTP service even during the red phase.
        response = requests.get(self.endpoint + "/health", timeout=2)
        self.assertEqual(response.content, b"ok")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def download(self, **changes):
        self.assertIsNotNone(downloader, "Range downloader is not implemented")
        options = dict(
            repo="example/model",
            revision="a" * 40,
            filename="model.safetensors",
            size=len(self.payload),
            sha256=hashlib.sha256(self.payload).hexdigest(),
            output=self.output,
            workers=1,
            chunk_size=self.chunk_size,
            attempts=1,
            endpoint=self.endpoint,
        )
        options.update(changes)
        return downloader.download_file(**options)

    def test_download_uses_ranges_and_validates_before_publication(self):
        path = self.download(workers=2)
        self.assertEqual(path.read_bytes(), self.payload)
        self.assertEqual(
            sorted(self.ranges),
            [(start, start + self.chunk_size - 1)
             for start in range(0, len(self.payload), self.chunk_size)],
        )

    def test_resume_reuses_only_completed_chunks(self):
        self.fail_starts.add(self.chunk_size)
        with self.assertRaisesRegex(Exception, "HTTPError.*model.safetensors.*503"):
            self.download()
        self.assertFalse((self.output / "model.safetensors").exists())
        self.fail_starts.clear()
        self.ranges.clear()
        path = self.download()
        self.assertEqual(path.read_bytes(), self.payload)
        self.assertNotIn((0, self.chunk_size - 1), self.ranges)

    def test_hash_mismatch_does_not_replace_existing_file(self):
        destination = self.output / "model.safetensors"
        destination.write_bytes(b"previous verified artifact")
        with self.assertRaisesRegex(Exception, "HashMismatch.*model.safetensors"):
            self.download(sha256="0" * 64)
        self.assertEqual(destination.read_bytes(), b"previous verified artifact")

    def test_ignored_range_is_rejected(self):
        self.ignore_range = True
        with self.assertRaisesRegex(Exception, "RangeMismatch.*model.safetensors"):
            self.download()
        self.assertFalse((self.output / "model.safetensors").exists())

    def test_changed_revision_does_not_reuse_chunks(self):
        self.fail_starts.add(self.chunk_size)
        with self.assertRaises(Exception):
            self.download()
        self.fail_starts.clear()
        self.ranges.clear()
        self.download(revision="b" * 40)
        self.assertIn((0, self.chunk_size - 1), self.ranges)

    def test_truncated_chunk_is_retried_from_its_start(self):
        self.fail_once.add(0)
        path = self.download(attempts=2)
        self.assertEqual(path.read_bytes(), self.payload)
        self.assertEqual(self.ranges.count((0, self.chunk_size - 1)), 2)

    def test_gated_http_error_is_sanitized(self):
        self.http_status = 401
        with self.assertRaisesRegex(Exception, "HTTPError.*model.safetensors.*401") as error:
            self.download()
        self.assertNotIn("http", str(error.exception))
        self.assertNotIn("credential", str(error.exception))
        self.assertNotIn("signed_url", str(error.exception))

    def test_repository_download_uses_pinned_api_metadata_and_excludes_python(self):
        self.assertIsNotNone(downloader, "Repository downloader is not implemented")
        self.metadata = {
            "sha": "a" * 40,
            "siblings": [
                {"rfilename": "model.safetensors", "size": len(self.payload),
                 "lfs": {"sha256": hashlib.sha256(self.payload).hexdigest()}},
                {"rfilename": "untrusted.py", "size": 10},
            ],
        }
        paths = downloader.download_repository(
            "example/model", "a" * 40, self.output,
            workers=2, endpoint=self.endpoint, chunk_size=self.chunk_size,
        )
        self.assertEqual([p.name for p in paths], ["model.safetensors"])
        self.assertEqual(paths[0].read_bytes(), self.payload)
        self.assertFalse((self.output / "untrusted.py").exists())

    def test_non_lfs_json_is_checked_against_official_git_blob_id(self):
        self.assertIsNotNone(downloader)
        self.payload = b'{"model_type": "example"}\n'
        blob_id = hashlib.sha1(
            f"blob {len(self.payload)}\0".encode() + self.payload
        ).hexdigest()
        self.metadata = {"sha": "a" * 40, "siblings": [
            {"rfilename": "config.json", "size": len(self.payload), "blobId": blob_id}
        ]}
        paths = downloader.download_repository(
            "example/model", "a" * 40, self.output, endpoint=self.endpoint
        )
        self.assertEqual(paths[0].read_bytes(), self.payload)
        self.assertIsNone(self.auth_headers[0])

    def test_bad_git_blob_id_does_not_publish_json(self):
        self.assertIsNotNone(downloader)
        self.payload = b'{}\n'
        self.metadata = {"sha": "a" * 40, "siblings": [
            {"rfilename": "config.json", "size": len(self.payload), "blobId": "0" * 40}
        ]}
        with self.assertRaisesRegex(Exception, "HashMismatch.*config.json"):
            downloader.download_repository(
                "example/model", "a" * 40, self.output, endpoint=self.endpoint
            )
        self.assertFalse((self.output / "config.json").exists())

    def test_environment_token_has_priority_over_cached_token(self):
        self.assertIsNotNone(downloader)
        cached = self.output / "token"
        cached.write_text("obsolete-cached-token")
        with patch.dict(os.environ, {"HF_TOKEN": "authorized-environment-token", "HF_TOKEN_PATH": str(cached)}):
            self.assertEqual(downloader.resolve_token(), "authorized-environment-token")

    def test_bearer_token_is_not_attached_to_non_official_initial_url(self):
        self.download(token="private-token-must-stay-local")
        self.assertTrue(self.auth_headers)
        self.assertTrue(all(value is None for value in self.auth_headers))

    def test_wrong_length_completed_chunk_is_downloaded_again(self):
        self.fail_starts.add(self.chunk_size)
        with self.assertRaises(Exception):
            self.download()
        first = next((self.output / ".download_parts").glob("*/000000.part"))
        first.write_bytes(b"truncated")
        self.fail_starts.clear()
        self.ranges.clear()
        path = self.download()
        self.assertEqual(path.read_bytes(), self.payload)
        self.assertIn((0, self.chunk_size - 1), self.ranges)

    def test_changed_manifest_refuses_reuse(self):
        self.fail_starts.add(self.chunk_size)
        with self.assertRaises(Exception):
            self.download()
        manifest = next((self.output / ".download_parts").glob("*/manifest.json"))
        data = json.loads(manifest.read_text())
        data["repo"] = "another/model"
        manifest.write_text(json.dumps(data))
        self.fail_starts.clear()
        self.ranges.clear()
        with self.assertRaisesRegex(Exception, "ManifestMismatch.*model.safetensors"):
            self.download()
        self.assertFalse(self.ranges)


if __name__ == "__main__":
    unittest.main()
