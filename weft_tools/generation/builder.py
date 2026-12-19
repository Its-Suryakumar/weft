"""Generate the WEFT representation from crawl results.

Output layout (resolved relative to the site origin when deployed)::

    .well-known/weft.json                      manifest (discovery entry point)
    .well-known/weft/site-map.json             hierarchy + outlines + hashes
    .well-known/weft/pages/<page_id>.json      one document per page

Raw source HTML and the build record are written to the *workspace*
(``.weft-tools/`` by default), never to the output directory, so they can be
scanned but are never published.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from weft_tools import SPEC_VERSION, __version__
from weft_tools.config import WeftConfig
from weft_tools.discovery.crawler import CrawlResult, FetchResult
from weft_tools.discovery.urls import CrawlScope, normalize_url, page_id_for, redact_url
from weft_tools.extraction.html import ExtractedPage, extract_page
from weft_tools.schemas.representation import (
    Classification,
    Freshness,
    Generator,
    ListBlock,
    Manifest,
    NavItem,
    OutlineItem,
    PageDocument,
    PagesResource,
    ResourceRef,
    Resources,
    Section,
    SiteInfo,
    SiteMap,
    SiteMapEntry,
    Source,
)
from weft_tools.structure.hierarchy import build_hierarchy
from weft_tools.workspace import private_dir, write_private

MANIFEST_PATH = ".well-known/weft.json"
DATA_DIR = ".well-known/weft"
SITE_MAP_PATH = f"{DATA_DIR}/site-map.json"
PAGES_DIR = f"{DATA_DIR}/pages"
BUILD_MARKER = ".weft-build.json"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dump_json(data: Any) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def model_bytes(model: Any) -> bytes:
    return dump_json(model.model_dump(mode="json"))


@dataclass
class BuildResult:
    output_dir: Path
    workspace: Path
    page_count: int
    excluded: list[dict[str, str]] = field(default_factory=list)
    duplicates: list[dict[str, str]] = field(default_factory=list)
    warnings: list[dict[str, str]] = field(default_factory=list)


def _content_hash(ex: ExtractedPage) -> str:
    payload = {
        "title": ex.title,
        "description": ex.description,
        "sections": [s.model_dump(mode="json") for s in ex.sections],
        "links": [link.model_dump(mode="json") for link in ex.links],
        "media": [m.model_dump(mode="json") for m in ex.media],
        "structured_data": ex.structured_data,
    }
    return sha256_bytes(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode())


def _dedupe_key(ex: ExtractedPage) -> str:
    """URL-independent key: the same content served under two URLs gets the same key."""

    def strip(section: dict[str, Any]) -> dict[str, Any]:
        return {**section, "anchor_url": None, "sections": [strip(s) for s in section["sections"]]}

    payload = {"title": ex.title, "sections": [strip(s.model_dump(mode="json")) for s in ex.sections]}
    return sha256_bytes(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode())


EXCERPT_CHARS = 200


def _excerpt(texts: list[str]) -> str | None:
    """Verbatim prefix of the given texts, cut at a word boundary. Never a summary."""
    text = " ".join(t for t in texts if t).strip()
    if not text:
        return None
    if len(text) <= EXCERPT_CHARS:
        return text
    cut = text[:EXCERPT_CHARS].rsplit(" ", 1)[0]
    return cut or text[:EXCERPT_CHARS]


def list_texts(block: ListBlock) -> list[str]:
    """Item texts in reading order, nested lists included."""
    out: list[str] = []
    for i, item in enumerate(block.items):
        out.append(item)
        for sub in block.sublists[i] if i < len(block.sublists) else []:
            out.extend(list_texts(sub))
    return out


def _own_texts(section: Section) -> list[str]:
    out: list[str] = []
    for b in section.blocks:
        if b.type in ("paragraph", "quote"):
            out.append(b.text)
        elif b.type == "list":
            out.extend(list_texts(b))
        elif b.type == "table":
            out.extend([b.caption or "", " ".join(b.headers)] + [" ".join(r) for r in b.rows])
    return out


def _outline(sections: list[Section]) -> list[OutlineItem]:
    out: list[OutlineItem] = []

    def walk(items: list[Section]) -> None:
        for s in items:
            if s.heading and s.level >= 1:
                out.append(OutlineItem(id=s.id, heading=s.heading, level=s.level, excerpt=_excerpt(_own_texts(s))))
            walk(s.sections)

    walk(sections)
    return out


def _page_excerpt(sections: list[Section]) -> str | None:
    texts: list[str] = []

    def walk(items: list[Section]) -> None:
        for s in items:
            texts.extend(_own_texts(s))
            walk(s.sections)

    walk(sections)
    return _excerpt(texts)


def _safe_replace_dir(target: Path, staged: Path) -> None:
    """Replace ``target`` with ``staged``, refusing to delete anything we did not create."""
    if target.exists():
        if not target.is_dir():
            raise RuntimeError(f"output path {target} exists and is not a directory")
        if any(target.iterdir()) and not (target / BUILD_MARKER).is_file():
            raise RuntimeError(f"refusing to overwrite {target}: it is not empty and was not created by WEFT")
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(staged), str(target))


class RepresentationBuilder:
    def __init__(self, config: WeftConfig, base_dir: Path | str = ".", now: datetime | None = None) -> None:
        self.config = config
        self.base_dir = Path(base_dir)
        self.now = now or datetime.now(UTC)
        self.site_url = normalize_url(config.site.url) or config.site.url
        self.scope = CrawlScope.for_site(self.site_url)

    @property
    def output_dir(self) -> Path:
        return self.base_dir / self.config.output.directory

    @property
    def workspace(self) -> Path:
        return self.base_dir / self.config.output.workspace

    def build(self, crawl: CrawlResult) -> BuildResult:
        result = BuildResult(output_dir=self.output_dir, workspace=self.workspace, page_count=0)
        source_dir = self.workspace / "source"
        if source_dir.exists():
            shutil.rmtree(source_dir)
        private_dir(self.workspace)
        private_dir(source_dir)

        # ---- extract, classify, de-duplicate
        records: list[tuple[FetchResult, ExtractedPage, str, str]] = []  # fetch, extracted, url, content hash
        by_hash: dict[str, str] = {}
        duplicate_aliases: list[tuple[str, str]] = []
        source_records: list[dict[str, Any]] = []
        fetched_urls = {normalize_url(f.final_url) for f in crawl.pages}
        claimed: set[str] = set()
        for fetched in crawl.pages:
            source_sha = sha256_bytes(fetched.body)
            write_private(source_dir / f"{source_sha}.html", fetched.body)
            src_record: dict[str, Any] = {
                "url": redact_url(fetched.final_url),
                "source_file": f"source/{source_sha}.html",
                "source_sha256": source_sha,
                "encoding": fetched.encoding,
            }
            source_records.append(src_record)
            final = normalize_url(fetched.final_url) or fetched.final_url
            try:
                ex = extract_page(
                    fetched.text(),
                    fetched.final_url,
                    self.scope.same_site,
                    fetched.headers.get("last-modified"),
                    exclude_selectors=self.config.extraction.exclude_selectors,
                    sitemap_lastmod=crawl.sitemap_lastmod.get(final),
                )
            except Exception as exc:  # one bad page must not abort the whole build
                src_record["classification"] = "unknown"
                result.warnings.append({"url": redact_url(final), "warning": f"extraction_failed:{type(exc).__name__}"})
                continue
            url = final
            if ex.canonical_url and ex.canonical_url != final:
                if not self.scope.same_site(ex.canonical_url):
                    ex.warnings.append("cross_host_canonical_ignored")
                elif ex.canonical_url in fetched_urls or ex.canonical_url in claimed:
                    # Another crawled page lives at the canonical URL (for example
                    # pagination canonicalised to page 1): keep this page's own URL.
                    ex.warnings.append("canonical_points_to_another_page_ignored")
                else:
                    url = ex.canonical_url
            claimed.add(url)
            path = urlsplit(url).path or "/"
            classification = self.config.classify(path)
            src_record["classification"] = classification.value
            if classification is not Classification.PUBLIC:
                result.excluded.append({"url": redact_url(url), "reason": f"classified_{classification.value}"})
                continue
            for w in ex.warnings:
                result.warnings.append({"url": redact_url(url), "warning": w})
            chash = _content_hash(ex)
            dkey = _dedupe_key(ex)
            if dkey in by_hash:
                result.duplicates.append({"url": redact_url(url), "duplicate_of": redact_url(by_hash[dkey])})
                duplicate_aliases.extend((alias, by_hash[dkey]) for alias in (url, fetched.final_url, fetched.requested_url))
                continue
            by_hash[dkey] = url
            records.append((fetched, ex, url, chash))

        # ---- ids (stable order by URL), hierarchy
        records.sort(key=lambda r: r[2])
        url_to_id: dict[str, str] = {}
        ids: list[str] = []
        for fetched, _ex, url, _ in records:
            pid = page_id_for(url)
            base, n = pid, 2
            while pid in ids:
                pid = f"{base}-{n}"
                n += 1
            ids.append(pid)
            for alias in {url, fetched.final_url, fetched.requested_url}:
                norm = normalize_url(alias)
                if norm:
                    url_to_id.setdefault(norm, pid)
        # A link to a duplicate URL ("/index.html" for "/") reaches the kept page.
        for alias, kept in duplicate_aliases:
            norm, kept_norm = normalize_url(alias), normalize_url(kept)
            if norm and kept_norm in url_to_id:
                url_to_id.setdefault(norm, url_to_id[kept_norm])
        hierarchy = build_hierarchy(ids)

        # ---- write into a staging directory, then swap atomically-ish
        staging_parent = self.output_dir.parent
        staging_parent.mkdir(parents=True, exist_ok=True)
        staged = Path(tempfile.mkdtemp(prefix=".weft-staging-", dir=staging_parent))
        try:
            entries: list[SiteMapEntry] = []
            site_name = self.config.site.name
            site_description = None
            site_language = None
            navigation: list[NavItem] = []
            for (fetched, ex, url, chash), pid in zip(records, ids, strict=True):
                for link in ex.links:
                    if link.kind == "internal":
                        link.target_page_id = url_to_id.get(link.url)
                doc = PageDocument(
                    weft_version=SPEC_VERSION,
                    id=pid,
                    url=url,
                    title=ex.title,
                    description=ex.description,
                    language=ex.language,
                    parent=hierarchy.parent[pid],
                    children=hierarchy.children[pid],
                    sections=ex.sections,
                    links=ex.links,
                    media=ex.media,
                    meta=ex.meta,
                    structured_data=ex.structured_data,
                    source=Source(
                        url=fetched.final_url,
                        requested_url=fetched.requested_url,
                        fetched_at=fetched.fetched_at,
                        http_status=fetched.status or 0,
                        content_type=fetched.content_type,
                        source_sha256=sha256_bytes(fetched.body),
                        http_last_modified=fetched.headers.get("last-modified"),
                        etag=fetched.headers.get("etag"),
                    ),
                    freshness=Freshness(
                        extracted_at=self.now,
                        source_modified_at=ex.source_modified_at,
                        source_modified_basis=ex.source_modified_basis,
                        content_sha256=chash,
                    ),
                )
                data = model_bytes(doc)
                page_file = staged / PAGES_DIR / f"{pid}.json"
                page_file.parent.mkdir(parents=True, exist_ok=True)
                page_file.write_bytes(data)
                entries.append(
                    SiteMapEntry(
                        id=pid,
                        url=url,
                        href=f"pages/{pid}.json",
                        sha256=sha256_bytes(data),
                        title=ex.title,
                        description=ex.description,
                        parent=hierarchy.parent[pid],
                        children=hierarchy.children[pid],
                        depth=hierarchy.depth[pid],
                        excerpt=_page_excerpt(ex.sections),
                        outline=_outline(ex.sections),
                        content_sha256=chash,
                        source_modified_at=ex.source_modified_at,
                    )
                )
                if pid == hierarchy.root:
                    site_name = site_name or ex.meta.get("og:site_name") or ex.title
                    site_description = ex.description
                    site_language = ex.language
                    navigation = [
                        NavItem(text=n.text, url=n.url, page_id=url_to_id.get(n.url.split("#", 1)[0]), section_id=n.section_id)
                        for n in ex.navigation
                    ]

            site_map = SiteMap(
                weft_version=SPEC_VERSION,
                site_url=self.site_url,
                generated_at=self.now,
                root=hierarchy.root,
                pages=entries,
                navigation=navigation,
            )
            sm_bytes = model_bytes(site_map)
            (staged / SITE_MAP_PATH).parent.mkdir(parents=True, exist_ok=True)
            (staged / SITE_MAP_PATH).write_bytes(sm_bytes)

            manifest = Manifest(
                weft_version=SPEC_VERSION,
                site=SiteInfo(name=site_name, url=self.site_url, description=site_description, language=site_language),
                generator=Generator(version=__version__),
                generated_at=self.now,
                resources=Resources(
                    site_map=ResourceRef(href="weft/site-map.json", sha256=sha256_bytes(sm_bytes)),
                    pages=PagesResource(href_template="weft/pages/{page_id}.json", count=len(entries)),
                ),
                capabilities=["site-map", "pages"],
            )
            (staged / MANIFEST_PATH).write_bytes(model_bytes(manifest))
            (staged / BUILD_MARKER).write_bytes(dump_json({"generated_at": self.now.isoformat()}))
            _safe_replace_dir(self.output_dir, staged)
        except BaseException:
            shutil.rmtree(staged, ignore_errors=True)
            raise

        result.page_count = len(entries)
        build_record = {
            "generated_at": self.now.isoformat(),
            "site_url": self.site_url,
            "output_dir": str(self.config.output.directory),
            "robots_status": crawl.robots_status,
            "crawl_delay_capped": crawl.crawl_delay_capped,
            "sitemaps": crawl.sitemaps,
            "pages": result.page_count,
            "sources": source_records,
            "skipped": [{"url": s.url, "reason": s.reason} for s in crawl.skipped],
            "noindex": [redact_url(u) for u in crawl.noindex],
            "excluded": result.excluded,
            "duplicates": result.duplicates,
            "warnings": result.warnings,
        }
        write_private(self.workspace / "build.json", dump_json(build_record))
        return result
