"""Multi-page validation harness: build a WEFT representation of a site and measure it.

Usage (static directory, served on 127.0.0.1 for the duration of the run)::

    python benchmarks/site_validation/run.py --site mkdocs-click --dir /path/to/built/site \
        --content-selector 'div[role=main]' --out results/

Usage (live site; only for sites you own or are authorised to process)::

    python benchmarks/site_validation/run.py --site portfolio --url https://example.com \
        --content-selector main --authorised --out results/

Metrics per run (see docs/test-runs/README.md):

- discovery: pages fetched, extracted, skipped (by reason), duplicates, noindex, warnings
- text fidelity: share of visible text fragments (and characters) inside the
  *reference content region* that appear in the WEFT page; also over all
  visible text, chrome included, for context
- hierarchy fidelity: headings of the reference region found in the WEFT
  outline, level agreement, order agreement (LCS)
- links: internal links in the reference region whose WEFT link resolves to a
  page in the representation, when the target page was crawled
- navigation: entries and how many resolve to a page or section
- crawl duration

The reference content region is a CSS selector chosen by a human from the
site's template, independent of WEFT's own content-root logic, so WEFT is
not graded by its own rules.
"""

from __future__ import annotations

import argparse
import functools
import json
import sys
import threading
import time
from collections import Counter
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from weft_tools import Weft
from weft_tools.config import WeftConfig
from weft_tools.discovery.urls import normalize_url
from weft_tools.extraction.html import is_hidden

NON_TEXT = ("script", "style", "noscript", "template", "svg", "head", "title", "meta", "link")


# ------------------------------------------------------------------ reference (ground truth) side


def visible_fragments(root: Tag) -> list[str]:
    """Visible text nodes under ``root``: hidden elements, scripts and comments excluded."""
    out: list[str] = []
    for node in root.find_all(string=True):
        if isinstance(node, Comment) or not isinstance(node, NavigableString):
            continue
        parent = node.parent
        skip = False
        while parent is not None and parent is not root.parent:
            if isinstance(parent, Tag) and (parent.name in NON_TEXT or is_hidden(parent)):
                skip = True
                break
            parent = parent.parent
        text = " ".join(str(node).split())
        if not skip and text:
            out.append(text)
    return out


def reference_headings(root: Tag) -> list[tuple[int, str]]:
    out = []
    for h in root.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        if any(is_hidden(p) for p in [h, *h.parents] if isinstance(p, Tag)):
            continue
        # Drop permalink glyphs that generators append to headings.
        for a in h.find_all("a", class_=["headerlink", "anchor", "headeranchor-link"]):
            a.extract()
        # Join without separators: headings are inline content ("<code>x</code>," must stay "x,").
        text = " ".join(h.get_text("").split()).rstrip("¶#").strip()
        if text:
            out.append((int(h.name[1]), text))
    return out


# ------------------------------------------------------------------ WEFT side


def page_texts(page: dict[str, Any]) -> tuple[str, list[tuple[int, str]]]:
    texts: list[str] = []
    headings: list[tuple[int, str]] = []

    def lists(block: dict[str, Any]) -> None:
        subs = block.get("sublists") or []
        for i, item in enumerate(block["items"]):
            texts.append(item)
            for sub in subs[i] if i < len(subs) else []:
                lists(sub)

    def walk(sections: list[dict[str, Any]]) -> None:
        for s in sections:
            if s.get("heading"):
                texts.append(s["heading"])
                headings.append((s["level"], s["heading"]))
            for b in s["blocks"]:
                if b["type"] in ("paragraph", "quote", "code"):
                    texts.append(b["text"])
                elif b["type"] == "list":
                    lists(b)
                elif b["type"] == "table":
                    texts.extend([b.get("caption") or "", *b["headers"], *(c for r in b["rows"] for c in r)])
                    texts.extend(c for r in b.get("header_rows", []) for c in r)
                elif b["type"] == "image":
                    texts.extend([b.get("alt") or "", b.get("caption") or ""])
            walk(s["sections"])

    walk(page["sections"])
    return " ".join(" ".join(t.split()) for t in texts if t), headings


