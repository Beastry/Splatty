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
  POST /captures
      A Share .zip, the same archive unpack_capture_zip.py accepts. The body
      is either raw bytes or one multipart file part. Content-Length is
      required (no chunked bodies). See the upload section below.

Raw body: Content-Type application/zip, application/octet-stream, or
application/x-zip-compressed. Send Content-Length, or Transfer-Encoding:
chunked with no Content-Length. Optional request header
Content-Disposition: attachment; filename="<capture>.zip"
The filename's stem is the name used when the zip has no wrapper folder.
A wrapper folder is still peeled, and that folder's name wins.

Multipart: Content-Type multipart/form-data with a boundary. The file part
is the first part named file, zip, capture, or share, or the first part
that has a filename. The part is written to a temp file under that filename
when the name is one safe path component. Other parts are ignored.

On success the response is 201 application/json:
{"name": "<capture>", "path": "/absolute/capture"}
The capture is unpacked with unpack_capture_zip.unpack at tolerance 0 into
the captures parent. Failure is 4xx, a text/plain body starting with
"error:", and no capture directory is published. A non-zip, a missing
transforms.json, a frame-count mismatch, a path that escapes the capture,
a dangerous capture name, and captureMode cd_faces (when meta.json at the
zip root or the single wrapper says so) all fail the same way the unpacker
fails. An existing capture is not overwritten. The received zip and the
unpack temp directory are removed on failure.

The body must be at most 8 GiB. A larger Content-Length is 413 and is not
read. A chunked body that passes 8 GiB is 413 and the temp file is removed.
There is no authentication and no TLS. Anyone who can reach a LAN
bind can upload a Share zip into the captures folder.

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
from typing import BinaryIO, TextIO
from urllib.parse import quote, unquote, urlsplit

import list_captures as listing
import pack_ready_capture_zip as pack
import unpack_capture_zip as unpack

DEFAULT_CAPTURES_PARENT = listing.DEFAULT_CAPTURES_PARENT
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787
WILDCARD_HOSTS = frozenset({"0.0.0.0", "::", "::0", "[::]"})
HELP_BODY = (
    "Splatty capture HTTP\n"
    "GET /captures\n"
    "GET /captures/<name>.zip\n"
    "POST /captures\n"
    "No authentication and no TLS. Trusted LAN only. No Bonjour.\n"
)
READ_CHUNK = 64 * 1024
# A phone Share zip is tens or hundreds of megabytes. Stop well above that.
MAX_UPLOAD_BYTES = 8 * 1024**3
RAW_UPLOAD_TYPES = frozenset(
    {
        "application/zip",
        "application/octet-stream",
        "application/x-zip-compressed",
    }
)
UPLOAD_PART_NAMES = frozenset({"file", "zip", "capture", "share"})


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


def parse_media_type(value: str | None) -> tuple[str, dict[str, str]]:
    """Return (type/subtype, parameters). The type is lowercase. Missing is empty."""
    if not value:
        return "", {}
    parts = _split_header_list(value)
    if not parts:
        return "", {}
    media = parts[0].strip().lower()
    return media, _header_params(parts[1:])


def share_zip_filename(original: str | None) -> str:
    """Temp zip basename. None means the body had no filename (flat name: share).

    A slash, backslash, null, or '..' is refused. The result is one path
    component ending in .zip, used only inside the request temp directory.
    """
    if original is None or not original.strip():
        return "share.zip"
    raw = original.strip()
    if "/" in raw or "\\" in raw or ".." in raw or "\x00" in raw:
        raise HTTPError(400, "refusing capture name")
    base = raw
    if base.lower().endswith(".zip"):
        stem = base[: -len(".zip")]
    else:
        stem = base
    if not is_safe_capture_name(stem):
        raise HTTPError(400, "refusing capture name")
    return stem + ".zip"


