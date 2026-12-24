"""Local HTTP server for the visualizer.

Binds to loopback only. The browser sends workflow JSON and receives reports; all analysis runs
in the same Python engine as the CLI, so the interface cannot disagree with it.
"""

from __future__ import annotations

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from typing import Any, cast
from urllib.parse import urlsplit

from .api import Api, RequestError
from .tools import ToolRegistry

HOST = "127.0.0.1"
MAX_BODY_BYTES = 1_000_000

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
}


def _load_assets() -> dict[str, bytes]:
    """Read the built interface into memory. Requests can only name files that are in this map."""
    root = files("orderrift") / "web"
    assets: dict[str, bytes] = {}
    if not root.is_dir():
        return assets

    def walk(directory: Any, prefix: str) -> None:
        for entry in directory.iterdir():
            if entry.is_dir():
                walk(entry, f"{prefix}{entry.name}/")
            else:
                assets[prefix + entry.name] = entry.read_bytes()

    walk(root, "/")
    return assets


def assets_available() -> bool:
    return (files("orderrift") / "web" / "index.html").is_file()


def make_handler(api: Api) -> type[BaseHTTPRequestHandler]:
    assets = _load_assets()
    routes = {"/api/analyze": "analyze", "/api/compare": "compare"}

    class Handler(BaseHTTPRequestHandler):
        server_version = "OrderRift"
        sys_version = ""
        timeout = 30

        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, value: Any) -> None:
            self._send(status, json.dumps(value).encode(), "application/json")

        def _error(self, status: int, *problems: str) -> None:
            self.close_connection = True  # the request body may not have been consumed
            self._json(status, {"problems": list(problems)})

        def _trusted(self) -> bool:
            """Reject DNS rebinding (foreign Host) and cross-site requests (foreign Origin)."""
            port = cast(ThreadingHTTPServer, self.server).server_port
            allowed = {f"{HOST}:{port}", f"localhost:{port}"}
            origin = self.headers.get("Origin")
            if self.headers.get("Host") in allowed and (
                origin is None or origin in {f"http://{h}" for h in allowed}
            ):
                return True
            self._error(HTTPStatus.FORBIDDEN, "request did not come from the local interface")
            return False

        def do_GET(self) -> None:
            if not self._trusted():
                return
            path = urlsplit(self.path).path
            if path == "/api/info":
                self._json(HTTPStatus.OK, api.info())
                return
            name = "/index.html" if path == "/" else path
            if name in assets:
                suffix = name[name.rfind(".") :]
                content_type = _CONTENT_TYPES.get(suffix, "application/octet-stream")
                self._send(HTTPStatus.OK, assets[name], content_type)
            elif path == "/" and not assets:
                self._error(HTTPStatus.NOT_FOUND, "the visualizer has not been built")
            else:
                self._error(HTTPStatus.NOT_FOUND, "not found")

        def do_POST(self) -> None:
            if not self._trusted():
                return
            route = routes.get(urlsplit(self.path).path)
            if route is None:
                self._error(HTTPStatus.NOT_FOUND, "not found")
                return
            if self.headers.get_content_type() != "application/json":
                self._error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "expected application/json")
                return
            length = self.headers.get("Content-Length", "")
            if not (length.isascii() and length.isdigit()):
                self._error(HTTPStatus.LENGTH_REQUIRED, "Content-Length is required")
                return
            if int(length) > MAX_BODY_BYTES:
                self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "workflow is larger than 1 MB")
                return
            try:
                self._json(HTTPStatus.OK, api.post(route, self.rfile.read(int(length))))
            except RequestError as exc:
                self._error(HTTPStatus.BAD_REQUEST, *exc.problems)

    return Handler


def create_server(registry: ToolRegistry, port: int = 0) -> ThreadingHTTPServer:
    """Create a loopback-only server. Port 0 picks a free port."""
    return ThreadingHTTPServer((HOST, port), make_handler(Api(registry)))
