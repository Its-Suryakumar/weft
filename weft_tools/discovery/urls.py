"""URL normalisation, crawl scope and page-id derivation."""

from __future__ import annotations

import fnmatch
import hashlib
import posixpath
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlsplit, urlunsplit

_DEFAULT_PORTS = {"http": 80, "https": 443}
_STRIP_EXTENSIONS = (".html", ".htm", ".php", ".asp", ".aspx")
_ID_INVALID = re.compile(r"[^a-z0-9._-]+")


def normalize_url(url: str, base: str | None = None, drop_params: list[str] | None = None) -> str | None:
    """Return a canonical absolute http(s) URL, or ``None`` if the URL is not crawlable.

    - resolves relative references against ``base``
    - lower-cases scheme and host, removes default ports, userinfo and fragments
    - resolves dot segments; a trailing slash is kept, because servers treat
      ``/docs`` and ``/docs/`` as different resources (and often redirect one
      to the other)
    - removes tracking parameters and sorts the remaining query parameters
    """
    url = url.strip()
    if not url:
        return None
    if base:
        url = urljoin(base, url)
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        return None
    host = parts.hostname.lower().rstrip(".")
    netloc = host if port in (None, _DEFAULT_PORTS[scheme]) else f"{host}:{port}"

    path = parts.path or "/"
    trailing = path.endswith("/") or path.endswith("/.") or path.endswith("/..")
    path = posixpath.normpath(path) if path != "/" else "/"
    if not path.startswith("/"):
        path = "/" + path
    path = re.sub(r"/{2,}", "/", path)
    path = quote(unquote(path), safe="/:@!$&'()*+,;=-._~%")
    if trailing and not path.endswith("/"):
        path += "/"

    patterns = drop_params or []
    query_items = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not any(fnmatch.fnmatchcase(k.lower(), p) for p in patterns)
    ]
    query = urlencode(sorted(query_items))
    return urlunsplit((scheme, netloc, path, query, ""))


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


@dataclass
class CrawlScope:
    """Same-host scope with optional include/exclude path globs.

    Scheme is not part of the scope (http and https of the same host are in
    scope), but host and port are: other hosts, including subdomains, are out
    of scope by default. This also prevents redirect-based SSRF to other hosts.
    """

    host: str
    port: int | None
    include: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)

    @classmethod
    def for_site(cls, site_url: str, include: list[str] | None = None, exclude: list[str] | None = None) -> CrawlScope:
        parts = urlsplit(site_url)
        port = parts.port if parts.port not in (None, _DEFAULT_PORTS.get(parts.scheme)) else None
        return cls(host=(parts.hostname or "").lower(), port=port, include=include or [], exclude=exclude or [])

    def same_site(self, url: str) -> bool:
        parts = urlsplit(url)
        port = parts.port if parts.port not in (None, _DEFAULT_PORTS.get(parts.scheme)) else None
        return (parts.hostname or "").lower() == self.host and port == self.port

    def allows(self, url: str) -> tuple[bool, str]:
        if not self.same_site(url):
            return False, "out_of_scope_host"
        path = urlsplit(url).path or "/"
        if self.include and not any(fnmatch.fnmatchcase(path, p) for p in self.include):
            return False, "not_included"
        if any(fnmatch.fnmatchcase(path, p) for p in self.exclude):
            return False, "excluded"
        return True, "ok"


def page_id_for(url: str) -> str:
    """Derive a stable, filesystem-safe page id from a URL path.

    ``/`` -> ``home``; ``/projects/project-a.html`` -> ``projects/project-a``;
    query strings get a short hash suffix so distinct URLs keep distinct ids.
    """
    parts = urlsplit(url)
    path = unquote(parts.path or "/").lower()
    for ext in _STRIP_EXTENSIONS:
        if path.endswith(ext):
            path = path[: -len(ext)]
            break
    segments = [s for s in path.split("/") if s]
    if segments and segments[-1] in ("index", "default"):
        segments.pop()
    clean = []
    for seg in segments:
        seg = _ID_INVALID.sub("-", seg).strip("-._")
        if seg:
            clean.append(seg[:80])
    page_id = "/".join(clean) or "home"
    if parts.query:
        page_id += "-q" + hashlib.sha256(parts.query.encode()).hexdigest()[:8]
    return page_id


def redact_url(url: str) -> str:
    """Hide query values that may carry credentials when a URL is logged or reported."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<invalid-url>"
    netloc = parts.hostname or ""
    if parts.port:
        netloc += f":{parts.port}"
    if parts.username or parts.password:
        netloc = "***@" + netloc
    query = "&".join(f"{k}=***" for k, _ in parse_qsl(parts.query, keep_blank_values=True))
    return urlunsplit((parts.scheme, netloc, parts.path, query, ""))