def filename_from_disposition(value: str | None) -> str | None:
    """Content-Disposition filename, or None when the header has none.

    filename* (RFC 5987) wins over filename. The value is not a filesystem path.
    """
    if not value:
        return None
    parts = _split_header_list(value)
    params = _header_params(parts[1:] if parts else [])
    starred = params.get("filename*")
    if starred is not None:
        encoded = starred.split("''", 1)[1] if "''" in starred else starred
        name = unquote(encoded, errors="replace").replace("\x00", "")
        return name or None
    name = params.get("filename")
    return name or None


def _split_header_list(value: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    quoted = False
    escape = False
    for char in value:
        if escape:
            buf.append(char)
            escape = False
            continue
        if char == "\\" and quoted:
            escape = True
            buf.append(char)
            continue
        if char == '"':
            quoted = not quoted
            buf.append(char)
            continue
        if char == ";" and not quoted:
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(char)
    if buf:
        parts.append("".join(buf))
    return parts


def _header_params(parts: list[str]) -> dict[str, str]:
    params: dict[str, str] = {}
    for part in parts:
        if "=" not in part:
            continue
        key, raw = part.split("=", 1)
        key = key.strip().lower()
        raw = raw.strip()
        if key.endswith("*"):
            params[key] = raw
            continue
        if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
            raw = raw[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        params[key] = raw
    return params


def _unquote_token(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return text[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return text


class _BodyReader:
    """Byte reader with a one-shot pushback buffer. Does not log what it reads."""

    def __init__(self, path: Path) -> None:
        self._fh = path.open("rb")
        self._buf = b""

    def close(self) -> None:
        self._fh.close()

    def read(self, size: int) -> bytes:
        if size <= 0:
            return b""
        if self._buf:
            take, self._buf = self._buf[:size], self._buf[size:]
            if len(take) < size:
                take += self._fh.read(size - len(take))
            return take
        return self._fh.read(size)

    def peek(self, size: int) -> bytes:
        have = len(self._buf)
        if have < size:
            self._buf += self._fh.read(size - have)
        return self._buf[:size]

    def push(self, data: bytes) -> None:
        if data:
            self._buf = data + self._buf


def extract_multipart_file(src: Path, boundary: str, dest_dir: Path) -> Path:
    """Copy the first zip part to dest_dir/<safe name>. Raise HTTPError otherwise."""
    if not boundary or len(boundary) > 200 or any(ord(char) < 32 or ord(char) > 126 for char in boundary):
        raise HTTPError(400, "multipart boundary is missing or not usable")
    marker = b"--" + boundary.encode("ascii")
    reader = _BodyReader(src)
    try:
        if not _seek_first_boundary(reader, marker):
            raise HTTPError(400, "multipart body has no boundary")
        found: Path | None = None
        while True:
            headers = _read_part_headers(reader)
            filename, field = _part_file_info(headers)
            is_file = filename is not None or field in UPLOAD_PART_NAMES
            if is_file and found is None:
                dest = dest_dir / share_zip_filename(filename)
                with dest.open("wb") as out:
                    ended = _copy_part_body(reader, marker, out)
                if not ended:
                    raise HTTPError(400, "multipart body ended before the boundary")
                if dest.stat().st_size == 0:
                    raise HTTPError(400, "multipart zip part is empty")
                found = dest
            else:
                if not _copy_part_body(reader, marker, None):
                    raise HTTPError(400, "multipart body ended before the boundary")
            nxt = reader.peek(2)
            if nxt.startswith(b"--"):
                break
            if nxt.startswith(b"\r\n"):
                reader.read(2)
                continue
            raise HTTPError(400, "multipart boundary is malformed")
        if found is None:
            raise HTTPError(400, "multipart body has no zip file")
        return found
    finally:
        reader.close()


def _seek_first_boundary(reader: _BodyReader, marker: bytes) -> bool:
    """Leave the reader just after the first boundary line's CRLF."""
    if reader.peek(len(marker)) == marker:
        reader.read(len(marker))
        return _consume_boundary_tail(reader)
    needle = b"\r\n" + marker
    overlap = len(needle) - 1
    window = b""
    while True:
        chunk = reader.read(READ_CHUNK)
        if not chunk:
            return False
        window += chunk
        index = window.find(needle)
        if index != -1:
            reader.push(window[index + len(needle) :])
            return _consume_boundary_tail(reader)
        if len(window) > overlap:
            window = window[-overlap:]


def _consume_boundary_tail(reader: _BodyReader) -> bool:
    tail = reader.peek(2)
    if tail.startswith(b"--"):
        return False
    if tail.startswith(b"\r\n"):
        reader.read(2)
        return True
    return False


def _read_part_headers(reader: _BodyReader) -> dict[str, str]:
    blob = b""
    while b"\r\n\r\n" not in blob:
        chunk = reader.read(1)
        if not chunk:
            raise HTTPError(400, "multipart body ended during part headers")
        blob += chunk
        if len(blob) > 64 * 1024:
            raise HTTPError(400, "multipart part headers are too large")
    text = blob[: -4].decode("utf-8", errors="replace")
    headers: dict[str, str] = {}
    for line in text.split("\r\n"):
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        headers[key.strip().lower()] = value.strip()
    return headers


def _part_file_info(headers: dict[str, str]) -> tuple[str | None, str | None]:
    disposition = headers.get("content-disposition", "")
    params = _header_params(_split_header_list(disposition)[1:])
    filename = filename_from_disposition(disposition)
    field = params.get("name")
    if field is not None:
        field = _unquote_token(field)
    return filename, field


def _copy_part_body(reader: _BodyReader, marker: bytes, out: BinaryIO | None) -> bool:
    """Copy until CRLF + boundary. Do not write that CRLF. Return False at EOF."""
    needle = b"\r\n" + marker
    overlap = len(needle) - 1
    window = b""
    while True:
        chunk = reader.read(READ_CHUNK)
        if not chunk:
            return False
        window += chunk
        index = window.find(needle)
        if index != -1:
            if out is not None:
                out.write(window[:index])
            reader.push(window[index + len(needle) :])
            return True
        if len(window) > overlap:
            safe = len(window) - overlap
            if out is not None:
                out.write(window[:safe])
            window = window[safe:]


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
        try:
            self._handle_post()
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

    def do_PUT(self) -> None:
        self._send_text(405, "method not allowed")

    def do_DELETE(self) -> None:
        self._send_text(405, "method not allowed")

    def _handle_post(self) -> None:
        kind, _name = classify_path(self.path)
        if kind != "list":
            raise HTTPError(405, "method not allowed")
        self._accept_share_zip()

    def _accept_share_zip(self) -> None:
        """Write one Share zip, unpack it, and remove the temp files either way."""
        media, params = parse_media_type(self.headers.get("Content-Type"))
        if media == "multipart/form-data":
            if "boundary" not in params:
                raise HTTPError(400, "multipart boundary is missing or not usable")
        elif media not in RAW_UPLOAD_TYPES:
            raise HTTPError(
                415,
                "Content-Type must be application/zip, application/octet-stream, "
                "or multipart/form-data",
            )
        tmp = tempfile.TemporaryDirectory(prefix="splatty-upload-")
        try:
            body_path = Path(tmp.name) / "body.bin"
            self._read_body_to(body_path)
            if media == "multipart/form-data":
                archive = extract_multipart_file(body_path, params["boundary"], Path(tmp.name))
            else:
                filename = filename_from_disposition(self.headers.get("Content-Disposition"))
                archive = Path(tmp.name) / share_zip_filename(filename)
                body_path.replace(archive)
            try:
                # tolerance stays 0. The query string cannot change the unpack contract.
                dest = unpack.unpack(
                    archive,
                    self.server.captures_parent,
                    tolerance=unpack.DEFAULT_TOLERANCE,
                )
            except unpack.UnpackError as exc:
                self._send_text(_unpack_status(exc), str(exc))
                return
            payload = {"name": dest.name, "path": str(dest)}
            body = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
            self._send_bytes(201, "application/json; charset=utf-8", body)
        finally:
            tmp.cleanup()

    def _read_body_to(self, dest: Path) -> None:
        """Stream the request body to dest. Do not log it."""
        encoding = (self.headers.get("Transfer-Encoding") or "").strip().lower()
        if encoding == "chunked" and not (self.headers.get("Content-Length") or "").strip():
            self._read_chunked_to(dest)
            return
        if encoding:
            raise HTTPError(411, "Content-Length is required")
        raw_length = self.headers.get("Content-Length")
        if raw_length is None or not raw_length.strip():
            raise HTTPError(411, "Content-Length is required")
        try:
            length = int(raw_length.strip())
        except ValueError as exc:
            raise HTTPError(400, "Content-Length is not an integer") from exc
        if length < 0:
            raise HTTPError(400, "Content-Length is not an integer")
        if length == 0:
            raise HTTPError(400, "empty body")
        if length > MAX_UPLOAD_BYTES:
            raise HTTPError(413, f"upload exceeds {MAX_UPLOAD_BYTES} bytes")
        remaining = length
        try:
            with dest.open("wb") as out:
                while remaining:
                    chunk = self.rfile.read(min(READ_CHUNK, remaining))
                    if not chunk:
                        raise HTTPError(400, "upload ended before Content-Length bytes")
                    out.write(chunk)
                    remaining -= len(chunk)
        except HTTPError:
            raise
        except OSError as exc:
            raise HTTPError(500, f"cannot store upload: {exc.__class__.__name__}") from exc

    def _read_chunked_to(self, dest: Path) -> None:
        """Decode one chunked body. The running total stops at MAX_UPLOAD_BYTES."""
        total = 0
        try:
            with dest.open("wb") as out:
                while True:
                    line = self.rfile.readline(8192)
                    if not line:
                        raise HTTPError(400, "upload ended before Content-Length bytes")
                    token = line.strip().split(b";", 1)[0]
                    if not token or len(line) >= 8192 and not line.endswith(b"\n"):
                        raise HTTPError(400, "chunk size is not hexadecimal")
                    try:
                        size = int(token, 16)
                    except ValueError as exc:
                        raise HTTPError(400, "chunk size is not hexadecimal") from exc
                    if size < 0:
                        raise HTTPError(400, "chunk size is not hexadecimal")
                    if size == 0:
                        while True:
                            trailer = self.rfile.readline(8192)
                            if trailer in (b"\r\n", b"\n", b""):
                                break
                        break
                    if size > MAX_UPLOAD_BYTES or total > MAX_UPLOAD_BYTES - size:
                        raise HTTPError(413, f"upload exceeds {MAX_UPLOAD_BYTES} bytes")
                    remaining = size
                    while remaining:
                        chunk = self.rfile.read(min(READ_CHUNK, remaining))
                        if not chunk:
                            raise HTTPError(400, "upload ended before Content-Length bytes")
                        out.write(chunk)
                        remaining -= len(chunk)
                    total += size
                    delim = self.rfile.read(2)
                    if delim not in (b"\r\n", b"\n"):
                        raise HTTPError(400, "chunk is missing its trailing CRLF")
            if total == 0:
                raise HTTPError(400, "empty body")
        except HTTPError:
            raise
        except OSError as exc:
            raise HTTPError(500, f"cannot store upload: {exc.__class__.__name__}") from exc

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


def _unpack_status(exc: unpack.UnpackError) -> int:
    """cd_faces is unprocessable. Every other unpack refusal is a bad request."""
    if "cd_faces" in str(exc):
        return 422
    return 400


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
        "Anyone who can reach this port can list and download ready captures, and can "
        "upload a Share zip into the captures folder. "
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
