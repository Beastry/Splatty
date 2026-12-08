#!/usr/bin/env python3
"""No-GPU checks for POST /captures on serve_captures_http.py.

Builds tiny Share zips in a temp directory and posts them with urllib and curl.
Checks a valid unpack, and that a bad zip is a 4xx with no capture left behind.
Does not need msplat, COLMAP, a phone, or a GPU.

  python3 Mac/train/test_upload_capture_http.py
"""

from __future__ import annotations

import io
import json
import socket
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import serve_captures_http as serve
import unpack_capture_zip as unpack

# 2x2 baseline JPEG. The unpacker checks the extension and that the file exists.
TINY_JPEG = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    b"\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\t\t\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f"
    b"\xff\xc0\x00\x0b\x08\x00\x02\x00\x02\x01\x01\x11\x00\xff\xc4\x00\x14\x00\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00T\xff\xd9"
)
SENTINEL = b"UPLOAD_SENTINEL_SHOULD_NOT_BE_LOGGED"
CURL = "/usr/bin/curl"
FOLDER = "20261017_demo_ab12cd"


def transforms(paths: list[str]) -> bytes:
    doc = {
        "camera_model": "OPENCV",
        "frames": [
            {
                "file_path": rel,
                "transform_matrix": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
            }
            for rel in paths
        ],
    }
    return json.dumps(doc).encode()


def meta(**overrides: object) -> bytes:
    payload: dict[str, object] = {
        "schemaVersion": 1,
        "id": "ab12cd",
        "folder": FOLDER,
        "status": "captured",
        "notes": SENTINEL.decode("ascii"),
    }
    payload.update(overrides)
    return json.dumps(payload).encode()


def members(frames: list[str] | None = None) -> dict[str, bytes]:
    paths = frames or ["raw/frame_00001.jpg", "raw/frame_00002.jpg"]
    files = {"transforms.json": transforms(paths), "meta.json": meta(), "note.txt": SENTINEL}
    for rel in ("raw/frame_00001.jpg", "raw/frame_00002.jpg"):
        files[rel] = TINY_JPEG
    return files


def write_zip(path: Path, files: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)


def flat_zip(root: Path, name: str = "flat.zip", files: dict[str, bytes] | None = None) -> Path:
    path = root / name
    write_zip(path, files if files is not None else members())
    return path


def wrapped_zip(root: Path, folder: str = FOLDER) -> Path:
    path = root / "wrapped.zip"
    write_zip(path, {f"{folder}/{name}": data for name, data in members().items()})
    return path


