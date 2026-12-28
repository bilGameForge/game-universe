import json
import struct
import tempfile
import unittest
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from src.viewer import MAX_PREVIEW, preview, reader


class ViewerTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.path = root / "test.glb"
        self.data = struct.pack("<4sIIII", b"glTF", 2, 24, 4, 0x4E4F534A) + b"{}  "
        self.path.write_bytes(self.data)
        self.row = dict(
            sha256=sha256(self.data).hexdigest(),
            name="<script>",
            ext="glb",
            paths=[str(self.path)],
            bytes=len(self.data),
            tags=["character:fox"],
            sources=[dict(provider="meshy", url="secret", id="abc")],
        )

    def test_digest_and_path(self):
        self.assertEqual(preview(self.row), self.data)
        self.assertIsNone(preview(dict(self.row, ext="png")))
        self.assertIsNone(preview(dict(self.row, bytes=MAX_PREVIEW + 1)))
        self.path.write_bytes(self.data[:-1] + b"!")
        self.assertIsNone(preview(self.row))
        target = self.path.with_suffix(".other")
        target.write_bytes(self.data)
        self.path.unlink()
        self.path.symlink_to(target)
        self.assertIsNone(preview(self.row))
        self.row["paths"].append(str(target))
        self.assertEqual(preview(self.row), self.data)

    @patch("src.vault.records")
    def test_reader(self, records):
        records.return_value = [self.row]
        with ThreadingHTTPServer(("127.0.0.1", 0), reader(self.path.parent)) as server:
            thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()

            def request(path, status, **headers):
                with_connection = HTTPConnection(*server.server_address, timeout=3)
                try:
                    with_connection.request("GET", path, headers=headers)
                    response = with_connection.getresponse()
                    self.assertEqual(response.status, status)
                    return response.read()
                finally:
                    with_connection.close()

            try:
                request("/", 403, Host="elsewhere.test")
                request("/api/models", 403, Origin="https://elsewhere.test")
                request("/api/models", 403, **{"Sec-Fetch-Site": "cross-site"})
                request("/three/../../README.md", 404)
                request("/model/" + "0" * 64, 404)
                self.assertIn(b"Model Vault", request("/", 200))
                doc = json.loads(request("/api/models", 200))
                self.assertNotIn("url", doc[0]["sources"][0])
                self.assertFalse(doc[0]["archived"])
                route = "/model/" + self.row["sha256"]
                self.assertEqual(request(route, 200), self.data)
                self.path.unlink()
                request(route, 404)
                request(route + "?file=foo", 404)
            finally:
                server.shutdown()
                thread.join()