def _lcs(a: list[str], b: list[str]) -> int:
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b):
            cur.append(prev[j] + 1 if x == y else max(prev[j + 1], cur[j]))
        prev = cur
    return prev[-1]


def measure_page(raw_html: str, page: dict[str, Any], content_selector: str) -> dict[str, Any]:
    soup = BeautifulSoup(raw_html, "html.parser")
    body = soup.find("body") or soup
    region = soup.select_one(content_selector) or body
    weft_text, weft_headings = page_texts(page)

    def coverage(fragments: list[str]) -> dict[str, Any]:
        hit = [f for f in fragments if f in weft_text]
        chars = sum(len(f) for f in fragments)
        return {
            "fragments": len(fragments),
            "fragments_found": len(hit),
            "chars": chars,
            "chars_found": sum(len(f) for f in hit),
            "missing_examples": [f for f in fragments if f not in weft_text][:8],
        }

    ref_heads = reference_headings(region)
    weft_head_texts = [t for _, t in weft_headings]
    matched = [(lvl, t) for lvl, t in ref_heads if t in weft_head_texts]
    weft_levels = dict((t, lvl) for lvl, t in reversed(weft_headings))
    level_ok = sum(1 for lvl, t in matched if weft_levels.get(t) == lvl)
    return {
        "content": coverage(visible_fragments(region)),
        "all_visible": coverage(visible_fragments(body)),
        "headings": {
            "reference": len(ref_heads),
            "found": len(matched),
            "level_match": level_ok,
            "order_lcs": _lcs([t for _, t in ref_heads], weft_head_texts),
            "missing_examples": [t for _, t in ref_heads if t not in weft_head_texts][:5],
        },
        "region_found": soup.select_one(content_selector) is not None,
    }


def internal_link_accuracy(raw_html: str, page_url: str, page: dict[str, Any], content_selector: str,
                           crawled: set[str]) -> dict[str, int]:
    soup = BeautifulSoup(raw_html, "html.parser")
    region = soup.select_one(content_selector) or soup
    host = urlsplit(page_url).netloc
    expected = set()
    for a in region.find_all("a", href=True):
        url = normalize_url(str(a["href"]), base=page_url)
        if url and urlsplit(url).netloc == host and url in crawled and url != normalize_url(page_url):
            expected.add(url)
    resolved = {link["url"] for link in page["links"] if link.get("target_page_id")}
    return {"expected": len(expected), "resolved": len(expected & resolved)}


# ------------------------------------------------------------------ run


