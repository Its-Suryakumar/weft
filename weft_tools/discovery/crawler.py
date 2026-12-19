"""Polite, scope-limited HTTP crawler.

Design notes:
- Synchronous and single-connection on purpose: simple, polite and
  deterministic. Throughput is not a v0.1 goal.
- Redirects are followed manually so every hop is checked against scope and
  robots.txt before it is requested.
- Response bodies are streamed and capped at ``max_response_bytes``.
- Publisher signals are honoured: robots.txt, ``<meta name="robots">`` and
  ``X-Robots-Tag`` (``noindex`` pages are excluded, ``nofollow`` links are not followed).
"""

from __future__ import annotations

import codecs
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx
from bs4 import BeautifulSoup
from bs4.dammit import EncodingDetector
from defusedxml import ElementTree as SafeET

from weft_tools.config import CrawlConfig
from weft_tools.discovery.robots import RobotsPolicy
from weft_tools.discovery.urls import CrawlScope, normalize_url, redact_url
from weft_tools.extraction.attrs import attr_str

log = logging.getLogger(__name__)

HTML_TYPES = ("text/html", "application/xhtml+xml")
_MAX_SITEMAPS = 50
#: Upper bound for robots.txt ``Crawl-delay`` (seconds); a larger value would stall the crawl.
MAX_CRAWL_DELAY = 60.0


@dataclass
class FetchResult:
    requested_url: str
    final_url: str
    status: int | None
    headers: dict[str, str]
    body: bytes
    fetched_at: datetime
    error: str | None = None

    @property
    def content_type(self) -> str | None:
        ctype = self.headers.get("content-type")
        return ctype.split(";")[0].strip().lower() if ctype else None

    @property
    def encoding(self) -> str:
        """Character encoding: HTTP header, then byte-order mark, then ``<meta charset>``, else UTF-8."""
        ctype = self.headers.get("content-type", "")
        candidates: list[str | None] = []
        if "charset=" in ctype:
            candidates.append(ctype.split("charset=")[-1].split(";")[0].strip().strip("'\""))
        _, bom_encoding = EncodingDetector.strip_byte_order_mark(self.body)
        candidates.append(bom_encoding)
        candidates.append(EncodingDetector.find_declared_encoding(self.body[:4096], is_html=True))
        for candidate in candidates:
            if not candidate:
                continue
            try:
                return codecs.lookup(candidate).name
            except LookupError:
                continue
        return "utf-8"

    def text(self) -> str:
        return decode_body(self.body, self.encoding)


