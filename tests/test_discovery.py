from __future__ import annotations

import httpx
import pytest
from conftest import make_config
from sitekit import Site

from weft_tools.discovery.crawler import Crawler
from weft_tools.discovery.robots import RobotsPolicy
from weft_tools.discovery.urls import CrawlScope, normalize_url, page_id_for, redact_url


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("HTTP://Example.COM:80/a/../b/./c/", "http://example.com/b/c/"),  # trailing slash is significant
        ("https://example.com/docs/", "https://example.com/docs/"),
        ("https://example.com/docs", "https://example.com/docs"),
        ("https://example.com:443/", "https://example.com/"),
        ("https://example.com", "https://example.com/"),
        ("https://user:pw@example.com/x#frag", "https://example.com/x"),
        ("https://example.com/p?b=2&utm_source=x&a=1", "https://example.com/p?a=1&b=2"),
        ("https://example.com//double//slash", "https://example.com/double/slash"),
        ("mailto:someone@example.com", None),
        ("javascript:alert(1)", None),
        ("ftp://example.com/file", None),
    ],
)
def test_normalize_url(raw, expected):
    assert normalize_url(raw, drop_params=["utm_*"]) == expected


def test_normalize_relative():
    assert normalize_url("../about", base="https://example.com/a/b") == "https://example.com/about"


def test_scope_same_host_only():
    scope = CrawlScope.for_site("https://example.com/", exclude=["/private/*"])
    assert scope.allows("http://example.com/x")[0]
    assert scope.allows("https://sub.example.com/x") == (False, "out_of_scope_host")
    assert scope.allows("https://example.com:8443/x") == (False, "out_of_scope_host")
    assert scope.allows("https://example.com/private/a") == (False, "excluded")


@pytest.mark.parametrize(
    ("url", "pid"),
    [
        ("https://e.com/", "home"),
        ("https://e.com/projects/Project-A.html", "projects/project-a"),
        ("https://e.com/about/index.html", "about"),
        ("https://e.com/My%20Page", "my-page"),
    ],
)
def test_page_id(url, pid):
    assert page_id_for(url) == pid


def test_page_id_query_suffix_is_stable():
    assert page_id_for("https://e.com/blog?page=2") == page_id_for("https://e.com/blog?page=2")
    assert page_id_for("https://e.com/blog?page=2") != page_id_for("https://e.com/blog?page=3")


def test_redact_url_hides_query_values_and_userinfo():
    out = redact_url("https://u:p@e.com/x?token=abcdef123&q=1")
    assert "abcdef123" not in out and "u:p" not in out and "token=***" in out


def test_robots_rfc9309_semantics():
    assert RobotsPolicy.from_response("Bot", 404, None).can_fetch("https://e.com/x")
    assert not RobotsPolicy.from_response("Bot", 503, None).can_fetch("https://e.com/x")
    assert not RobotsPolicy.from_response("Bot", None, None).can_fetch("https://e.com/x")
    parsed = RobotsPolicy.from_response("Bot", 200, "User-agent: *\nDisallow: /private/\n")
    assert parsed.can_fetch("https://e.com/ok") and not parsed.can_fetch("https://e.com/private/a")


def _crawl(site: Site, **crawl):
    cfg = make_config(site.base, crawl={"requests_per_second": 20, **crawl})
    return Crawler(cfg.site.url, cfg.crawl, client=site.client(), sleep=lambda s: None).crawl()


def test_crawl_respects_robots_and_scope(site):
    result = _crawl(site, seed_urls=["/old-about", "/away"])
    urls = {p.final_url for p in result.pages}
    assert "http://portfolio.test/projects/project-a" in urls
    assert "/private/notes" not in site.requests, "robots-disallowed URL must never be requested"
    reasons = {s.reason for s in result.skipped}
    assert {"robots_disallowed", "out_of_scope_host", "duplicate_after_redirect"} <= reasons
    assert result.robots_status == "parsed"


def test_crawl_drops_tracking_params(site):
    urls = {p.final_url for p in _crawl(site).pages}
    assert "http://portfolio.test/projects/project-b" in urls
    assert not any("utm_" in u for u in urls)


def test_crawl_max_pages(site):
    result = _crawl(site, max_pages=2)
    assert len(result.pages) == 2
    assert any(s.reason == "max_pages_reached" for s in result.skipped)


def test_crawl_unreachable_robots_disallows_everything():
    site = Site()
    original = site.respond
    site.respond = lambda path: (503, {}, b"") if path == "/robots.txt" else original(path)  # type: ignore[method-assign]
    result = _crawl(site)
    assert result.robots_status == "unreachable"
    assert result.pages == []


def test_crawl_noindex_and_nofollow():
    site = Site(
        overrides={
            "/": '<html><head><meta name="robots" content="noindex"></head><body><a href="/about">a</a></body></html>',
            "/about": '<html><head><meta name="robots" content="nofollow"></head><body><main><h1>A</h1>'
            '<a href="/contact">c</a></main></body></html>',
        }
    )
    result = _crawl(site, use_sitemap=False)
    urls = {p.final_url for p in result.pages}
    assert "http://portfolio.test/" not in urls and "http://portfolio.test/" in result.noindex
    assert "http://portfolio.test/about" in urls
    assert "/contact" not in site.requests


def test_crawl_response_size_cap():
    site = Site(overrides={"/": "<html><body>" + "x" * 50_000 + "</body></html>"})
    result = _crawl(site, max_response_bytes=10_000, use_sitemap=False)
    assert any(s.reason == "too_large" for s in result.skipped)


def test_sitemap_entity_expansion_is_rejected():
    bomb = (
        '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>&lol2;</loc></url></urlset>'
    )
    site = Site()
    original = site.respond
    site.respond = lambda p: (200, {"content-type": "application/xml"}, bomb.encode()) if p == "/sitemap.xml" else original(p)  # type: ignore[method-assign]
    result = _crawl(site)
    assert any(s.reason == "invalid_sitemap" for s in result.skipped)
    assert result.pages  # crawl continues via links


def test_crawl_network_errors_are_recorded():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        raise httpx.ConnectError("boom")

    cfg = make_config("http://down.test")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = Crawler(cfg.site.url, cfg.crawl, client=client, sleep=lambda s: None).crawl()
    assert result.pages == []
    assert any(s.reason.startswith("network_error") for s in result.skipped)


def test_rate_limit_sleeps_between_requests(site):
    sleeps: list[float] = []
    cfg = make_config(site.base, crawl={"requests_per_second": 1, "max_pages": 2, "use_sitemap": False})
    Crawler(cfg.site.url, cfg.crawl, client=site.client(), sleep=sleeps.append).crawl()
    assert sleeps and all(0 < s <= 1.0 for s in sleeps)
