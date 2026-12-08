#!/usr/bin/env python3
"""Serve packable ready captures over HTTP for a phone on a trusted LAN.

Usage:
  serve_captures_http.py [parent] [--host ADDRESS] [--port PORT] [--bind-all]

parent defaults to ~/Splatty/captures, the same directory list_captures.py
reads. The default bind is 127.0.0.1:8787 (loopback only). Pass --host with
this Mac's LAN address to let a phone on that network connect. 0.0.0.0 and
:: are refused unless you pass --bind-all.

This server has no authentication and no TLS. --bind-all listens on every
interface. Use that only on a trusted LAN. Do not put it on the public
internet. There is no Bonjour advertisement.

  GET /captures
      JSON array of the same objects as list_captures.py --packable --json,
      plus "download": "/captures/<name>.zip" (the name is percent-encoded).
  GET /captures/<name>.zip
      A ready zip built by pack_ready_capture_zip.pack (meta.json, cover.jpg
      when present, splat/). raw/ is not packed. There is no flag to add it.
      A missing name is 404. A name that is not packable, including
      captureMode cd_faces, is 422 with a short text reason.

Success prints one line, "listening on http://<host>:<port>/captures", and
serves until SIGINT or SIGTERM, then exits 0. Failure before serving exits 1
and prints error: plus the reason on stderr (missing parent, refused wildcard
bind, or the port could not be bound). argparse usage errors exit 2.

Each request appends one short line to stderr: time, request line, status.
Response bodies are not logged. Zip bytes and image files are not logged.
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TextIO
from urllib.parse import quote, unquote, urlsplit

import list_captures as listing
import pack_ready_capture_zip as pack

DEFAULT_CAPTURES_PARENT = listing.DEFAULT_CAPTURES_PARENT
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787
WILDCARD_HOSTS = frozenset({"0.0.0.0", "::", "::0", "[::]"})
HELP_BODY = (
    "Splatty capture HTTP\n"
    "GET /captures\n"
    "GET /captures/<name>.zip\n"
    "No authentication and no TLS. Trusted LAN only. No Bonjour.\n"
)
READ_CHUNK = 64 * 1024


class ConfigError(Exception):
    """Startup configuration was refused. The process exits 1."""


class HTTPError(Exception):
    """A request is refused with this status and a short text body."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "parent",
        nargs="?",
        type=Path,
        default=DEFAULT_CAPTURES_PARENT,
        help="captures parent directory (default: ~/Splatty/captures)",
    )
    parser.add_argument(
        "--host",
        default=None,
        help=f"bind address (default: {DEFAULT_HOST}). Refuses 0.0.0.0 unless --bind-all.",
    )
    parser.add_argument(
        "--port",
        type=_port,
        default=DEFAULT_PORT,
        help=f"bind port (default: {DEFAULT_PORT}; 0 asks the OS for a free port)",
    )
    parser.add_argument(
        "--bind-all",
        action="store_true",
        help="listen on 0.0.0.0. No authentication, no TLS. Trusted LAN only. See README.",
    )
    return parser.parse_args(argv)


def resolve_bind_host(host: str | None, bind_all: bool) -> str:
    """Return the address to bind.

    The default is loopback. A wildcard address requires --bind-all.
    --bind-all always binds 0.0.0.0 and rejects a different explicit --host.
    """
    if bind_all:
        if host not in (None, DEFAULT_HOST, "0.0.0.0", "::", "::0"):
            raise ConfigError(
                "--bind-all listens on 0.0.0.0. "
                "Drop --host, or pass that LAN address without --bind-all."
            )
        return "0.0.0.0"
    if host is None:
        return DEFAULT_HOST
    cleaned = host.strip()
    if cleaned == "" or cleaned.lower() in WILDCARD_HOSTS:
        raise ConfigError(
            "refusing to listen on all interfaces without --bind-all. "
            "This server has no authentication and no TLS. "
            "Pass --host with this Mac's LAN address, or read the warning in "
            "Mac/train/README.md before using --bind-all."
        )
    return cleaned


