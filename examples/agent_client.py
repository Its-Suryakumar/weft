"""An independent, deterministic agent that consumes a WEFT representation.

It deliberately does not import the ``weft_tools`` package: it knows only a site's
base URL and the published discovery convention (``/.well-known/weft.json``).
It uses only the Python standard library.

What it does:
1. discovers the manifest and resolves resource links per RFC 3986
2. verifies the site-map digest advertised in the manifest
3. answers a question by keyword-matching page titles and section headings,
   then returns the original section text with source attribution

It treats all content as untrusted data: nothing it reads is executed or
followed as an instruction.

Usage::

    python examples/agent_client.py http://127.0.0.1:8765 "Where did Jane study?"
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import urllib.request
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

WELL_KNOWN = "/.well-known/weft.json"
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {
    "the",
    "a",
    "an",
    "is",
    "are",
    "of",
    "to",
    "in",
    "on",
    "and",
    "what",
    "where",
    "who",
    "did",
    "does",
    "how",
    "which",
    "for",
    "with",
    "about",
    "me",
    "tell",
    "her",
    "his",
    "their",
    "jane",
    "doe",
}


@dataclass
class Answer:
    question: str
    page_id: str
    section_heading: str | None
    text: str
    source_url: str
    requests_made: int
    bytes_downloaded: int


MAX_DOCUMENT_BYTES = 10_000_000


def _origin(url: str) -> tuple[str, str, int | None]:
    parts = urlsplit(url)
    return parts.scheme.lower(), (parts.hostname or "").lower(), parts.port


class WeftClient:
    def __init__(self, base_url: str, opener: urllib.request.OpenerDirector | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        # An explicit opener without proxies keeps local tests independent of environment proxy settings.
        self.opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.requests_made = 0
        self.bytes_downloaded = 0

    def _get(self, url: str) -> bytes:
        # A published index is untrusted input: follow only http(s) links on the
        # manifest's own origin (no file://, no other hosts) and cap the size.
        if _origin(url) != _origin(self.base_url) or urlsplit(url).scheme not in ("http", "https"):
            raise ValueError(f"refusing to follow a link outside {_origin(self.base_url)}: {url}")
        headers = {"Accept": "application/json", "User-Agent": "weft-example-agent/0.1"}
        req = urllib.request.Request(url, headers=headers)  # noqa: S310 - scheme and origin checked above
        with self.opener.open(req, timeout=10) as resp:
            data = resp.read(MAX_DOCUMENT_BYTES + 1)
        if len(data) > MAX_DOCUMENT_BYTES:
            raise ValueError(f"document larger than {MAX_DOCUMENT_BYTES} bytes: {url}")
        self.requests_made += 1
        self.bytes_downloaded += len(data)
        return data

    def discover(self) -> tuple[str, dict]:
        manifest_url = self.base_url + WELL_KNOWN
        manifest = json.loads(self._get(manifest_url))
        if manifest.get("type") != "manifest":
            raise ValueError("not a WEFT manifest")
        return manifest_url, manifest

    def site_map(self) -> tuple[str, dict, dict]:
        manifest_url, manifest = self.discover()
        ref = manifest["resources"]["site_map"]
        sm_url = urljoin(manifest_url, ref["href"])
        raw = self._get(sm_url)
        if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
            raise ValueError("site-map digest does not match the manifest")
        return sm_url, manifest, json.loads(raw)

    def page(self, sm_url: str, entry: dict) -> dict:
        raw = self._get(urljoin(sm_url, entry["href"]))
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError(f"page digest mismatch for {entry['id']}")
        return json.loads(raw)

    def answer(self, question: str) -> Answer:
        terms = {w for w in _WORD.findall(question.lower()) if w not in _STOP}
        sm_url, _, site_map = self.site_map()

        def score(text: str | None) -> int:
            return len(terms & set(_WORD.findall((text or "").lower())))

        candidates = []
        for entry in site_map["pages"]:
            s = 2 * score(entry.get("title")) + score(entry.get("description")) + score(entry.get("excerpt"))
            s += sum(3 * score(o["heading"]) + score(o.get("excerpt")) for o in entry.get("outline", []))
            candidates.append((s, entry["id"], entry))
        candidates.sort(key=lambda c: (-c[0], c[1]))
        best_entry = candidates[0][2]
        doc = self.page(sm_url, best_entry)

        best: tuple[int, dict | None] = (-1, None)
        for section in _flatten(doc["sections"]):
            s = 3 * score(section.get("heading")) + score(_section_text(section, nested=False))
            if s > best[0]:
                best = (s, section)
        section = best[1] or {}
        return Answer(
            question=question,
            page_id=doc["id"],
            section_heading=section.get("heading"),
            text=_section_text(section),
            source_url=section.get("anchor_url") or doc["url"],
            requests_made=self.requests_made,
            bytes_downloaded=self.bytes_downloaded,
        )


def _flatten(sections: list[dict]) -> list[dict]:
    out = []
    for s in sections:
        out.append(s)
        out.extend(_flatten(s.get("sections", [])))
    return out


def _list_lines(block: dict, indent: str = "") -> list[str]:
    lines = []
    sublists = block.get("sublists") or []
    for i, item in enumerate(block["items"]):
        lines.append(indent + item)
        for sub in sublists[i] if i < len(sublists) else []:
            lines.extend(_list_lines(sub, indent + "  "))
    return lines


def _section_text(section: dict, nested: bool = True) -> str:
    parts = []
    for b in section.get("blocks", []):
        if b["type"] in ("paragraph", "quote", "code"):
            parts.append(b["text"])
        elif b["type"] == "list":
            parts.extend(_list_lines(b))
        elif b["type"] == "table":
            if b.get("caption"):
                parts.append(b["caption"])
            if b.get("headers"):
                parts.append(" | ".join(b["headers"]))
            parts.extend(" | ".join(row) for row in b["rows"])
        elif b["type"] == "image" and b.get("alt"):
            parts.append(f"[image: {b['alt']}]")
    if nested:
        for child in section.get("sections", []):
            parts.append(_section_text(child))
    return "\n".join(p for p in parts if p)


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    ans = WeftClient(argv[1]).answer(argv[2])
    print(f"Q: {ans.question}\n")
    print(f"From page '{ans.page_id}', section '{ans.section_heading}':\n{ans.text}\n")
    print(f"Source: {ans.source_url}")
    print(f"({ans.requests_made} requests, {ans.bytes_downloaded} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
