"""Deterministic HTML extraction into sections and typed content blocks.

The extractor preserves original text (whitespace-collapsed) and never
summarises. It excludes non-content and *hidden* elements (``hidden``,
``aria-hidden="true"``, inline ``display:none``/``visibility:hidden``) and HTML
comments, because those are not part of what a human reader sees and are a
common carrier for indirect prompt injection. The security scanner inspects
the raw HTML separately so such content is still reported.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Literal

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from weft_tools.discovery.urls import normalize_url
from weft_tools.extraction.attrs import attr_str
from weft_tools.schemas.representation import (
    CodeBlock,
    ImageBlock,
    Link,
    ListBlock,
    MediaRef,
    NavItem,
    ParagraphBlock,
    QuoteBlock,
    Section,
    TableBlock,
)

REMOVE_TAGS = (
    "script", "style", "noscript", "template", "iframe", "object", "embed", "svg", "canvas",
    "form", "button", "input", "select", "textarea", "dialog", "head",
)
CHROME_TAGS = ("nav", "header", "footer", "aside")
INLINE_TAGS = {
    "a", "abbr", "b", "bdi", "bdo", "br", "cite", "code", "data", "dfn", "em", "i", "kbd", "label",
    "mark", "q", "s", "samp", "small", "span", "strong", "sub", "sup", "time", "u", "var", "wbr", "del", "ins",
}
BLOCK_HANDLED = {"p", "ul", "ol", "dl", "table", "pre", "blockquote", "img", "figure", "video", "audio", "hr"}
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
META_ALLOWLIST = {
    "author", "keywords", "generator",
    "og:title", "og:description", "og:type", "og:image", "og:site_name", "og:url", "og:locale",
    "article:published_time", "article:modified_time", "article:author",
    "twitter:card", "twitter:title", "twitter:description", "twitter:image",
}
_HIDDEN_STYLE = re.compile(r"(display\s*:\s*none|visibility\s*:\s*hidden)", re.I)
_SLUG_INVALID = re.compile(r"[^a-z0-9]+")


def clean_text(text: str) -> str:
    return " ".join(text.split())


def text_of(tag: Tag) -> str:
    """Text content with original inline spacing, separating block-level descendants."""
    parts: list[str] = []
    for el in tag.descendants:
        if isinstance(el, Comment):
            continue
        if isinstance(el, NavigableString):
            parts.append(str(el))
        elif isinstance(el, Tag) and (el.name == "br" or el.name not in INLINE_TAGS or _follows_element(el)):
            parts.append(" ")
    return clean_text("".join(parts))


def _follows_element(tag: Tag) -> bool:
    """True when ``tag`` directly follows another element with no text between them.

    ``<span>Engineer</span><span>Chennai</span>`` is usually laid out as two
    items by CSS; without a separator the words would run together.
    """
    prev = tag.previous_sibling
    while isinstance(prev, Comment):
        prev = prev.previous_sibling
    return isinstance(prev, Tag)


def slugify(text: str, fallback: str = "section") -> str:
    slug = _SLUG_INVALID.sub("-", text.lower()).strip("-")[:60].strip("-")
    return slug or fallback


def is_hidden(tag: Tag) -> bool:
    if tag.has_attr("hidden"):
        return True
    if str(tag.get("aria-hidden", "")).lower() == "true":
        return True
    return bool(_HIDDEN_STYLE.search(str(tag.get("style", ""))))


@dataclass
class ExtractedPage:
    url: str
    title: str | None
    description: str | None
    language: str | None
    canonical_url: str | None
    meta: dict[str, str]
    structured_data: list[dict[str, Any]]
    sections: list[Section]
    links: list[Link]
    media: list[MediaRef]
    navigation: list[NavItem]
    source_modified_at: datetime | None
    text_length: int
    likely_requires_javascript: bool
    warnings: list[str] = field(default_factory=list)


class _SectionBuilder:
    def __init__(self, base_url: str, same_site: Callable[[str], bool]) -> None:
        self.base_url = base_url
        self.same_site = same_site
        self.root = Section(id="intro", heading=None, level=0)
        self.stack: list[Section] = [self.root]
        self.used_ids: set[str] = {"intro"}
        self.links: list[Link] = []
        self.media: list[MediaRef] = []
        self.buffer: list[str] = []
        self.text_length = 0
        self._seen_links: set[tuple[str, str, str | None]] = set()

    @property
    def current(self) -> Section:
        return self.stack[-1]

    def unique_id(self, candidate: str) -> str:
        base = candidate
        n = 2
        while candidate in self.used_ids:
            candidate = f"{base}-{n}"
            n += 1
        self.used_ids.add(candidate)
        return candidate

    def add_block(self, block: Any) -> None:
        self.current.blocks.append(block)
        for attr in ("text", "caption"):
            value = getattr(block, attr, None)
            if isinstance(value, str):
                self.text_length += len(value)
        if isinstance(block, ListBlock):
            self.text_length += sum(len(i) for i in block.items)

    def flush(self) -> None:
        text = clean_text("".join(self.buffer))
        self.buffer.clear()
        if text:
            self.add_block(ParagraphBlock(text=text))

    def heading(self, tag: Tag) -> None:
        self.flush()
        text = text_of(tag)
        if not text:
            return
        level = int(tag.name[1])
        while len(self.stack) > 1 and self.current.level >= level:
            self.stack.pop()
        html_id = tag.get("id")
        if not html_id:
            anchor = tag.find(id=True)
            html_id = anchor.get("id") if anchor else None
        sid = self.unique_id(slugify(str(html_id) if html_id else text))
        anchor_url = f"{self.base_url}#{html_id}" if html_id else None
        section = Section(id=sid, heading=text, level=level, anchor_url=anchor_url)
        self.current.sections.append(section)
        self.stack.append(section)
        self.collect_links(tag)

    def collect_links(self, tag: Tag) -> None:
        anchors = [tag] if tag.name == "a" else []
        anchors += tag.find_all("a", href=True)
        for a in anchors:
            href = str(a.get("href", "")).strip()
            if not href or href.startswith(("javascript:", "data:", "#")):
                continue
            kind: Literal["internal", "external"]
            if href.startswith(("mailto:", "tel:")):
                url, kind = href, "external"
            else:
                normalized = normalize_url(href, base=self.base_url)
                if not normalized:
                    continue
                url = normalized
                kind = "internal" if self.same_site(url) else "external"
            text = text_of(a) or clean_text(str(a.get("aria-label", "")))
            key = (url, text, self.current.id)
            if key in self._seen_links:
                continue
            self._seen_links.add(key)
            rel = [str(r).lower() for r in (a.get("rel") or [])]
            self.links.append(Link(url=url, text=text, kind=kind, rel=rel, section_id=self.current.id))

    def image(self, img: Tag, caption: str | None = None) -> None:
        src = img.get("src") or img.get("data-src")
        if not src or str(src).startswith("data:"):
            return
        url = normalize_url(str(src), base=self.base_url)
        if not url:
            return
        alt = clean_text(str(img.get("alt", ""))) or None
        self.add_block(ImageBlock(src=url, alt=alt, caption=caption))
        self.media.append(MediaRef(url=url, media_type="image", alt=alt, section_id=self.current.id))

    def av(self, tag: Tag) -> None:
        sources = [tag.get("src")] + [s.get("src") for s in tag.find_all("source")]
        for src in sources:
            if src:
                url = normalize_url(str(src), base=self.base_url)
                if url:
                    self.media.append(MediaRef(url=url, media_type=tag.name, section_id=self.current.id))  # type: ignore[arg-type]

    def walk(self, node: Tag) -> None:
        for child in node.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                if child.strip():
                    self.buffer.append(str(child))
                continue
            if not isinstance(child, Tag):
                continue
            name = child.name
            if name in HEADINGS:
                self.heading(child)
            elif name in INLINE_TAGS and not _has_block_descendant(child):
                if self.buffer and _follows_element(child):
                    self.buffer.append(" ")
                self.buffer.append(" " if name == "br" else _inline_raw(child))
                self.collect_links(child)
            elif name in BLOCK_HANDLED:
                self.flush()
                self.block(child)
            else:
                self.flush()
                self.walk(child)
                self.flush()

    def block(self, tag: Tag) -> None:
        name = tag.name
        if name == "p":
            if tag.find(HEADINGS) or _has_block_descendant(tag, exclude={"img"}):
                self.walk(tag)
                self.flush()
                return
            text = text_of(tag)
            if text:
                self.add_block(ParagraphBlock(text=text))
            for img in tag.find_all("img"):
                self.image(img)
            self.collect_links(tag)
        elif name in ("ul", "ol"):
            items = [text_of(li) for li in tag.find_all("li", recursive=False)]
            items = [i for i in items if i]
            if items:
                self.add_block(ListBlock(ordered=name == "ol", items=items))
            self.collect_links(tag)
        elif name == "dl":
            items = []
            for dt in tag.find_all("dt"):
                dd = dt.find_next_sibling("dd")
                term = text_of(dt)
                desc = text_of(dd) if dd else ""
                items.append(f"{term}: {desc}" if desc else term)
            if items:
                self.add_block(ListBlock(ordered=False, items=items))
            self.collect_links(tag)
        elif name == "table":
            self.add_block(_table(tag))
            self.collect_links(tag)
        elif name == "pre":
            code = tag.find("code")
            lang = None
            for cls in (code.get("class") if code else tag.get("class")) or []:
                if str(cls).startswith(("language-", "lang-")):
                    lang = str(cls).split("-", 1)[1]
            text = tag.get_text()
            if text.strip():
                self.add_block(CodeBlock(text=text.strip("\n"), language=lang))
        elif name == "blockquote":
            text = text_of(tag)
            if text:
                cite = tag.get("cite")
                self.add_block(QuoteBlock(text=text, cite=str(cite) if cite else None))
            self.collect_links(tag)
        elif name == "img":
            self.image(tag)
        elif name == "figure":
            cap_tag = tag.find("figcaption")
            caption = text_of(cap_tag) if cap_tag else None
            imgs = tag.find_all("img")
            for img in imgs:
                self.image(img, caption=caption)
            if not imgs:
                self.walk(tag)
                self.flush()
        elif name in ("video", "audio"):
            self.av(tag)


def _inline_raw(tag: Tag) -> str:
    """Inline text keeping surrounding whitespace semantics of the source."""
    return "".join(str(s) for s in tag.strings)


def _anchor_sections(root: Section) -> dict[str, str]:
    """Map heading HTML ids (and ``text:<heading>``) to section ids."""
    out: dict[str, str] = {}

    def walk(section: Section) -> None:
        for child in section.sections:
            if child.anchor_url and "#" in child.anchor_url:
                out.setdefault(child.anchor_url.rsplit("#", 1)[1], child.id)
            if child.heading:
                out.setdefault("text:" + child.heading, child.id)
            walk(child)

    walk(root)
    return out


def _has_block_descendant(tag: Tag, exclude: set[str] | None = None) -> bool:
    exclude = exclude or set()
    for desc in tag.descendants:
        if isinstance(desc, Tag) and desc.name not in INLINE_TAGS and desc.name not in exclude:
            return True
    return False


def _table(tag: Tag) -> TableBlock:
    cap = tag.find("caption")
    rows = tag.find_all("tr")
    headers: list[str] = []
    body: list[list[str]] = []
    for i, tr in enumerate(rows):
        cells = tr.find_all(["th", "td"], recursive=False)
        values = [text_of(c) for c in cells]
        if i == 0 and cells and all(c.name == "th" for c in cells):
            headers = values
        else:
            body.append(values)
    return TableBlock(caption=text_of(cap) if cap else None, headers=headers, rows=body)


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def extract_page(
    html: str,
    url: str,
    same_site: Callable[[str], bool],
    http_last_modified: str | None = None,
) -> ExtractedPage:
    soup = BeautifulSoup(html, "html.parser")
    warnings: list[str] = []

    html_tag = soup.find("html")
    language = str(html_tag.get("lang")).strip() if html_tag and html_tag.get("lang") else None

    meta: dict[str, str] = {}
    for m in soup.find_all("meta"):
        key = str(m.get("property") or m.get("name") or "").strip().lower()
        content = m.get("content")
        if key in META_ALLOWLIST and content:
            meta[key] = clean_text(str(content))
    description = None
    desc_tag = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    if desc_tag and desc_tag.get("content"):
        description = clean_text(str(desc_tag["content"]))
    description = description or meta.get("og:description")

    title_tag = soup.find("title")
    title = clean_text(title_tag.get_text()) if title_tag else None
    title = title or meta.get("og:title")

    canonical = None
    canon_tag = soup.find("link", rel=lambda r: r and "canonical" in [x.lower() for x in r], href=True)
    if canon_tag:
        canonical = normalize_url(str(canon_tag["href"]), base=url)

    structured: list[dict[str, Any]] = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(script.string or script.get_text() or "")
        except (json.JSONDecodeError, TypeError):
            warnings.append("invalid_json_ld")
            continue
        items = data if isinstance(data, list) else [data]
        structured.extend(d for d in items if isinstance(d, dict))

    script_count = len(soup.find_all("script"))

    # Remove non-content, hidden elements and comments before reading content.
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for tag in soup.find_all(REMOVE_TAGS):
        tag.decompose()
    for tag in [t for t in soup.find_all(True) if is_hidden(t)]:
        if not tag.decomposed:
            tag.decompose()

    body = soup.find("body") or soup
    page_url = normalize_url(url) or url
    navigation: list[NavItem] = []
    target_ids: list[str] = []  # in-page sections the site's own navigation points to
    for nav in body.find_all("nav"):
        for a in nav.find_all("a", href=True):
            href = str(a["href"]).strip()
            text = text_of(a)
            fragment = href.split("#", 1)[1] if "#" in href else ""
            nav_url = normalize_url(href, base=url)
            if not nav_url or not text or not same_site(nav_url):
                continue
            if fragment and nav_url == page_url:
                nav_url = f"{page_url}#{fragment}"
                if fragment not in target_ids:
                    target_ids.append(fragment)
            if all(n.url != nav_url for n in navigation):
                navigation.append(NavItem(text=text, url=nav_url))

    targets = [t for t in (body.find(id=i) for i in target_ids) if t is not None and not t.find_parent("nav")]

    root: Tag = body
    mains = body.find_all("main") or body.find_all(role="main")
    articles = body.find_all("article")
    if len(mains) == 1:
        root = mains[0]
    elif not mains and len(articles) == 1:
        root = articles[0]

    # Content the site's navigation links to but that lives outside the chosen
    # root (for example a contact section inside <footer>) is still content.
    extra_roots = [
        t for t in targets
        if t is not root and root not in t.parents and t not in root.parents
    ]
    extra_roots = [t for t in extra_roots if not any(o in t.parents for o in extra_roots)]

    # Inside <main>/<article> only navigation and asides are chrome. At <body>
    # level headers/footers are site chrome too, unless a header holds the <h1>
    # or the element is a navigation target.
    chrome_tags = ("nav", "aside") if root.name != "body" else CHROME_TAGS
    for container in [root, *extra_roots]:
        for chrome in container.find_all(chrome_tags):
            if chrome.decomposed:
                continue
            if chrome.name == "header" and chrome.find("h1"):
                continue
            related = any(t is chrome or chrome in t.parents or t in chrome.parents for t in targets)
            if related and chrome.name not in ("nav", "aside"):
                continue
            chrome.decompose()

    builder = _SectionBuilder(url, same_site)
    builder.walk(root)
    builder.flush()
    for extra in extra_roots:
        builder.walk(extra)
        builder.flush()

    # Point in-page navigation entries at the section they open with.
    anchors = _anchor_sections(builder.root)
    for item in navigation:
        if "#" in item.url:
            target = body.find(id=item.url.split("#", 1)[1])
            heading = None
            if target is not None:
                heading = target if target.name in HEADINGS else target.find(HEADINGS)
            if heading is not None:
                inner = heading.find(id=True)
                hid = attr_str(heading, "id") or attr_str(inner, "id")
                item.section_id = anchors.get(str(hid)) if hid else None
                if item.section_id is None:
                    item.section_id = anchors.get("text:" + text_of(heading))

    sections: list[Section] = []
    if builder.root.blocks:
        sections.append(Section(id="intro", heading=None, level=0, blocks=builder.root.blocks))
    sections += builder.root.sections
    if title is None:
        first_h1 = next((s.heading for s in builder.root.sections if s.level == 1), None)
        title = first_h1

    likely_js = builder.text_length < 200 and script_count >= 3
    if likely_js:
        warnings.append("likely_requires_javascript_rendering")

    modified = _parse_datetime(meta.get("article:modified_time")) or _parse_datetime(http_last_modified)

    return ExtractedPage(
        url=url,
        title=title,
        description=description,
        language=language,
        canonical_url=canonical,
        meta=meta,
        structured_data=structured,
        sections=sections,
        links=builder.links,
        media=builder.media,
        navigation=navigation,
        source_modified_at=modified,
        text_length=builder.text_length,
        likely_requires_javascript=likely_js,
        warnings=warnings,
    )
