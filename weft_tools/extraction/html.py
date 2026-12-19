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
from weft_tools.extraction.attrs import attr_list, attr_str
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
    "script",
    "style",
    "noscript",
    "template",
    "iframe",
    "object",
    "embed",
    "svg",
    "canvas",
    "form",
    "button",
    "input",
    "select",
    "textarea",
    "dialog",
    "head",
)
CHROME_TAGS = ("nav", "header", "footer", "aside")
INLINE_TAGS = {
    "a",
    "abbr",
    "b",
    "bdi",
    "bdo",
    "br",
    "cite",
    "code",
    "data",
    "dfn",
    "em",
    "i",
    "kbd",
    "label",
    "mark",
    "q",
    "s",
    "samp",
    "small",
    "span",
    "strong",
    "sub",
    "sup",
    "time",
    "u",
    "var",
    "wbr",
    "del",
    "ins",
}
BLOCK_HANDLED = {"p", "ul", "ol", "dl", "table", "pre", "blockquote", "img", "figure", "video", "audio", "hr"}
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
META_ALLOWLIST = {
    "author",
    "keywords",
    "generator",
    "og:title",
    "og:description",
    "og:type",
    "og:image",
    "og:site_name",
    "og:url",
    "og:locale",
    "article:published_time",
    "article:modified_time",
    "article:author",
    "twitter:card",
    "twitter:title",
    "twitter:description",
    "twitter:image",
}
#: Deeper element nesting is read as one text block instead of being walked.
MAX_WALK_DEPTH = 250
#: Upper bounds for table expansion, so rowspan/colspan cannot blow up memory.
MAX_SPAN = 100
MAX_TABLE_CELLS = 20_000
_SPA_MOUNT_IDS = ("root", "app", "__next", "__nuxt", "___gatsby", "svelte", "main-app")
#: ARIA landmark roles that mark the same chrome as the HTML elements.
_ROLE_CHROME = {"navigation": "nav", "complementary": "aside", "banner": "header", "contentinfo": "footer"}
#: Same-page links that only move the viewport ("Back to top").
_TOP_LINKS = {"#", "#top"}
_HIDDEN_STYLE = re.compile(r"(display\s*:\s*none|visibility\s*:\s*hidden)", re.I)
_SLUG_INVALID = re.compile(r"[^a-z0-9]+")


def clean_text(text: str) -> str:
    return " ".join(text.split())


def text_of(tag: Tag, skip_lists: bool = False) -> str:
    """Text content with original inline spacing, separating block-level descendants.

    Iterative on purpose: deeply nested markup must not exhaust the call stack.
    With ``skip_lists`` the text of nested ``ul``/``ol`` elements is left out
    (it is represented separately as sub-lists).
    """
    parts: list[str] = []
    stack = [iter(tag.children)]
    while stack:
        el = next(stack[-1], None)
        if el is None:
            stack.pop()
            continue
        if isinstance(el, Comment):
            continue
        if isinstance(el, NavigableString):
            parts.append(str(el))
        elif isinstance(el, Tag):
            if skip_lists and el.name in ("ul", "ol"):
                parts.append(" ")
                continue
            if el.name == "br" or el.name not in INLINE_TAGS or _follows_element(el):
                parts.append(" ")
            stack.append(iter(el.children))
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
    source_modified_basis: Literal["meta", "json-ld", "http", "sitemap"] | None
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
        #: Elements whose id must not be used as a fallback anchor (the content root and its ancestors).
        self.boundary: set[int] = set()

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
            self.text_length += _list_text_length(block)
        if isinstance(block, TableBlock):
            self.text_length += sum(len(c) for row in block.rows for c in row)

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
        html_id = attr_str(tag, "id") or attr_str(tag.find(id=True), "id")
        sid = self.unique_id(slugify(html_id or text))
        anchor_url: str | None = None
        anchor_kind: Literal["heading", "container"] | None = None
        if html_id:
            anchor_url, anchor_kind = f"{self.base_url}#{html_id}", "heading"
        else:
            container = self._anchor_container(tag)
            if container:
                anchor_url, anchor_kind = f"{self.base_url}#{container}", "container"
        section = Section(id=sid, heading=text, level=level, anchor_url=anchor_url, anchor_kind=anchor_kind)
        self.current.sections.append(section)
        self.stack.append(section)
        self.collect_links(tag)

    def _anchor_container(self, heading: Tag) -> str | None:
        """Id of the nearest enclosing element, for headings without their own id.

        Skips the content root and its ancestors, and any element that also
        contains an ``h1`` (unless the heading is the ``h1``): such wrappers are
        whole-page containers, whose fragment would only point at the top.
        """
        for parent in heading.parents:
            if id(parent) in self.boundary or parent.name in ("body", "html", "[document]"):
                return None
            pid = attr_str(parent, "id")
            if pid:
                if heading.name != "h1" and parent.find("h1") is not None:
                    return None
                return pid
        return None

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

    def walk(self, node: Tag, depth: int = 0) -> None:
        if depth > MAX_WALK_DEPTH:
            # Pathologically deep markup: keep the text, give up on structure.
            self.flush()
            text = text_of(node)
            if text:
                self.add_block(ParagraphBlock(text=text))
            self.collect_links(node)
            return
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
                self.block(child, depth + 1)
            else:
                self.flush()
                self.walk(child, depth + 1)
                self.flush()

    def block(self, tag: Tag, depth: int = 0) -> None:
        name = tag.name
        if name == "p":
            if tag.find(HEADINGS) or _has_block_descendant(tag, exclude={"img"}):
                self.walk(tag, depth)
                self.flush()
                return
            text = text_of(tag)
            if text:
                self.add_block(ParagraphBlock(text=text))
            for img in tag.find_all("img"):
                self.image(img)
            self.collect_links(tag)
        elif name in ("ul", "ol"):
            if tag.find(HEADINGS) or tag.find(("article", "section")):
                # A list used as a layout container (blog indexes: <li><article><h2>...):
                # its headings must stay headings.
                self.walk(tag, depth)
                self.flush()
                return
            block = _list_block(tag)
            if block is not None:
                self.add_block(block)
            self.collect_links(tag)
        elif name == "dl":
            items = _definition_items(tag)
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
                self.walk(tag, depth)
                self.flush()
        elif name in ("video", "audio"):
            self.av(tag)