class _Server:
    def __init__(self, server: serve.CaptureHTTPServer, thread: threading.Thread) -> None:
        self.server = server
        self.thread = thread

    @property
    def base(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def port(self) -> int:
        return int(self.server.server_address[1])

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def start_server(parent: Path, log: io.StringIO | None = None) -> _Server:
    if log is None:
        log = io.StringIO()
    server = serve.make_server(parent, host="127.0.0.1", port=0, access_log=log)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    return _Server(server, thread)


def post_bytes(
    url: str,
    body: bytes,
    content_type: str,
    disposition: str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    headers = {"Content-Type": content_type}
    if disposition is not None:
        headers["Content-Disposition"] = disposition
    request = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            got = {key.lower(): value for key, value in response.headers.items()}
            return response.status, got, response.read()
    except urllib.error.HTTPError as exc:
        got = {key.lower(): value for key, value in exc.headers.items()}
        return exc.code, got, exc.read()


def multipart_body(boundary: str, filename: str, payload: bytes, field: str = "file") -> bytes:
    marker = boundary.encode("ascii")
    disposition = (
        b'Content-Disposition: form-data; name="' + field.encode("ascii") + b'"; filename="'
        + filename.encode("utf-8") + b'"\r\n'
    )
    return (
        b"--" + marker + b"\r\n"
        + disposition
        + b"Content-Type: application/zip\r\n\r\n"
        + payload
        + b"\r\n--" + marker + b"--\r\n"
    )


def raw_exchange(port: int, head: bytes, body: bytes = b"") -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
        sock.sendall(head + body)
        sock.shutdown(socket.SHUT_WR)
        chunks: list[bytes] = []
        while True:
            piece = sock.recv(65536)
            if not piece:
                break
            chunks.append(piece)
        return b"".join(chunks)


def curl_upload(url: str, zip_path: Path, filename: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [
            CURL,
            "-sS",
            "-D",
            "-",
            "-H",
            "Content-Type: application/zip",
            "-H",
            f'Content-Disposition: attachment; filename="{filename}"',
            "--data-binary",
            f"@{zip_path}",
            url,
        ],
        capture_output=True,
        check=False,
    )


class UploadCaptureHTTPTest(unittest.TestCase):
    def test_filename_rules(self) -> None:
        self.assertEqual(serve.share_zip_filename(None), "share.zip")
        self.assertEqual(serve.share_zip_filename("  "), "share.zip")
        self.assertEqual(serve.share_zip_filename(f"{FOLDER}.zip"), f"{FOLDER}.zip")
        self.assertEqual(
            serve.filename_from_disposition(f'attachment; filename="{FOLDER}.zip"'),
            f"{FOLDER}.zip",
        )
        self.assertEqual(
            serve.filename_from_disposition("attachment; filename*=UTF-8''ready%20figure.zip"),
            "ready figure.zip",
        )
        for bad in ("../evil.zip", "a/b.zip", ".hidden.zip", "a\\b.zip"):
            with self.assertRaises(serve.HTTPError):
                serve.share_zip_filename(bad)

    def test_raw_and_multipart_publish_the_capture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = root / "captures"
            parent.mkdir()
            archive = flat_zip(root)
            payload = archive.read_bytes()
            log = io.StringIO()
            server = start_server(parent, log)
            try:
                status, headers, body = post_bytes(
                    server.base + "/captures?tolerance=9",
                    payload,
                    "application/zip",
                    f'attachment; filename="{FOLDER}.zip"',
                )
                self.assertEqual(status, 201, body)
                self.assertIn("application/json", headers["content-type"])
                self.assertEqual(headers["cache-control"], "no-store")
                decoded = json.loads(body)
                self.assertEqual(decoded["name"], FOLDER)
                capture = Path(decoded["path"])
                self.assertTrue(capture.is_absolute())
                self.assertEqual(capture, (parent / FOLDER).resolve())
                self.assertEqual((capture / "note.txt").read_bytes(), SENTINEL)
                self.assertTrue((capture / "transforms.json").is_file())
                self.assertEqual(len(json.loads((capture / "transforms.json").read_text())["frames"]), 2)

                listed, _, list_body = _get(server.base + "/captures")
                self.assertEqual(listed, 200)
                self.assertEqual(json.loads(list_body), [])

                # A query string cannot relax the frame-count tolerance.
                short = members(["raw/frame_00001.jpg"])
                status, _, body = post_bytes(
                    server.base + "/captures?tolerance=9",
                    _zip_bytes(short),
                    "application/zip",
                    'attachment; filename="mismatch.zip"',
                )
                self.assertEqual(status, 400, body)
                self.assertIn(b"tolerance 0", body)
                self.assertFalse((parent / "mismatch").exists())

                text = log.getvalue()
                self.assertIn("POST", text)
                self.assertIn("201", text)
                self.assertNotIn(SENTINEL.decode("ascii"), text)
                self.assertNotIn("JFIF", text)
                self.assertLess(len(text), 4000)
            finally:
                server.close()

    def test_multipart_filename_and_wrapper_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = root / "captures"
            parent.mkdir()
            archive = wrapped_zip(root, "inner_name")
            body = multipart_body("splattybound", "ignored.zip", archive.read_bytes())
            log = io.StringIO()
            server = start_server(parent, log)
            try:
                status, _, raw = post_bytes(
                    server.base + "/captures",
                    body,
                    "multipart/form-data; boundary=splattybound",
                )
                self.assertEqual(status, 201, raw)
                decoded = json.loads(raw)
                self.assertEqual(decoded["name"], "inner_name")
                self.assertTrue((Path(decoded["path"]) / "raw" / "frame_00001.jpg").is_file())
                self.assertFalse((parent / "ignored").exists())
                self.assertNotIn(SENTINEL.decode("ascii"), log.getvalue())

                flat = flat_zip(root, "other.zip")
                other = multipart_body("splattybound", f"{FOLDER}.zip", flat.read_bytes())
                # FOLDER already used by the flat name; wrapper test used inner_name.
                # This flat zip's stem comes from the part filename.
                status, _, raw = post_bytes(
                    server.base + "/captures",
                    other,
                    'multipart/form-data; boundary="splattybound"',
                )
                self.assertEqual(status, 201, raw)
                self.assertEqual(json.loads(raw)["name"], FOLDER)
            finally:
                server.close()

    def test_curl_raw_upload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = root / "captures"
            parent.mkdir()
            archive = flat_zip(root)
            server = start_server(parent)
            try:
                result = curl_upload(server.base + "/captures", archive, f"{FOLDER}.zip")
                self.assertEqual(result.returncode, 0, result.stderr)
                head, _, raw = result.stdout.partition(b"\r\n\r\n")
                self.assertIn(b"201", head)
                decoded = json.loads(raw)
                self.assertEqual(decoded["name"], FOLDER)
                self.assertTrue(Path(decoded["path"]).is_dir())
            finally:
                server.close()

    def test_rejections_do_not_publish_or_echo_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = root / "captures"
            parent.mkdir()
            outside = root / "escaped.txt"
            log = io.StringIO()
            server = start_server(parent, log)
            try:
                good = members()
                cases: list[tuple[str, dict[str, bytes] | None, bytes | None, int, str]] = [
                    ("not-a-zip", None, SENTINEL, 400, "zip"),
                    ("no-transforms", {"meta.json": meta(), "raw/frame_00001.jpg": TINY_JPEG}, None, 400, "transforms.json"),
                    (
                        "mismatch",
                        members(["raw/frame_00001.jpg"]),
                        None,
                        400,
                        "tolerance 0",
                    ),
                ]
                for label, files, raw_body, expect, needle in cases:
                    if raw_body is None:
                        assert files is not None
                        blob = _zip_bytes(files)
                    else:
                        blob = raw_body
                    before = _children(parent)
                    status, _, body = post_bytes(
                        server.base + "/captures",
                        blob,
                        "application/zip",
                        'attachment; filename="rejected.zip"',
                    )
                    self.assertEqual(status, expect, f"{label}: {body!r}")
                    self.assertTrue(body.startswith(b"error: "), label)
                    self.assertIn(needle.encode("utf-8") if isinstance(needle, str) else needle, body)
                    self.assertNotIn(SENTINEL, body, label)
                    self.assertNotIn(TINY_JPEG, body, label)
                    self.assertEqual(_children(parent), before, label)
                    self.assertFalse(any(name.startswith(".unpack-") for name in _children(parent)), label)

                slip = members()
                slip["../escaped.txt"] = SENTINEL
                status, _, body = post_bytes(server.base + "/captures", _zip_bytes(slip), "application/zip")
                self.assertEqual(status, 400, body)
                self.assertIn(b"escapes", body)
                self.assertFalse(outside.exists())
                self.assertFalse((parent.parent / "escaped.txt").exists())
                self.assertEqual(_children(parent), [])

                status, _, body = post_bytes(
                    server.base + "/captures",
                    _zip_bytes(good),
                    "application/zip",
                    'attachment; filename="../evil.zip"',
                )
                self.assertEqual(status, 400, body)
                self.assertIn(b"refusing capture name", body)
                self.assertEqual(_children(parent), [])
                self.assertFalse((root / "evil").exists())

                for key in ("captureMode", "capture_mode"):
                    cd = {"meta.json": meta(**{key: "cd_faces"}), "faces/front.jpg": TINY_JPEG}
                    status, _, body = post_bytes(server.base + "/captures", _zip_bytes(cd), "application/octet-stream")
                    self.assertEqual(status, 422, body)
                    self.assertIn(b"cd_faces", body)
                    self.assertIn(b"docs/cd-capture.md", body)
                    self.assertNotIn(SENTINEL, body)
                    self.assertEqual(_children(parent), [])

                trained = members()
                trained["meta.json"] = meta(captureMode="cd_faces")
                status, _, body = post_bytes(
                    server.base + "/captures",
                    _zip_bytes({f"cd_album/{name}": data for name, data in trained.items()}),
                    "application/zip",
                )
                self.assertEqual(status, 422, body)
                self.assertIn(b"cd_faces", body)
                self.assertFalse((parent / "cd_album").exists())

                logged = log.getvalue()
                self.assertNotIn(SENTINEL.decode("ascii"), logged)
                self.assertNotIn("JFIF", logged)
            finally:
                server.close()

    def test_length_limits_and_method(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp) / "captures"
            parent.mkdir()
            server = start_server(parent)
            try:
                missing = raw_exchange(
                    server.port,
                    b"POST /captures HTTP/1.0\r\nContent-Type: application/zip\r\nConnection: close\r\n\r\n",
                )
                self.assertIn(b"411", missing.split(b"\r\n", 1)[0])
                self.assertIn(b"error: Content-Length is required", missing)

                huge = raw_exchange(
                    server.port,
                    (
                        b"POST /captures HTTP/1.0\r\n"
                        b"Content-Type: application/zip\r\n"
                        + f"Content-Length: {serve.MAX_UPLOAD_BYTES + 1}\r\n".encode()
                        + b"Connection: close\r\n\r\n"
                    ),
                    b"PK",
                )
                self.assertIn(b"413", huge.split(b"\r\n", 1)[0])
                self.assertIn(b"error:", huge)
                self.assertNotIn(b"PK\x03", huge)

                status, _, body = post_bytes(server.base + "/nope", b"PK", "application/zip")
                self.assertEqual(status, 404, body)
                self.assertTrue(body.startswith(b"error: "))
                root_status, _, root_body = post_bytes(server.base + "/", b"PK", "application/zip")
                self.assertEqual(root_status, 405, root_body)
                zip_status, _, zip_body = post_bytes(
                    server.base + "/captures/anything.zip",
                    b"PK",
                    "application/zip",
                )
                self.assertEqual(zip_status, 405, zip_body)
                self.assertEqual(_children(parent), [])
            finally:
                server.close()

    def test_refuses_to_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = root / "captures"
            parent.mkdir()
            blob = flat_zip(root).read_bytes()
            server = start_server(parent)
            try:
                status, _, body = post_bytes(
                    server.base + "/captures",
                    blob,
                    "application/zip",
                    f'attachment; filename="{FOLDER}.zip"',
                )
                self.assertEqual(status, 201, body)
                marker = parent / FOLDER / "raw" / "frame_00001.jpg"
                marker.write_bytes(b"keep-me")
                again, _, body = post_bytes(
                    server.base + "/captures",
                    blob,
                    "application/zip",
                    f'attachment; filename="{FOLDER}.zip"',
                )
                self.assertEqual(again, 400, body)
                self.assertIn(b"refusing to overwrite", body)
                self.assertEqual(marker.read_bytes(), b"keep-me")
                self.assertFalse(any(path.name.startswith(".unpack-") for path in parent.iterdir()))
            finally:
                server.close()

    def test_chunked_body_is_unpacked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = root / "captures"
            parent.mkdir()
            blob = flat_zip(root).read_bytes()
            chunked = f"{len(blob):x}\r\n".encode() + blob + b"\r\n0\r\n\r\n"
            head = (
                b"POST /captures HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Content-Type: application/zip\r\n"
                + f'Content-Disposition: attachment; filename="{FOLDER}.zip"\r\n'.encode()
                + b"Transfer-Encoding: chunked\r\n"
                b"Connection: close\r\n\r\n"
            )
            server = start_server(parent)
            try:
                raw = raw_exchange(server.port, head, chunked)
                status_line, _, body = raw.partition(b"\r\n\r\n")
                self.assertIn(b"201", status_line, raw)
                decoded = json.loads(body)
                self.assertEqual(decoded["name"], FOLDER)
                self.assertTrue((parent / FOLDER / "transforms.json").is_file())
                self.assertNotIn(SENTINEL, status_line)
            finally:
                server.close()

    def test_constants_match_unpack(self) -> None:
        self.assertEqual(unpack.DEFAULT_TOLERANCE, 0)
        self.assertIn("cd_faces", unpack.CD_FACES_MESSAGE)
        self.assertEqual(serve.MAX_UPLOAD_BYTES, 8 * 1024**3)


def _zip_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _children(parent: Path) -> list[str]:
    return sorted(path.name for path in parent.iterdir())


def _get(url: str) -> tuple[int, dict[str, str], bytes]:
    with urllib.request.urlopen(url, timeout=5) as response:
        headers = {key.lower(): value for key, value in response.headers.items()}
        return response.status, headers, response.read()


if __name__ == "__main__":
    unittest.main()