def serve_directory(directory: Path, port: int) -> ThreadingHTTPServer:
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

    handler = functools.partial(Quiet, directory=str(directory))
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def run(site: str, base_url: str, content_selector: str, out_dir: Path, work_dir: Path,
        config_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg_data: dict[str, Any] = {"site": {"url": base_url}, "crawl": {"requests_per_second": 20, "max_pages": 500}}
    for key, value in (config_overrides or {}).items():
        cfg_data[key] = {**cfg_data.get(key, {}), **value}
    weft = Weft(config=WeftConfig.model_validate(cfg_data), base_dir=work_dir)
    t0 = time.perf_counter()
    crawl = weft.discover()
    t1 = time.perf_counter()
    build = weft.generate()
    t2 = time.perf_counter()
    validation = weft.validate()
    report = weft.security_scan()

    record = json.loads((weft.workspace / "build.json").read_text())
    source_by_sha = {s["source_sha256"]: s for s in record["sources"]}
    site_map = json.loads((weft.output_dir / ".well-known/weft/site-map.json").read_text())
    crawled = {normalize_url(p.final_url) for p in crawl.pages}
    pages: list[dict[str, Any]] = []
    totals: Counter[str] = Counter()
    for entry in site_map["pages"]:
        page = json.loads((weft.output_dir / ".well-known/weft" / entry["href"]).read_text())
        src = source_by_sha[page["source"]["source_sha256"]]
        raw = (weft.workspace / src["source_file"]).read_bytes().decode(src.get("encoding") or "utf-8", "replace")
        m = measure_page(raw, page, content_selector)
        m["links"] = internal_link_accuracy(raw, page["source"]["url"], page, content_selector, crawled)
        m["id"] = page["id"]
        m["url"] = page["url"]
        pages.append(m)
        for scope in ("content", "all_visible"):
            for k in ("fragments", "fragments_found", "chars", "chars_found"):
                totals[f"{scope}.{k}"] += m[scope][k]
        for k in ("reference", "found", "level_match", "order_lcs"):
            totals[f"headings.{k}"] += m["headings"][k]
        totals["links.expected"] += m["links"]["expected"]
        totals["links.resolved"] += m["links"]["resolved"]
        totals["region_missing"] += 0 if m["region_found"] else 1

    def pct(a: str, b: str) -> float | None:
        return round(100 * totals[a] / totals[b], 1) if totals[b] else None

    nav = site_map["navigation"]
    summary = {
        "site": site,
        "base_url": base_url,
        "content_selector": content_selector,
        "discovery": {
            "fetched": len(crawl.pages) + len(crawl.noindex),
            "extracted": build.page_count,
            "skipped": dict(Counter(s.reason for s in crawl.skipped)),
            "noindex": len(crawl.noindex),
            "duplicates": len(build.duplicates),
            "excluded": len(build.excluded),
            "warnings": dict(Counter(w["warning"] for w in build.warnings)),
            "robots": crawl.robots_status,
            "sitemaps": len(crawl.sitemaps),
        },
        "timing_seconds": {"crawl": round(t1 - t0, 2), "generate": round(t2 - t1, 2)},
        "text_fidelity": {
            "content_fragments_pct": pct("content.fragments_found", "content.fragments"),
            "content_chars_pct": pct("content.chars_found", "content.chars"),
            "all_visible_chars_pct": pct("all_visible.chars_found", "all_visible.chars"),
            "content_chars": totals["content.chars"],
        },
        "hierarchy_fidelity": {
            "headings_reference": totals["headings.reference"],
            "headings_found_pct": pct("headings.found", "headings.reference"),
            "level_match_pct": pct("headings.level_match", "headings.found"),
            "order_pct": pct("headings.order_lcs", "headings.reference"),
        },
        "links": {"internal_expected": totals["links.expected"], "resolved_pct": pct("links.resolved", "links.expected")},
        "navigation": {
            "entries": len(nav),
            "resolved_to_page": sum(1 for n in nav if n.get("page_id")),
            "resolved_to_section": sum(1 for n in nav if n.get("section_id")),
        },
        "pages_without_reference_region": totals["region_missing"],
        "validation_ok": validation.ok,
        "security": {"gate": report.gate.decision, "by_severity": report.summary["by_severity"]},
        "output_bytes": sum(p.stat().st_size for p in weft.output_dir.rglob("*.json")),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{site}.summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out_dir / f"{site}.pages.json").write_text(json.dumps(pages, indent=2, ensure_ascii=False) + "\n")
    return summary


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--site", required=True)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--dir", type=Path, help="Static site directory to serve on 127.0.0.1")
    src.add_argument("--url", help="Live site URL (requires --authorised)")
    ap.add_argument("--port", type=int, default=8900)
    ap.add_argument("--content-selector", required=True)
    ap.add_argument("--authorised", action="store_true", help="Confirm you may crawl the live site")
    ap.add_argument("--config", type=json.loads, default={}, help="JSON overrides for weft.yaml sections")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True, help="Working directory for the WEFT build")
    args = ap.parse_args(argv)
    if args.url and not args.authorised:
        print("refusing to crawl a live site without --authorised", file=sys.stderr)
        return 2
    server = None
    base = args.url
    if args.dir:
        server = serve_directory(args.dir, args.port)
        base = f"http://127.0.0.1:{args.port}/"
    try:
        summary = run(args.site, base, args.content_selector, args.out, args.work, args.config)
    finally:
        if server:
            server.shutdown()
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
