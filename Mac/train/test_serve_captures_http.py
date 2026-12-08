#!/usr/bin/env python3
"""No-GPU checks for serve_captures_http.py.

Builds a temp captures parent, serves it on 127.0.0.1, and checks the packable
list plus a ready zip download with urllib and curl. Does not need msplat,
COLMAP, a phone, or a GPU.

  python3 Mac/train/test_serve_captures_http.py
"""

from __future__ import annotations

import io
import json
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import list_captures as listing
import pack_ready_capture_zip as pack
import serve_captures_http as serve

FAKE_PLY = (
    b"ply\nformat ascii 1.0\ncomment splatty-fixture\n"
    b"element vertex 0\nproperty float x\nend_header\n"
)
COVER_SENTINEL = b"SENTINEL_COVER_BYTES_SHOULD_NOT_BE_LOGGED"
RAW_SENTINEL = b"RAW_SENTINEL_SHOULD_NOT_BE_PACKED_OR_LOGGED"
SCRIPT = Path(__file__).with_name("serve_captures_http.py")
CURL = "/usr/bin/curl"


def write_meta(capture: Path, **overrides: object) -> None:
    meta: dict = {
        "schemaVersion": 2,
        "id": "k7m2qx",
        "folder": capture.name,
        "name": "皮卡丘",
        "category": "figure",
        "createdAt": "2026-10-17T16:00:00+08:00",
        "timeZone": "Asia/Shanghai",
        "counts": {"images": 1, "depth": 0},
        "status": "ready",
        "splatVersion": "v001",
        "notes": "keep me",
        "captureMode": "orbit",
    }
    meta.update(overrides)
    capture.mkdir(parents=True, exist_ok=True)
    (capture / "meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def write_ply(capture: Path, version: str = "v001", data: bytes = FAKE_PLY) -> None:
    ply = capture / "splat" / version / "splat.ply"
    ply.parent.mkdir(parents=True, exist_ok=True)
    ply.write_bytes(data)


def build_fixture(root: Path) -> dict[str, Path]:
    ready = root / "20261017_pikachu_k7m2qx"
    write_meta(ready)
    write_ply(ready)
    (ready / "splat" / "v001" / "report.json").write_text("{}\n", encoding="utf-8")
    cover = COVER_SENTINEL + (b"Q" * 300_000)
    (ready / "cover.jpg").write_bytes(cover)
    raw = ready / "raw"
    raw.mkdir()
    (raw / "frame_00001.jpg").write_bytes(RAW_SENTINEL + b"R" * 2048)
    (ready / "transforms.json").write_text("{}\n", encoding="utf-8")
    link = ready / "splat" / "v001" / "train_images"
    link.symlink_to(raw, target_is_directory=True)

    spaced = root / "ready figure"
    write_meta(spaced, folder=spaced.name, captureMode="turntable")
    write_ply(spaced)

    unicode_name = root / "皮卡丘"
    write_meta(unicode_name, folder=unicode_name.name)
    write_ply(unicode_name)

    failed = root / "failed_figure"
    write_meta(failed, status="failed", splatVersion=None, captureMode="orbit")
    failed_meta = json.loads((failed / "meta.json").read_text(encoding="utf-8"))
    failed_meta.pop("splatVersion", None)
    (failed / "meta.json").write_text(json.dumps(failed_meta, ensure_ascii=False) + "\n", encoding="utf-8")

    processing = root / "processing_figure"
    write_meta(processing, status="processing")
    write_ply(processing)

    cd = root / "cd_album"
    write_meta(
        cd,
        status="captured",
        captureMode="cd_faces",
        category="cd",
        schemaVersion=3,
        splatVersion=None,
    )
    cd_meta = json.loads((cd / "meta.json").read_text(encoding="utf-8"))
    cd_meta.pop("splatVersion", None)
    (cd / "meta.json").write_text(json.dumps(cd_meta, ensure_ascii=False) + "\n", encoding="utf-8")
    faces = cd / "faces"
    faces.mkdir()
    (faces / "front.jpg").write_bytes(COVER_SENTINEL + (b"F" * 200_000))

    trap = root / "cd_marked_ready"
    write_meta(trap, status="ready", captureMode="cd_faces", category="cd")
    write_ply(trap)

    hidden = root / ".hidden_ready"
    write_meta(hidden)
    write_ply(hidden)
    (root / "not-a-capture.zip").write_bytes(b"PK")
    outside = root / "linked_ready"
    outside.symlink_to(ready, target_is_directory=True)
    return {"ready": ready, "spaced": spaced, "unicode": unicode_name, "cd": cd, "trap": trap}


def http_get(url: str, timeout: float = 5.0) -> tuple[int, dict[str, str], bytes]:
    deadline = time.time() + timeout
    last: Exception | None = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                headers = {key.lower(): value for key, value in response.headers.items()}
                return response.status, headers, response.read()
        except urllib.error.HTTPError as exc:
            headers = {key.lower(): value for key, value in exc.headers.items()}
            return exc.code, headers, exc.read()
        except urllib.error.URLError as exc:
            last = exc
            time.sleep(0.05)
    raise AssertionError(f"GET {url} failed: {last}")


class _Server:
    def __init__(self, server: serve.CaptureHTTPServer, thread: threading.Thread) -> None:
        self.server = server
        self.thread = thread

    @property
    def base(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def start_server(parent: Path, log: io.StringIO | None = None) -> _Server:
    server = serve.make_server(parent, host="127.0.0.1", port=0, access_log=log)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    return _Server(server, thread)


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


class ServeCapturesHTTPTest(unittest.TestCase):
    def test_defaults_are_loopback_not_all_interfaces(self) -> None:
        self.assertEqual(serve.DEFAULT_HOST, "127.0.0.1")
        self.assertEqual(serve.DEFAULT_PORT, 8787)
        self.assertEqual(serve.DEFAULT_CAPTURES_PARENT, Path("~/Splatty/captures"))
        self.assertEqual(serve.resolve_bind_host(None, False), "127.0.0.1")
        self.assertEqual(serve.resolve_bind_host("192.168.1.20", False), "192.168.1.20")
        self.assertEqual(serve.resolve_bind_host(None, True), "0.0.0.0")
        self.assertEqual(serve.resolve_bind_host("0.0.0.0", True), "0.0.0.0")
        for host in ("0.0.0.0", "::", "::0", "[::]", "  "):
            with self.assertRaises(serve.ConfigError):
                serve.resolve_bind_host(host, False)
        with self.assertRaises(serve.ConfigError):
            serve.resolve_bind_host("192.168.1.20", True)

    def test_download_path_percent_encodes(self) -> None:
        self.assertEqual(
            serve.download_path("20261017_pikachu_k7m2qx"),
            "/captures/20261017_pikachu_k7m2qx.zip",
        )
        self.assertEqual(serve.download_path("ready figure"), "/captures/ready%20figure.zip")
        self.assertEqual(serve.download_path("皮卡丘"), "/captures/%E7%9A%AE%E5%8D%A1%E4%B8%98.zip")
        with self.assertRaises(serve.HTTPError):
            serve.download_path("../x")
        with self.assertRaises(serve.HTTPError):
            serve.download_path(".hidden")

    def test_list_matches_packable_contract_and_zip_omits_raw(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = build_fixture(root)
            log = io.StringIO()
            server = start_server(root, log)
            try:
                status, headers, body = http_get(server.base + "/captures")
                self.assertEqual(status, 200)
                self.assertIn("application/json", headers["content-type"])
                self.assertEqual(headers["cache-control"], "no-store")
                payload = json.loads(body)
                rows = listing.filter_rows(listing.list_captures(root), packable=True)
                self.assertEqual(
                    payload,
                    [{**row.as_dict(), "download": serve.download_path(row.name)} for row in rows],
                )
                names = [item["name"] for item in payload]
                self.assertEqual(names, ["20261017_pikachu_k7m2qx", "ready figure", "皮卡丘"])
                for item in payload:
                    self.assertEqual(item["status"], "ready")
                    self.assertEqual(item["splatVersion"], "v001")
                    self.assertTrue(item["packable"])
                    self.assertTrue(item["download"].startswith("/captures/"))
                    self.assertNotIn("cd_album", item["name"])
                self.assertNotIn("failed_figure", names)
                self.assertNotIn("processing_figure", names)
                self.assertNotIn("cd_album", names)
                self.assertNotIn("cd_marked_ready", names)
                self.assertNotIn(".hidden_ready", names)
                self.assertNotIn("linked_ready", names)

                status, zip_headers, blob = http_get(server.base + payload[0]["download"] + "?include-raw=1")
                self.assertEqual(status, 200)
                self.assertEqual(zip_headers["content-type"], "application/zip")
                self.assertEqual(int(zip_headers["content-length"]), len(blob))
                self.assertTrue(blob.startswith(b"PK"))
                with zipfile.ZipFile(io.BytesIO(blob)) as zf:
                    listed = sorted(zf.namelist())
                    self.assertIn("20261017_pikachu_k7m2qx/meta.json", listed)
                    self.assertIn("20261017_pikachu_k7m2qx/cover.jpg", listed)
                    self.assertIn("20261017_pikachu_k7m2qx/splat/v001/splat.ply", listed)
                    self.assertIn("20261017_pikachu_k7m2qx/splat/v001/report.json", listed)
                    self.assertFalse(any("raw/" in name or name.endswith("transforms.json") for name in listed))
                    self.assertFalse(any("train_images" in name for name in listed))
                    self.assertEqual(zf.read("20261017_pikachu_k7m2qx/splat/v001/splat.ply"), FAKE_PLY)
                    cover = zf.read("20261017_pikachu_k7m2qx/cover.jpg")
                    self.assertTrue(cover.startswith(COVER_SENTINEL))
                    self.assertGreater(len(cover), 300_000)
                    self.assertNotIn(RAW_SENTINEL, b"\n".join(zf.read(name) for name in listed))

                with tempfile.TemporaryDirectory() as packed:
                    expected = pack.pack(paths["ready"], Path(packed), include_raw=False)
                    with zipfile.ZipFile(expected) as zf:
                        self.assertEqual(sorted(zf.namelist()), listed)

                text = log.getvalue()
                self.assertIn("200", text)
                self.assertNotIn(COVER_SENTINEL.decode("ascii"), text)
                self.assertNotIn(RAW_SENTINEL.decode("ascii"), text)
                self.assertNotIn("QQQQQQQQQQ", text)
                self.assertLess(len(text), 4000)
                self.assertTrue((paths["ready"] / "raw" / "frame_00001.jpg").is_file())
            finally:
                server.close()

    def test_non_packable_and_unsafe_names_are_4xx_without_file_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build_fixture(root)
            log = io.StringIO()
            server = start_server(root, log)
            try:
                cases = {
                    "/captures/cd_album.zip": 422,
                    "/captures/cd_marked_ready.zip": 422,
                    "/captures/processing_figure.zip": 422,
                    "/captures/failed_figure.zip": 422,
                    "/captures/missing.zip": 404,
                    "/captures/linked_ready.zip": 404,
                    "/captures/.hidden_ready.zip": 400,
                    "/captures/%2e%2e%2f20261017_pikachu_k7m2qx.zip": 400,
                    "/captures/../20261017_pikachu_k7m2qx.zip": 404,
                    "/captures/20261017_pikachu_k7m2qx/splat.ply": 404,
                    "/nope": 404,
                }
                for path, expected in cases.items():
                    status, headers, body = http_get(server.base + path)
                    self.assertEqual(status, expected, path)
                    self.assertTrue(headers["content-type"].startswith("text/plain"), path)
                    self.assertTrue(body.startswith(b"error: "), path)
                    self.assertLess(len(body), 2000, path)
                    self.assertNotIn(COVER_SENTINEL, body, path)
                    self.assertNotIn(RAW_SENTINEL, body, path)
                    self.assertFalse(body.startswith(b"PK"), path)
                cd_status, _, cd_body = http_get(server.base + "/captures/cd_album.zip")
                self.assertEqual(cd_status, 422)
                text = cd_body.decode("utf-8")
                self.assertIn("cd_faces", text)
                self.assertIn("docs/cd-capture.md", text)
                processing_status, _, processing_body = http_get(server.base + "/captures/processing_figure.zip")
                self.assertEqual(processing_status, 422)
                self.assertIn("ready", processing_body.decode("utf-8"))

                help_status, _, help_body = http_get(server.base + "/")
                self.assertEqual(help_status, 200)
                self.assertNotIn(b"20261017_pikachu_k7m2qx", help_body)
                self.assertNotIn(COVER_SENTINEL, help_body)

                slash_status, _, slash_body = http_get(server.base + "/captures/")
                self.assertEqual(slash_status, 200)
                self.assertIn(b"20261017_pikachu_k7m2qx", slash_body)

                # POST /captures is the Share zip upload. A form body is not a zip
                # and must not be stored or copied into the error page.
                before = sorted(path.name for path in root.iterdir())
                post = urllib.request.Request(server.base + "/captures", method="POST", data=COVER_SENTINEL)
                try:
                    urllib.request.urlopen(post, timeout=2)
                    self.fail("POST of a form body should fail")
                except urllib.error.HTTPError as exc:
                    self.assertEqual(exc.code, 415)
                    posted = exc.read()
                    self.assertTrue(posted.startswith(b"error: "))
                    self.assertNotIn(COVER_SENTINEL, posted)
                self.assertEqual(sorted(path.name for path in root.iterdir()), before)

                ready_status, _, ready_blob = http_get(server.base + "/captures/20261017_pikachu_k7m2qx.zip")
                self.assertEqual(ready_status, 200)
                self.assertTrue(ready_blob.startswith(b"PK"))
                logged = log.getvalue()
                self.assertNotIn(COVER_SENTINEL.decode("ascii"), logged)
            finally:
                server.close()

    def test_cli_refuses_wildcard_and_missing_parent(self) -> None:
        missing = _run(["/tmp/splatty-captures-missing-for-http"])
        self.assertEqual(missing.returncode, 1)
        self.assertTrue(missing.stderr.startswith("error:"))
        self.assertNotIn("listening", missing.stdout)

        wildcard = _run(["--host", "0.0.0.0", "--port", "8787", "/tmp"])
        self.assertEqual(wildcard.returncode, 1)
        self.assertTrue(wildcard.stderr.startswith("error:"))
        self.assertIn("--bind-all", wildcard.stderr)
        self.assertNotIn("listening", wildcard.stdout)

        usage = _run(["--port", "no"])
        self.assertEqual(usage.returncode, 2)

        with tempfile.TemporaryDirectory() as tmp:
            unreachable = _run([tmp, "--host", "192.0.2.1", "--port", "8787"])
            self.assertEqual(unreachable.returncode, 1)
            self.assertIn("error:", unreachable.stderr)
            self.assertIn("192.0.2.1", unreachable.stderr)
            self.assertNotIn("listening", unreachable.stdout)

    def test_cli_curl_download_and_sigterm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build_fixture(root)
            proc = subprocess.Popen(
                [sys.executable, str(SCRIPT), str(root), "--port", "0"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            stderr: list[str] = []

            def _read_err() -> None:
                assert proc.stderr is not None
                stderr.append(proc.stderr.read())

            err_thread = threading.Thread(target=_read_err, daemon=True)
            err_thread.start()
            try:
                assert proc.stdout is not None
                line = proc.stdout.readline()
                self.assertTrue(line.startswith("listening on http://127.0.0.1:"), line)
                base = line.removeprefix("listening on ").strip()
                origin = base.removesuffix("/captures")
                listing_proc = subprocess.run(
                    [CURL, "-fsS", origin + "/captures"],
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(listing_proc.returncode, 0, listing_proc.stderr)
                payload = json.loads(listing_proc.stdout)
                self.assertEqual(payload[0]["name"], "20261017_pikachu_k7m2qx")
                zip_proc = subprocess.run(
                    [CURL, "-fsS", origin + payload[0]["download"]],
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(zip_proc.returncode, 0, zip_proc.stderr)
                with zipfile.ZipFile(io.BytesIO(zip_proc.stdout)) as zf:
                    self.assertTrue(zf.read("20261017_pikachu_k7m2qx/cover.jpg").startswith(COVER_SENTINEL))
                    self.assertFalse(any(name.startswith("20261017_pikachu_k7m2qx/raw/") for name in zf.namelist()))
                proc.send_signal(signal.SIGTERM)
                self.assertEqual(proc.wait(timeout=5), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
                err_thread.join(timeout=2)
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.stderr is not None:
                    proc.stderr.close()
            logged = "".join(stderr)
            self.assertNotIn(COVER_SENTINEL.decode("ascii"), logged)
            self.assertNotIn("QQQQQQQQQQ", logged)

    def test_bind_all_warns_and_still_serves_loopback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build_fixture(root)
            proc = subprocess.Popen(
                [sys.executable, str(SCRIPT), str(root), "--bind-all", "--port", "0"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            stderr: list[str] = []

            def _read_err() -> None:
                assert proc.stderr is not None
                stderr.append(proc.stderr.read())

            err_thread = threading.Thread(target=_read_err, daemon=True)
            err_thread.start()
            try:
                assert proc.stdout is not None
                line = proc.stdout.readline()
                self.assertIn("0.0.0.0", line)
                # The printed URL uses 0.0.0.0. A client on this machine uses loopback.
                port = line.rsplit(":", 1)[1].split("/")[0]
                status, _, body = http_get(f"http://127.0.0.1:{port}/captures")
                self.assertEqual(status, 200)
                self.assertIn(b"20261017_pikachu_k7m2qx", body)
                proc.send_signal(signal.SIGTERM)
                self.assertEqual(proc.wait(timeout=5), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
                err_thread.join(timeout=2)
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.stderr is not None:
                    proc.stderr.close()
            logged = "".join(stderr)
            self.assertIn("no authentication", logged)
            self.assertIn("no TLS", logged)
            self.assertIn("trusted LAN", logged)
            self.assertNotIn(COVER_SENTINEL.decode("ascii"), logged)


if __name__ == "__main__":
    unittest.main()
