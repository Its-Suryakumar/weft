"""Minimal read-only HTTP server for the approved representation.

Uses the standard library on purpose: serving a handful of static JSON files
does not justify a web framework. Only files listed in the approval record are
served (an exact-path allowlist, so path traversal is impossible by
construction); they are loaded and verified once at start-up.
"""

from __future__ import annotations

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "public, max-age=300",
    "Access-Control-Allow-Origin": "*",
    "Content-Security-Policy": "default-src 'none'",
    "Referrer-Policy": "no-referrer",
}


def make_handler(files: dict[str, bytes]) -> type[BaseHTTPRequestHandler]:
    routes = {"/" + rel: (data, '"' + hashlib.sha256(data).hexdigest()[:32] + '"') for rel, data in files.items()}

    class Handler(BaseHTTPRequestHandler):
        server_version = "WEFT"
        sys_version = ""
        timeout = 10  # seconds per socket operation; a stalled client cannot hold a thread forever

        def _send(self, include_body: bool) -> None:
            path = urlsplit(self.path).path
            entry = routes.get(path)
            if entry is None:
                body = b'{"error": "not_found"}\n'
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                for k, v in _HEADERS.items():
                    self.send_header(k, v)
                self.end_headers()
                if include_body:
                    self.wfile.write(body)
                return
            data, etag = entry
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("ETag", etag)
            for k, v in _HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            if include_body:
                self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            self._send(include_body=True)

        def do_HEAD(self) -> None:  # noqa: N802
            self._send(include_body=False)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    return Handler


def make_server(files: dict[str, bytes], host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(files))
