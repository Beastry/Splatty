#!/usr/bin/env python3
"""Local Collection viewer.

Serves the static rack/shelf UI and indexes a capture root (meta.json folders).
CD items (`captureMode` `cd_faces`) go on the rack. Folders with `splat/v*/splat.ply`
go on the display shelf. No extra packages.

    python3 viewer/serve.py
    python3 viewer/serve.py --root ~/SplattyCaptures --port 8765
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DEFAULT_CAPTURES = ROOT / "fixtures" / "captures"

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".glb": "model/gltf-binary",
    ".ply": "application/octet-stream",
}


def read_meta(folder: Path) -> dict:
    path = folder / "meta.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def newest_splat(folder: Path) -> Path | None:
    root = folder / "splat"
    if not root.is_dir():
        return None
    found = sorted(p for p in root.glob("*/splat.ply") if p.is_file())
    return found[-1] if found else None


def classify(folder: Path, meta: dict) -> str | None:
    mode = meta.get("captureMode") or meta.get("capture_mode")
    if mode == "cd_faces":
        return "cd"
    if newest_splat(folder) is not None:
        return "splat"
    if (folder / "faces" / "front.jpg").is_file():
        return "cd"
    return None


def index_library(capture_root: Path) -> dict:
    items = []
    if capture_root.is_dir():
        folders = sorted(p for p in capture_root.iterdir() if p.is_dir() and not p.name.startswith("."))
        for folder in folders:
            meta = read_meta(folder)
            kind = classify(folder, meta)
            if kind is None:
                continue
            item = {
                "folder": folder.name,
                "name": meta.get("name") or folder.name,
                "category": meta.get("category"),
                "captureMode": meta.get("captureMode") or meta.get("capture_mode"),
                "kind": kind,
            }
            if (folder / "cover.jpg").is_file():
                item["cover"] = f"/captures/{folder.name}/cover.jpg"
            if kind == "cd":
                faces = {}
                for face in ("front", "back", "spine", "disc"):
                    if (folder / "faces" / f"{face}.jpg").is_file():
                        faces[face] = f"/captures/{folder.name}/faces/{face}.jpg"
                item["faces"] = faces
                cd = meta.get("cd") if isinstance(meta.get("cd"), dict) else {}
                present = cd.get("present") if isinstance(cd.get("present"), dict) else {}
                required = all(faces.get(name) for name in ("front", "back", "spine"))
                item["canExport"] = bool(cd.get("canExport", required)) if cd else required
                item["discOptional"] = not bool(present.get("disc")) and "disc" not in faces
                if (folder / "model.glb").is_file():
                    item["model"] = f"/captures/{folder.name}/model.glb"
            else:
                splat = newest_splat(folder)
                if splat is None:
                    continue
                item["splat"] = f"/captures/{folder.name}/{splat.relative_to(folder).as_posix()}"
            items.append(item)
    cds = [i for i in items if i["kind"] == "cd"]
    splats = [i for i in items if i["kind"] == "splat"]
    return {"items": cds + splats}


def inside(root: Path, candidate: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    capture_root: Path = DEFAULT_CAPTURES

    def log_message(self, fmt: str, *args) -> None:
        print(f"[viewer] {self.address_string()} {fmt % args}")

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if path == "/api/library":
            body = json.dumps(index_library(self.capture_root), ensure_ascii=False).encode("utf-8")
            self._send(200, "application/json; charset=utf-8", body)
            return
        if path == "/":
            path = "/index.html"
        if path.startswith("/captures/"):
            rel = path[len("/captures/"):]
            target = (self.capture_root / rel).resolve()
            if not inside(self.capture_root, target) or not target.is_file():
                self._send(404, "text/plain; charset=utf-8", b"not found")
                return
            self._send(200, CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream"), target.read_bytes())
            return
        rel = path.lstrip("/")
        target = (STATIC / rel).resolve()
        if not inside(STATIC, target) or not target.is_file():
            self._send(404, "text/plain; charset=utf-8", b"not found")
            return
        self._send(200, CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream"), target.read_bytes())

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description="Collection（收集） local viewer")
    parser.add_argument("--root", type=Path, default=DEFAULT_CAPTURES, help="capture root (default: fixtures)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    Handler.capture_root = args.root.expanduser().resolve()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    library = index_library(Handler.capture_root)
    counts = {}
    for item in library["items"]:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    print(f"Collection viewer  http://{args.host}:{args.port}")
    print(f"capture root       {Handler.capture_root}")
    print(f"indexed            {counts or {'items': 0}}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