def _inline_raw(tag: Tag) -> str:
    """Inline text keeping surrounding whitespace semantics of the source."""
    return "".join(str(s) for s in tag.strings)


def _is_navigation(tag: Tag) -> bool:
    return tag.name == "nav" or attr_str(tag, "role").lower() == "navigation"


def _chrome_kind(tag: Tag) -> str | None:
    """``nav``/``aside``/``header``/``footer`` by element name or ARIA landmark role."""
    if tag.name in CHROME_TAGS:
        return str(tag.name)
    return _ROLE_CHROME.get(attr_str(tag, "role").lower())


def _nav_key(url: str) -> str:
    base, _, fragment = url.partition("#")
    if base.endswith("/") and base.count("/") > 3:
        base = base[:-1]
    return f"{base}#{fragment}"


def _anchor_sections(root: Section) -> dict[str, str]:
    """Map heading HTML ids (and ``text:<heading>``) to section ids."""
    out: dict[str, str] = {}

    def walk(section: Section) -> None:
        for child in section.sections:
            if child.anchor_kind == "heading" and child.anchor_url and "#" in child.anchor_url:
                out.setdefault(child.anchor_url.rsplit("#", 1)[1], child.id)
            if child.heading:
                out.setdefault("text:" + child.heading, child.id)
            walk(child)

    walk(root)
    return out


def _list_text_length(block: ListBlock) -> int:
    return sum(len(i) for i in block.items) + sum(_list_text_length(sub) for subs in block.sublists for sub in subs)


def _list_block(tag: Tag, depth: int = 0) -> ListBlock | None:
    """A list with each item's own text, and nested lists kept as sub-lists."""
    items: list[str] = []
    sublists: list[list[ListBlock]] = []
    for li in tag.find_all("li", recursive=False):
        own = text_of(li, skip_lists=True)
        nested: list[ListBlock] = []
        if depth < 8:
            for sub in li.find_all(("ul", "ol")):
                if sub.find_parent("li") is li:
                    block = _list_block(sub, depth + 1)
                    if block is not None:
                        nested.append(block)
        else:
            own = text_of(li)
        if own or nested:
            items.append(own)
            sublists.append(nested)
    if not items:
        return None
    if not any(sublists):
        sublists = []
    return ListBlock(ordered=tag.name == "ol", items=items, sublists=sublists)


def _definition_items(dl: Tag) -> list[str]:
    """Group ``dt``/``dd`` runs (also inside ``div`` wrappers): ``"T1 / T2: D1; D2"``."""
    items: list[str] = []
    terms: list[str] = []
    descs: list[str] = []

    def emit() -> None:
        if terms or descs:
            head = " / ".join(t for t in terms if t)
            body = "; ".join(d for d in descs if d)
            items.append(f"{head}: {body}" if head and body else head or body)

    for el in dl.find_all(("dt", "dd")):
        if el.find_parent("dl") is not dl:
            continue  # belongs to a nested list
        if el.name == "dt":
            if descs:
                emit()
                terms, descs = [], []
            terms.append(text_of(el))
        else:
            descs.append(text_of(el))
    emit()
    return [i for i in items if i]