def resolve_parent(parent: Path) -> Path:
    """Return the absolute captures parent. Raise listing.ListError if it is unusable."""
    listing.list_captures(parent)
    return Path(parent).expanduser().resolve()


def is_safe_capture_name(name: str) -> bool:
    """One path component. Hidden names, traversal, and controls are refused."""
    if not name or name in (".", "..") or name.startswith("."):
        return False
    if len(name) > 255:
        return False
    if "/" in name or "\\" in name or "\x00" in name:
        return False
    return not any(ord(char) < 32 or ord(char) == 127 for char in name)


def download_path(name: str) -> str:
    """Relative URL path for a capture zip. The name is percent-encoded."""
    if not is_safe_capture_name(name):
        raise HTTPError(400, "refusing capture name")
    return "/captures/" + quote(name, safe="") + ".zip"


def packable_payload(parent: Path) -> list[dict]:
    """list_captures --packable objects, plus a download path. No zip is written."""
    rows = listing.filter_rows(listing.list_captures(parent), packable=True)
    payload: list[dict] = []
    for row in rows:
        item = row.as_dict()
        item["download"] = download_path(row.name)
        payload.append(item)
    return payload


def classify_path(raw_path: str) -> tuple[str, str | None]:
    """Return ("help"|"list"|"zip", capture name or None).

    The path is split before percent-decoding so an encoded slash stays inside
    one component and is then rejected. The query string is ignored and cannot
    turn raw/ packing on.
    """
    path = urlsplit(raw_path).path or "/"
    if path == "/":
        return ("help", None)
    parts = [part for part in path.split("/") if part]
    if parts == ["captures"]:
        return ("list", None)
    if len(parts) != 2 or parts[0] != "captures":
        raise HTTPError(404, "not found")
    component = unquote(parts[1])
    if "/" in component or "\\" in component or "\x00" in component:
        raise HTTPError(400, "refusing capture name")
    if not component.endswith(".zip"):
        raise HTTPError(404, "not found")
    name = component[: -len(".zip")]
    if not is_safe_capture_name(name):
        raise HTTPError(400, "refusing capture name")
    return ("zip", name)


def child_capture(parent: Path, name: str) -> Path:
    """Resolve one real child directory. Symlinks and paths outside parent are refused."""
    if not is_safe_capture_name(name):
        raise HTTPError(400, "refusing capture name")
    root = parent.resolve()
    candidate = root / name
    if candidate.is_symlink() or not candidate.is_dir():
        raise HTTPError(404, f"no capture named {name}")
    try:
        resolved = candidate.resolve()
    except OSError as exc:
        raise HTTPError(404, f"no capture named {name}") from exc
    if resolved.parent != root:
        raise HTTPError(400, "refusing capture name")
    return resolved


def listening_url(host: str, port: int) -> str:
    shown = f"[{host}]" if ":" in host and not host.startswith("[") else host
    return f"http://{shown}:{port}/captures"


def make_server(
    parent: Path,
    host: str = DEFAULT_HOST,
    port: int = 0,
    access_log: TextIO | None = None,
) -> CaptureHTTPServer:
    """Bind a server for parent. The caller starts serve_forever."""
    root = resolve_parent(parent)
    server = CaptureHTTPServer((host, port), CaptureHandler)
    server.captures_parent = root
    server.access_log = access_log if access_log is not None else sys.stderr
    return server


class CaptureHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    captures_parent: Path
    access_log: TextIO


class CaptureHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server: CaptureHTTPServer

    def version_string(self) -> str:
        return "SplattyCaptureHTTP/0.1"

    def log_message(self, fmt: str, *args: object) -> None:
        """One short line. Request bodies and file bytes are not formatted in."""
        try:
            message = fmt % args
        except Exception:
            message = "request"
        message = message.replace("\r", " ").replace("\n", " ")
        if len(message) > 300:
            message = message[:300] + "…"
        stream = getattr(self.server, "access_log", sys.stderr)
        try:
            stream.write(f"{self.log_date_time_string()} {message}\n")
            stream.flush()
        except Exception:
            return

    def do_GET(self) -> None:
        try:
            self._handle_get()
        except HTTPError as exc:
            self._send_text(exc.status, exc.message)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            self.log_message("internal %s", exc.__class__.__name__)
            try:
                self._send_text(500, "internal error")
            except (BrokenPipeError, ConnectionResetError, OSError):
                return

    def do_POST(self) -> None:
        self._send_text(405, "method not allowed")

    def do_PUT(self) -> None:
        self._send_text(405, "method not allowed")

    def do_DELETE(self) -> None:
        self._send_text(405, "method not allowed")

    def _handle_get(self) -> None:
        kind, name = classify_path(self.path)
        if kind == "help":
            self._send_bytes(200, "text/plain; charset=utf-8", HELP_BODY.encode("utf-8"))
            return
        if kind == "list":
            try:
                payload = packable_payload(self.server.captures_parent)
            except listing.ListError as exc:
                raise HTTPError(500, str(exc)) from exc
            body = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
            self._send_bytes(200, "application/json; charset=utf-8", body)
            return
        if name is None:
            raise HTTPError(404, "not found")
        self._serve_zip(name)

    def _serve_zip(self, name: str) -> None:
        capture = child_capture(self.server.captures_parent, name)
        tmp = tempfile.TemporaryDirectory(prefix="splatty-http-")
        try:
            try:
                # include_raw stays false. Query strings cannot change this.
                dest = pack.pack(capture, Path(tmp.name), include_raw=False)
            except pack.PackError as exc:
                self._send_text(422, str(exc))
                return
            self._send_file(dest, name)
        finally:
            tmp.cleanup()

    def _send_file(self, path: Path, name: str) -> None:
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise HTTPError(500, f"cannot read packed zip: {exc.__class__.__name__}") from exc
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", _content_disposition(name))
        self._finish_headers()
        try:
            with path.open("rb") as handle:
                while True:
                    chunk = handle.read(READ_CHUNK)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _send_text(self, status: int, message: str) -> None:
        text = " ".join(message.split())
        if len(text) > 500:
            text = text[:500] + "…"
        self._send_bytes(status, "text/plain; charset=utf-8", f"error: {text}\n".encode("utf-8"))

    def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self._finish_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _finish_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()


def _content_disposition(name: str) -> str:
    filename = f"{name}.zip"
    ascii_name = "".join(ch if 32 <= ord(ch) < 127 and ch not in {'"', "\\"} else "_" for ch in filename)
    encoded = quote(filename, safe="")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded}"


def _port(text: str) -> int:
    try:
        port = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("port must be an integer from 0 through 65535") from exc
    if port < 0 or port > 65535:
        raise argparse.ArgumentTypeError("port must be an integer from 0 through 65535")
    return port


def _warn_bind_all() -> None:
    print(
        "warning: bound to 0.0.0.0. This HTTP server has no authentication and no TLS. "
        "Anyone who can reach this port can list and download ready captures. "
        "Use it only on a trusted LAN. The phone must use this Mac's LAN IP, not 0.0.0.0. "
        "See Mac/train/README.md.",
        file=sys.stderr,
        flush=True,
    )


def run(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    host = resolve_bind_host(args.host, args.bind_all)
    try:
        server = make_server(args.parent, host=host, port=args.port)
    except listing.ListError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: cannot bind {host}:{args.port}: {exc}", file=sys.stderr)
        return 1
    bound_host, bound_port = server.server_address[:2]
    if host == "0.0.0.0":
        _warn_bind_all()
    print(f"listening on {listening_url(str(bound_host), int(bound_port))}", flush=True)

    def _request_stop(signum: int, _frame: object) -> None:
        del signum
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _request_stop)
    signal.signal(signal.SIGTERM, _request_stop)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> None:
    try:
        code = run(argv)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        code = 1
    raise SystemExit(code)


if __name__ == "__main__":
    main()
