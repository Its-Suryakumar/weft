"""Validation of a generated AgentWeb representation directory.

Checks performed:
- every document validates against its schema (unknown fields rejected)
- references from the manifest and site map resolve *inside* the output dir
- SHA-256 digests in the manifest and site map match the referenced bytes
- page ids, parent/child links and internal link targets are consistent
- the directory contains no files outside the representation (e.g. reports)
"""

from __future__ import annotations

import json
import posixpath
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from agentweb import SPEC_VERSION
from agentweb.generation.builder import BUILD_MARKER, MANIFEST_PATH, sha256_bytes
from agentweb.schemas.representation import Manifest, PageDocument, SiteMap


@dataclass
class Issue:
    code: str
    message: str
    file: str | None = None


@dataclass
class ValidationReport:
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)
    files_checked: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def error(self, code: str, message: str, file: str | None = None) -> None:
        self.errors.append(Issue(code, message, file))

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "errors": [vars(i) for i in self.errors],
            "warnings": [vars(i) for i in self.warnings],
            "files_checked": self.files_checked,
        }


def _resolve(base_file: str, href: str) -> str | None:
    """Resolve a relative reference against a file path inside the output dir."""
    if "://" in href or href.startswith("/") or "\\" in href:
        return None
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(base_file), href))
    if joined.startswith("..") or joined.startswith("/"):
        return None
    return joined


def _load(root: Path, rel: str, report: ValidationReport) -> bytes | None:
    path = root / rel
    if not path.is_file():
        report.error("missing_file", f"referenced file does not exist: {rel}", rel)
        return None
    report.files_checked.append(rel)
    return path.read_bytes()


def validate_output(output_dir: str | Path) -> ValidationReport:
    root = Path(output_dir)
    report = ValidationReport()
    if not root.is_dir():
        report.error("missing_output", f"output directory not found: {root}")
        return report

    expected: set[str] = {MANIFEST_PATH, BUILD_MARKER}
    raw = _load(root, MANIFEST_PATH, report)
    if raw is None:
        return report
    try:
        manifest = Manifest.model_validate_json(raw)
    except ValidationError as exc:
        report.error("schema", f"manifest invalid: {exc.errors()[:3]}", MANIFEST_PATH)
        return report
    if manifest.agentweb_version != SPEC_VERSION:
        report.error("version", f"unsupported agentweb_version {manifest.agentweb_version}", MANIFEST_PATH)

    sm_path = _resolve(MANIFEST_PATH, manifest.resources.site_map.href)
    if sm_path is None:
        report.error("bad_reference", "site_map href escapes the output directory", MANIFEST_PATH)
        return report
    expected.add(sm_path)
    sm_raw = _load(root, sm_path, report)
    if sm_raw is None:
        return report
    if sha256_bytes(sm_raw) != manifest.resources.site_map.sha256:
        report.error("digest_mismatch", "site-map sha256 does not match manifest", sm_path)
    try:
        site_map = SiteMap.model_validate_json(sm_raw)
    except ValidationError as exc:
        report.error("schema", f"site-map invalid: {exc.errors()[:3]}", sm_path)
        return report

    ids = [e.id for e in site_map.pages]
    id_set = set(ids)
    if len(ids) != len(id_set):
        report.error("duplicate_id", "site map contains duplicate page ids", sm_path)
    if manifest.resources.pages.count != len(ids):
        report.error("count_mismatch", "manifest page count differs from site map", MANIFEST_PATH)
    if site_map.root is not None and site_map.root not in id_set:
        report.error("bad_root", f"root page {site_map.root!r} not in site map", sm_path)

    template = manifest.resources.pages.href_template
    for entry in site_map.pages:
        page_rel = _resolve(sm_path, entry.href)
        if page_rel is None:
            report.error("bad_reference", f"page href escapes output dir: {entry.href}", sm_path)
            continue
        via_template = _resolve(MANIFEST_PATH, template.replace("{page_id}", entry.id))
        if via_template != page_rel:
            report.error("template_mismatch", f"href for {entry.id} disagrees with href_template", sm_path)
        expected.add(page_rel)
        page_raw = _load(root, page_rel, report)
        if page_raw is None:
            continue
        if sha256_bytes(page_raw) != entry.sha256:
            report.error("digest_mismatch", f"page {entry.id} sha256 does not match site map", page_rel)
        try:
            page = PageDocument.model_validate_json(page_raw)
        except ValidationError as exc:
            report.error("schema", f"page invalid: {exc.errors()[:3]}", page_rel)
            continue
        if page.id != entry.id or page.url != entry.url:
            report.error("entry_mismatch", f"page document {page_rel} disagrees with its site-map entry", page_rel)
        if page.parent != entry.parent or sorted(page.children) != sorted(entry.children):
            report.error("hierarchy_mismatch", f"page {entry.id} hierarchy differs from site map", page_rel)
        if entry.parent is not None and entry.parent not in id_set:
            report.error("bad_parent", f"page {entry.id} has unknown parent {entry.parent}", sm_path)
        for child in entry.children:
            if child not in id_set:
                report.error("bad_child", f"page {entry.id} lists unknown child {child}", sm_path)
        for link in page.links:
            if link.target_page_id is not None and link.target_page_id not in id_set:
                report.error("bad_link_target", f"link to unknown page {link.target_page_id}", page_rel)
        if page.content_provenance.value != "source":
            report.error("provenance", "page content must be source-provenance in v0.1", page_rel)

    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        if rel not in expected:
            report.error("unexpected_file", f"file is not part of the representation: {rel}", rel)
    for path in root.rglob("*"):
        if path.is_symlink():
            report.error("symlink", "symlinks are not allowed in the output", path.relative_to(root).as_posix())
    return report


def load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))