def _span(cell: Tag, name: str) -> int:
    try:
        return max(1, min(MAX_SPAN, int(attr_str(cell, name) or 1)))
    except ValueError:
        return 1


def _has_block_descendant(tag: Tag, exclude: set[str] | None = None) -> bool:
    exclude = exclude or set()
    for desc in tag.descendants:
        if isinstance(desc, Tag) and desc.name not in INLINE_TAGS and desc.name not in exclude:
            return True
    return False


def _table(tag: Tag) -> TableBlock:
    """Read a table into a grid: spans are expanded, header rows detected.

    Header rows are the rows of ``<thead>``; without one, the leading rows
    whose cells are all ``<th>``. Row headers (``<th>`` in body rows) stay in
    the body rows.
    """
    cap = tag.find("caption")
    trs = [tr for tr in tag.find_all("tr") if tr.find_parent("table") is tag]
    grid: dict[tuple[int, int], str] = {}
    widths: list[int] = []
    header_flags: list[bool] = []
    cells_used = 0
    for r, tr in enumerate(trs):
        cells = tr.find_all(["th", "td"], recursive=False)
        in_thead = tr.find_parent("thead") is not None and tr.find_parent("table") is tag
        header_flags.append(in_thead or bool(cells) and all(c.name == "th" for c in cells))
        c = 0
        for cell in cells:
            while (r, c) in grid:
                c += 1
            value = text_of(cell)
            rs, cs = _span(cell, "rowspan"), _span(cell, "colspan")
            for dr in range(rs):
                for dc in range(cs):
                    if cells_used >= MAX_TABLE_CELLS:
                        break
                    if (r + dr, c + dc) not in grid:
                        grid[(r + dr, c + dc)] = value
                        cells_used += 1
            c += cs
        widths.append(c)
    n_rows = len(trs)
    has_thead = any(tr.find_parent("thead") is not None for tr in trs)
    n_header = 0
    for flag, tr in zip(header_flags, trs, strict=True):
        in_thead = tr.find_parent("thead") is not None
        if (has_thead and in_thead) or (not has_thead and flag):
            n_header += 1
        else:
            break

    def row(r: int) -> list[str]:
        width = max([c + 1 for (rr, c) in grid if rr == r], default=0)
        return [grid.get((r, c), "") for c in range(width)]

    header_rows = [row(r) for r in range(n_header)]
    headers: list[str] = []
    if header_rows:
        width = max(len(h) for h in header_rows)
        for c in range(width):
            labels: list[str] = []
            for h in header_rows:
                value = h[c] if c < len(h) else ""
                if value and (not labels or labels[-1] != value):
                    labels.append(value)
            headers.append(" / ".join(labels))
    body = [row(r) for r in range(n_header, n_rows)]
    body = [r for r in body if any(r)]
    return TableBlock(
        caption=text_of(cap) if cap else None,
        headers=headers,
        header_rows=header_rows if len(header_rows) > 1 else [],
        rows=body,
    )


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


def _json_ld_modified(items: list[dict[str, Any]]) -> str | None:
    for item in items:
        candidates = [item, *[g for g in item.get("@graph", []) if isinstance(g, dict)]]
        for node in candidates:
            value = node.get("dateModified")
            if isinstance(value, str):
                return value
    return None


