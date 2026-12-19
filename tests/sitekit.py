"""Test helpers: serve the fixture site via httpx.MockTransport or a real local HTTP server."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import httpx

FIXTURES = Path(__file__).parent / "fixtures" / "portfolio"

ROUTES: dict[str, str] = {
    "/": "index.html",
    "/about": "about.html",
    "/experience": "experience.html",
    "/projects": "projects.html",
    "/projects/project-a": "project-a.html",
    "/projects/project-b": "project-b.html",
    "/contact": "contact.html",
    "/private/notes": "private-notes.html",
    "/robots.txt": "robots.txt",
    "/sitemap.xml": "sitemap.xml",
    "/index.html": "index.html",  # duplicate content under a second URL
}
REDIRECTS: dict[str, str] = {"/old-about": "/about", "/away": "https://other-site.example.org/"}


def _ctype(name: str) -> str:
    if name.endswith(".txt"):
        return "text/plain; charset=utf-8"
    if name.endswith(".xml"):
        return "application/xml"
    return "text/html; charset=utf-8"


@dataclass
class Site:
    base: str = "http://portfolio.test"
    overrides: dict[str, str] = field(default_factory=dict)  # path -> raw html (for synthetic leaks)
    requests: list[str] = field(default_factory=list)

    def respond(self, path: str) -> tuple[int, dict[str, str], bytes]:
        self.requests.append(path)
        if path in REDIRECTS:
            return 301, {"location": REDIRECTS[path]}, b""
        if path in self.overrides:
            return 200, {"content-type": "text/html; charset=utf-8"}, self.overrides[path].encode()
        name = ROUTES.get(path)
        if name is None:
            return 404, {"content-type": "text/html"}, b"<h1>Not found</h1>"
        body = (FIXTURES / name).read_text(encoding="utf-8").replace("{{BASE}}", self.base)
        return 200, {"content-type": _ctype(name)}, body.encode()

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host != urlsplit(self.base).hostname:
                return httpx.Response(599, text="test transport refuses other hosts")
            status, headers, body = self.respond(request.url.path)
            return httpx.Response(status, headers=headers, content=body)

        return httpx.MockTransport(handler)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=self.transport(), follow_redirects=False)


class LocalServer:
    """A real HTTP server on 127.0.0.1 serving a :class:`Site` or a directory handler."""

    def __init__(self, handler_cls: type[BaseHTTPRequestHandler]) -> None:
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self) -> LocalServer:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def site_handler(site: Site) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            status, headers, body = site.respond(urlsplit(self.path).path)
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    return Handler


@dataclass
class MapSite:
    """A synthetic site from a path -> body mapping (str bodies are HTML, utf-8).

    ``headers`` adds per-path response headers; values in ``bodies`` may also
    be ``(status, headers, bytes)`` tuples for full control.
    """

    bodies: dict[str, object]
    base: str = "http://map.test"
    headers: dict[str, dict[str, str]] = field(default_factory=dict)
    requests: list[str] = field(default_factory=list)

    def respond(self, path: str) -> tuple[int, dict[str, str], bytes]:
        self.requests.append(path)
        value = self.bodies.get(path)
        if value is None:
            if path == "/robots.txt":
                return 404, {}, b""
            return 404, {"content-type": "text/html"}, b"<h1>Not found</h1>"
        if isinstance(value, tuple):
            return value  # type: ignore[return-value]
        ctype = "application/xml" if path.endswith(".xml") else "text/html; charset=utf-8"
        body = str(value).replace("{{BASE}}", self.base).encode()
        return 200, {"content-type": ctype, **self.headers.get(path, {})}, body

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host != urlsplit(self.base).hostname:
                return httpx.Response(599, text="test transport refuses other hosts")
            target = request.url.path + (f"?{request.url.query.decode()}" if request.url.query else "")
            status, headers, body = self.respond(target if target in self.bodies else request.url.path)
            return httpx.Response(status, headers=headers, content=body)

        return httpx.MockTransport(handler)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=self.transport(), follow_redirects=False)