def decode_body(body: bytes, encoding: str) -> str:
    """Decode with a known-good codec, never raising: undecodable bytes become U+FFFD."""
    try:
        text = body.decode(encoding, errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")
    return text.lstrip("\ufeff")


@dataclass
class SkippedUrl:
    url: str
    reason: str


@dataclass
class CrawlResult:
    start_url: str
    pages: list[FetchResult] = field(default_factory=list)
    skipped: list[SkippedUrl] = field(default_factory=list)
    robots_status: str = "unknown"
    sitemaps: list[str] = field(default_factory=list)
    noindex: list[str] = field(default_factory=list)
    #: ``<lastmod>`` values from the sitemap, by normalised URL (unvalidated strings).
    sitemap_lastmod: dict[str, str] = field(default_factory=dict)
    #: robots.txt Crawl-delay that was capped at MAX_CRAWL_DELAY, if any.
    crawl_delay_capped: float | None = None


class Crawler:
    def __init__(
        self,
        site_url: str,
        config: CrawlConfig,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.start_url = normalize_url(site_url, drop_params=config.drop_query_params) or site_url
        self.scope = CrawlScope.for_site(self.start_url, config.include, config.exclude)
        self._owns_client = client is None
        self.client = client or httpx.Client(
            timeout=config.timeout_seconds,
            follow_redirects=False,
            headers={"User-Agent": config.user_agent},
        )
        self._sleep = sleep
        self._last_request: float | None = None
        self._min_interval = 1.0 / config.requests_per_second
        self.robots: RobotsPolicy = RobotsPolicy.ignored(config.user_agent)
        self._crawl_delay = 0.0
        #: The Crawl-delay robots.txt asked for, when it exceeded :data:`MAX_CRAWL_DELAY`.
        self.crawl_delay_capped: float | None = None

    # ------------------------------------------------------------------ public

    def crawl(self) -> CrawlResult:
        result = CrawlResult(start_url=self.start_url)
        try:
            self._load_robots()
            result.robots_status = self.robots.status
            result.crawl_delay_capped = self.crawl_delay_capped
            if self.robots.status == "unreachable":
                log.warning("robots.txt unreachable; RFC 9309 requires treating the site as disallowed")

            queue: deque[tuple[str, int]] = deque()
            seen: set[str] = set()

            def enqueue(url: str | None, depth: int) -> None:
                if url and url not in seen:
                    seen.add(url)
                    queue.append((url, depth))

            enqueue(self.start_url, 0)
            for seed in self.config.seed_urls:
                enqueue(normalize_url(seed, base=self.start_url, drop_params=self.config.drop_query_params), 0)
            if self.config.use_sitemap:
                for url in self._sitemap_urls(result):
                    enqueue(url, 1)

            while queue and len(result.pages) < self.config.max_pages:
                url, depth = queue.popleft()
                fetched = self._fetch_page(url, result)
                if fetched is None:
                    continue
                final = normalize_url(fetched.final_url, drop_params=self.config.drop_query_params) or url
                if final != url:
                    if final in seen and final != url:
                        result.skipped.append(SkippedUrl(redact_url(url), "duplicate_after_redirect"))
                        continue
                    seen.add(final)
                html = fetched.text()
                soup = BeautifulSoup(html, "html.parser")
                directives = _robots_directives(soup, fetched.headers)
                if "noindex" in directives or "none" in directives:
                    result.noindex.append(final)
                else:
                    result.pages.append(fetched)
                if depth < self.config.max_depth and "nofollow" not in directives and "none" not in directives:
                    for link in _extract_hrefs(soup, final):
                        norm = normalize_url(link, drop_params=self.config.drop_query_params)
                        if norm and self.scope.same_site(norm):
                            enqueue(norm, depth + 1)
            if queue:
                result.skipped.extend(SkippedUrl(redact_url(u), "max_pages_reached") for u, _ in queue)
        finally:
            if self._owns_client:
                self.client.close()
        return result

    # ------------------------------------------------------------------ internals

    def _throttle(self) -> None:
        delay = max(self._min_interval, self._crawl_delay)
        if self._last_request is not None:
            wait = delay - (time.monotonic() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = time.monotonic()

    def _get(self, url: str) -> FetchResult:
        """Single GET without following redirects, with a streamed size cap."""
        self._throttle()
        fetched_at = datetime.now(UTC)
        try:
            with self.client.stream("GET", url, follow_redirects=False) as resp:
                chunks: list[bytes] = []
                size = 0
                for chunk in resp.iter_bytes():
                    size += len(chunk)
                    if size > self.config.max_response_bytes:
                        return FetchResult(url, url, resp.status_code, dict(resp.headers), b"", fetched_at, "too_large")
                    chunks.append(chunk)
                return FetchResult(url, url, resp.status_code, dict(resp.headers), b"".join(chunks), fetched_at)
        except httpx.HTTPError as exc:
            return FetchResult(url, url, None, {}, b"", fetched_at, f"network_error:{type(exc).__name__}")

    def _fetch_with_redirects(self, url: str, result: CrawlResult) -> FetchResult | None:
        current = url
        chain: set[str] = set()
        for _ in range(self.config.max_redirects + 1):
            if current in chain:
                result.skipped.append(SkippedUrl(redact_url(url), "redirect_loop"))
                return None
            chain.add(current)
            allowed, reason = self.scope.allows(current)
            if not allowed:
                result.skipped.append(SkippedUrl(redact_url(current), reason))
                return None
            if self.config.respect_robots and not self.robots.can_fetch(current):
                result.skipped.append(SkippedUrl(redact_url(current), "robots_disallowed"))
                return None
            resp = self._get(current)
            if resp.status in (301, 302, 303, 307, 308) and "location" in resp.headers:
                nxt = normalize_url(resp.headers["location"], base=current, drop_params=self.config.drop_query_params)
                if nxt is None:
                    result.skipped.append(SkippedUrl(redact_url(current), "invalid_redirect"))
                    return None
                current = nxt
                continue
            resp.requested_url = url
            resp.final_url = current
            return resp
        result.skipped.append(SkippedUrl(redact_url(url), "too_many_redirects"))
        return None

    def _fetch_page(self, url: str, result: CrawlResult) -> FetchResult | None:
        resp = self._fetch_with_redirects(url, result)
        if resp is None:
            return None
        if resp.error:
            result.skipped.append(SkippedUrl(redact_url(url), resp.error))
            return None
        if resp.status != 200:
            result.skipped.append(SkippedUrl(redact_url(url), f"http_{resp.status}"))
            return None
        if resp.content_type not in HTML_TYPES:
            result.skipped.append(SkippedUrl(redact_url(url), f"non_html:{resp.content_type}"))
            return None
        return resp

    def _load_robots(self) -> None:
        if not self.config.respect_robots:
            self.robots = RobotsPolicy.ignored(self.config.user_agent)
            return
        robots_url = normalize_url("/robots.txt", base=self.start_url) or ""
        resp = self._get(robots_url)
        # Follow at most a few same-site redirects for robots.txt itself.
        hops = 0
        while resp.status in (301, 302, 307, 308) and "location" in resp.headers and hops < 5:
            nxt = normalize_url(resp.headers["location"], base=resp.final_url)
            if not nxt or not self.scope.same_site(nxt):
                break
            resp = self._get(nxt)
            hops += 1
        status = None if resp.error and resp.error.startswith("network_error") else resp.status
        self.robots = RobotsPolicy.from_response(self.config.user_agent, status, resp.text() if resp.body else "")
        requested = self.robots.crawl_delay() or 0.0
        if requested > MAX_CRAWL_DELAY:
            log.warning("robots.txt Crawl-delay %.0fs capped at %.0fs", requested, MAX_CRAWL_DELAY)
            self.crawl_delay_capped = requested
        self._crawl_delay = min(requested, MAX_CRAWL_DELAY)

    def _sitemap_urls(self, result: CrawlResult) -> list[str]:
        candidates = list(self.robots.sitemaps) or [normalize_url("/sitemap.xml", base=self.start_url) or ""]
        urls: list[str] = []
        visited: set[str] = set()
        pending = [(c, 0) for c in candidates if c]
        while pending and len(visited) < _MAX_SITEMAPS:
            sm_url, level = pending.pop(0)
            sm_url = normalize_url(sm_url, base=self.start_url) or ""
            if not sm_url or sm_url in visited:
                continue
            visited.add(sm_url)
            resp = self._fetch_with_redirects(sm_url, result)
            if resp is None or resp.status != 200 or resp.error or not resp.body:
                continue
            try:
                root = SafeET.fromstring(resp.body)
            except Exception:  # defusedxml raises on entity attacks; malformed XML too
                result.skipped.append(SkippedUrl(redact_url(sm_url), "invalid_sitemap"))
                continue
            result.sitemaps.append(redact_url(sm_url))
            tag = root.tag.rsplit("}", 1)[-1]
            locs = [el.text.strip() for el in root.iter() if el.tag.rsplit("}", 1)[-1] == "loc" and el.text]
            if tag == "sitemapindex" and level < 2:
                pending.extend((loc, level + 1) for loc in locs)
            elif tag == "urlset":
                for entry in root:
                    fields = {child.tag.rsplit("}", 1)[-1]: (child.text or "").strip() for child in entry}
                    norm = normalize_url(fields.get("loc", ""), drop_params=self.config.drop_query_params)
                    if norm and self.scope.same_site(norm):
                        urls.append(norm)
                        if fields.get("lastmod"):
                            result.sitemap_lastmod.setdefault(norm, fields["lastmod"][:64])
        return urls[: self.config.max_pages * 2]


def _robots_directives(soup: BeautifulSoup, headers: dict[str, str]) -> set[str]:
    values: list[str] = []
    for meta in soup.find_all("meta", attrs={"name": True}):
        if attr_str(meta, "name").lower() in ("robots", "weft"):
            values.append(attr_str(meta, "content"))
    header = headers.get("x-robots-tag")
    if header:
        values.append(header)
    return {v.strip().lower() for value in values for v in value.split(",") if v.strip()}


def _extract_hrefs(soup: BeautifulSoup, base_url: str) -> list[str]:
    base_tag = soup.find("base", href=True)
    base = normalize_url(attr_str(base_tag, "href"), base=base_url) if base_tag else None
    hrefs = []
    for a in soup.find_all("a", href=True):
        rel = {r.lower() for r in (a.get("rel") or [])}
        if "nofollow" in rel:
            continue
        href = attr_str(a, "href")
        if href.startswith(("mailto:", "tel:", "javascript:", "data:")):
            continue
        hrefs.append(normalize_url(href, base=base or base_url) or "")
    return [h for h in hrefs if h]