def extract_page(
    html: str,
    url: str,
    same_site: Callable[[str], bool],
    http_last_modified: str | None = None,
    exclude_selectors: list[str] | tuple[str, ...] = (),
    sitemap_lastmod: str | None = None,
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
    for link_tag in soup.find_all("link", href=True):
        if "canonical" in (r.lower() for r in attr_list(link_tag, "rel")):
            canonical = normalize_url(attr_str(link_tag, "href"), base=url)
            break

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
    # Signals of a client-rendered app: an empty mount element, or a <noscript>
    # asking for JavaScript. Without one, a short page is just a short page.
    spa_signal = any((el := soup.find(id=mount)) is not None and not el.get_text(strip=True) for mount in _SPA_MOUNT_IDS) or any(
        "javascript" in ns.get_text().lower() for ns in soup.find_all("noscript")
    )

    # Remove non-content, hidden elements and comments before reading content.
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for tag in soup.find_all(REMOVE_TAGS):
        tag.decompose()
    for tag in [t for t in soup.find_all(True) if is_hidden(t)]:
        if not tag.decomposed:
            tag.decompose()
    for selector in exclude_selectors:
        for tag in soup.select(selector):
            if not tag.decomposed:
                tag.decompose()

    body = soup.find("body") or soup
    page_url = normalize_url(url) or url
    navigation: list[NavItem] = []
    pager_links: list[Link] = []
    target_ids: list[str] = []  # in-page sections the site's own navigation points to
    for nav in body.find_all(_is_navigation):
        for a in nav.find_all("a", href=True):
            href = str(a["href"]).strip()
            text = text_of(a)
            fragment = href.split("#", 1)[1] if "#" in href else ""
            nav_url = normalize_url(href, base=url)
            if not nav_url or not same_site(nav_url):
                continue
            # Arrow-only links ("⟩", "»") are pagination controls, not menu
            # entries: they stay reachable as page links instead.
            if not any(ch.isalnum() for ch in text):
                label = text or clean_text(attr_str(a, "aria-label")) or clean_text(attr_str(a, "title"))
                if nav_url != page_url and all(p.url != nav_url for p in pager_links):
                    rel = [r.lower() for r in attr_list(a, "rel")]
                    pager_links.append(Link(url=nav_url, text=label, kind="internal", rel=rel))
                continue
            if fragment and nav_url == page_url:
                nav_url = f"{page_url}#{fragment}"
                if fragment not in target_ids:
                    target_ids.append(fragment)
            # "/a" and "/a/" are the same menu target in practice.
            if all(_nav_key(n.url) != _nav_key(nav_url) for n in navigation):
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
    extra_roots = [t for t in targets if t is not root and root not in t.parents and t not in root.parents]
    extra_roots = [t for t in extra_roots if not any(o in t.parents for o in extra_roots)]

    # Inside <main>/<article> only navigation and asides are chrome. At <body>
    # level headers/footers are site chrome too, unless a header holds the <h1>
    # or the element is a navigation target.
    chrome_kinds = ("nav", "aside") if root.name != "body" else CHROME_TAGS
    for container in [root, *extra_roots]:
        for chrome in container.find_all(lambda t: _chrome_kind(t) in chrome_kinds):
            if chrome.decomposed:
                continue
            kind = _chrome_kind(chrome)
            if kind == "header" and chrome.find("h1"):
                continue
            # A header/footer inside an article or section belongs to that
            # content (byline, dates, tags), not to the site (HTML sectioning).
            if kind in ("header", "footer") and chrome.find_parent(("article", "section", "main")):
                continue
            related = any(t is chrome or chrome in t.parents or t in chrome.parents for t in targets)
            if related and kind not in ("nav", "aside"):
                continue
            chrome.decompose()

    # Links that only scroll the page ("Back to top") and permalink glyphs that
    # generators put next to headings ("¶", "#", "§") are interface, not content.
    for container in [root, *extra_roots]:
        for a in container.find_all("a", href=True):
            if a.decomposed:
                continue
            href = attr_str(a, "href").strip()
            label = text_of(a)
            scroll_only = href in _TOP_LINKS and len(label) <= 40
            permalink_glyph = href.startswith("#") and len(label) <= 3 and not any(ch.isalnum() for ch in label)
            if scroll_only or permalink_glyph:
                a.decompose()

    builder = _SectionBuilder(url, same_site)
    builder.boundary = {id(root), *(id(p) for p in root.parents)}
    builder.walk(root)
    builder.flush()
    for extra in extra_roots:
        builder.walk(extra)
        builder.flush()

    # Point in-page navigation entries at the section they open with.
    anchors = _anchor_sections(builder.root)
    for item in navigation:
        if "#" in item.url and anchors:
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

    likely_js = script_count >= 1 and (builder.text_length == 0 or (builder.text_length < 200 and spa_signal))
    if likely_js:
        warnings.append("likely_requires_javascript_rendering")

    modified: datetime | None = None
    basis: Literal["meta", "json-ld", "http", "sitemap"] | None = None
    sources: list[tuple[str | None, Literal["meta", "json-ld", "http", "sitemap"]]] = [
        (meta.get("article:modified_time"), "meta"),
        (_json_ld_modified(structured), "json-ld"),
        (http_last_modified, "http"),
        (sitemap_lastmod, "sitemap"),
    ]
    for candidate, label in sources:
        modified = _parse_datetime(candidate)
        if modified is not None:
            basis = label
            break

    return ExtractedPage(
        url=url,
        title=title,
        description=description,
        language=language,
        canonical_url=canonical,
        meta=meta,
        structured_data=structured,
        sections=sections,
        links=builder.links + [p for p in pager_links if all(p.url != link.url for link in builder.links)],
        media=builder.media,
        navigation=navigation,
        source_modified_at=modified,
        source_modified_basis=basis,
        text_length=builder.text_length,
        likely_requires_javascript=likely_js,
        warnings=warnings,
    )
