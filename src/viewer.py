"""Private read-only browser for a local asset catalog."""

import json
import os
import re
import stat
import struct
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore

HERE = Path(__file__).resolve().parent
MAX_PREVIEW = 128 * 1024 * 1024
THREE = {
    "build/three.module.js",
    "build/three.core.js",
    "examples/jsm/loaders/GLTFLoader.js",
    "examples/jsm/utils/BufferGeometryUtils.js",
    "examples/jsm/utils/SkeletonUtils.js",
}
SOURCE_FIELDS = (
    "provider",
    "id",
    "kind",
    "role",
    "created",
    "cost",
    "prompt",
    "license",
    "game",
    "character",
    "status",
    "model",
    "credits",
    "currency",
)


def public_metadata(row):
    """Never serialize the raw provider payload or signed download URLs."""
    model = {
        k: row[k]
        for k in (
            "sha256",
            "name",
            "paths",
            "ext",
            "bytes",
            "tags",
            "game",
            "character",
        )
        if k in row
    }
    model["sources"] = [
        {
            k: src[k]
            for k in SOURCE_FIELDS
            if k in src and isinstance(src[k], (str, int, float))
        }
        for src in row.get("sources", [])
    ]
    return model


def preview(row):
    """Buffer the verified bytes, so a subsequent file update cannot change the response."""
    if row["ext"] != "glb" or not 20 <= row["bytes"] <= MAX_PREVIEW:
        return None
    for raw in row["paths"]:
        path = Path(raw)
        try:
            if not path.is_absolute() or path.resolve(strict=True) != path:
                continue
            if not path.is_file() or path.stat().st_size != row["bytes"]:
                continue
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    continue
                data = stream.read(row["bytes"] + 1)
            if (
                len(data) == row["bytes"]
                and data[:12] == struct.pack("<4sII", b"glTF", 2, len(data))
                and sha256(data).hexdigest() == row["sha256"]
            ):
                return data
        except (OSError, ValueError, RuntimeError):
            continue
    return None


def reader(home):
    from .vault import database, jobs, records, last_sync

    factory = Path(os.environ.get("BGF_FACTORY", HERE.parents[1] / "game-factory"))
    vendor = factory / "templates/genres/fighter-2.5d/vendor/three"

    downloads = BoundedSemaphore(2)
    snapshot = None

    def catalog(refresh=False):
        nonlocal snapshot
        if snapshot is None or refresh:
            snapshot = {}
            for r in records(home):
                managed = any(
                    Path(p).is_relative_to(home / "objects") for p in r["paths"]
                )
                snapshot[r["sha256"]] = dict(public_metadata(r), archived=managed)
        return snapshot

    class Reader(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(20)

        def log_message(self, *args):
            pass  # Do not retain individual requests or query strings.

        def send(self, status, data=b"", mime="text/plain"):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; base-uri 'none'; "
                "connect-src 'self' data: blob:; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; "
                "style-src 'unsafe-inline'; img-src data: blob:; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            host = f"127.0.0.1:{self.server.server_port}"
            if (
                self.headers.get_all("Host") != [host]
                or self.headers.get("Origin", "http://" + host) != "http://" + host
                or self.headers.get("Sec-Fetch-Site")
                not in (None, "same-origin", "none")
            ):
                return self.send(403)
            if self.path == "/":
                return self.send(
                    200, (HERE / "vault.html").read_bytes(), "text/html; charset=utf-8"
                )
            if self.path == "/meshopt.js":
                decoder = (
                    Path(home)
                    / "runtime/node_modules/meshoptimizer/meshopt_decoder.module.js"
                )
                if decoder.is_file() and decoder.resolve() == decoder.absolute():
                    return self.send(
                        200, decoder.read_bytes(), "text/javascript; charset=utf-8"
                    )
                return self.send(404)
            if self.path.startswith("/three/") and self.path[7:] in THREE:
                try:
                    js = (vendor / self.path[7:]).read_bytes()
                except OSError:
                    return self.send(404)
                return self.send(200, js, "text/javascript; charset=utf-8")
            if self.path == "/api/terms":
                return self.send(
                    200, (HERE / "model-terms.json").read_bytes(), "application/json"
                )
            if self.path == "/api/sync":
                with database(home) as db:
                    return self.send(
                        200, json.dumps(last_sync(db)).encode(), "application/json"
                    )
            if self.path == "/api/jobs":
                with database(home) as db:
                    return self.send(
                        200, json.dumps(jobs(db)).encode(), "application/json"
                    )
            if self.path == "/api/models":
                rows = list(catalog(refresh=True).values())
                return self.send(200, json.dumps(rows).encode(), "application/json")
            key = re.fullmatch("/model/([0-9a-f]{64})", self.path)
            if key:
                if not downloads.acquire(blocking=False):
                    return self.send(503)
                try:
                    row = catalog().get(key[1])
                    data = row and preview(row)
                    if data:
                        return self.send(200, data, "model/gltf-binary")
                finally:
                    downloads.release()
            self.send(404)

    return Reader


def serve(home, port=8423):
    with ThreadingHTTPServer(("127.0.0.1", port), reader(home)) as http:
        print(f"http://127.0.0.1:{http.server_port}/", flush=True)
        http.serve_forever()
