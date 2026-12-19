"""Developer-controlled configuration (``weft.yaml``).

Credentials are deliberately not part of this model: any key that looks like a
credential is rejected so secrets never end up in a source-controlled file
(BUILD.md 11.4).
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from weft_tools.schemas.representation import Classification

DEFAULT_CONFIG_FILE = "weft.yaml"
#: Default private workspace. ``.weft`` was the 0.1.0.dev0 default; it was changed
#: because the unrelated ``weft`` package on PyPI keeps its own state in ``.weft/``.
DEFAULT_WORKSPACE = ".weft-tools"
LEGACY_WORKSPACE = ".weft"
_CREDENTIAL_KEY = re.compile(r"(password|passwd|secret|token|api[_-]?key|credential)", re.I)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SiteConfig(_Strict):
    url: str
    name: str | None = None

    @field_validator("url")
    @classmethod
    def _http_url(cls, v: str) -> str:
        parts = urlsplit(v)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("site.url must be an absolute http(s) URL")
        if parts.username or parts.password:
            raise ValueError("site.url must not embed credentials")
        return v


class CrawlConfig(_Strict):
    max_pages: int = Field(default=200, ge=1, le=10_000)
    max_depth: int = Field(default=10, ge=0, le=50)
    include: list[str] = Field(default_factory=list, description="Path globs; empty means all paths.")
    exclude: list[str] = Field(default_factory=list, description="Path globs to skip.")
    seed_urls: list[str] = Field(default_factory=list, description="Extra same-site URLs to start from.")
    use_sitemap: bool = True
    respect_robots: bool = True
    requests_per_second: float = Field(default=2.0, gt=0, le=20)
    timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    max_response_bytes: int = Field(default=5_000_000, ge=10_000)
    max_redirects: int = Field(default=5, ge=0, le=10)
    user_agent: str = "WeftBot/0.1 (+https://github.com/Its-Suryakumar/agentweb)"
    drop_query_params: list[str] = Field(
        default_factory=lambda: ["utm_*", "fbclid", "gclid", "mc_cid", "mc_eid", "ref"]
    )


class ExtractionConfig(_Strict):
    exclude_selectors: list[str] = Field(
        default_factory=list,
        description=(
            "CSS selectors for visible elements that are decoration, not content (for example section "
            "numbers or a footer colophon). Matching elements are left out of the representation. The "
            "security scan still sees them in the raw HTML."
        ),
    )

    @field_validator("exclude_selectors")
    @classmethod
    def _valid_selectors(cls, v: list[str]) -> list[str]:
        import soupsieve

        for selector in v:
            if not selector.strip():
                raise ValueError("exclude_selectors entries must not be empty")
            try:
                soupsieve.compile(selector)
            except soupsieve.SelectorSyntaxError as exc:
                raise ValueError(f"invalid CSS selector {selector!r}: {exc}") from exc
        return v


class ClassificationRule(_Strict):
    pattern: str = Field(description="Path glob, e.g. '/internal/*'.")
    level: Classification


class OutputConfig(_Strict):
    directory: str = "weft-output"
    public_directory: str = "weft-public"
    workspace: str = DEFAULT_WORKSPACE


class AcceptedRisk(_Strict):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{16,64}$")
    justification: str = Field(min_length=10)
    approved_by: str = Field(min_length=1)
    expires: str | None = Field(default=None, description="ISO date after which acceptance lapses.")


class SecurityConfig(_Strict):
    block_on: str = Field(default="critical", description="Lowest severity that blocks publishing.")
    block_on_source_findings: bool = Field(
        default=False,
        description="Also block on findings only present in the raw website, not the representation.",
    )
    accepted_risks: list[AcceptedRisk] = Field(default_factory=list)

    @field_validator("block_on")
    @classmethod
    def _severity(cls, v: str) -> str:
        allowed = {"critical", "high", "medium", "low", "info"}
        if v.lower() not in allowed:
            raise ValueError(f"block_on must be one of {sorted(allowed)}")
        return v.lower()


class WeftConfig(_Strict):
    site: SiteConfig
    crawl: CrawlConfig = Field(default_factory=CrawlConfig)
    extraction: ExtractionConfig = Field(default_factory=ExtractionConfig)
    classification: list[ClassificationRule] = Field(default_factory=list)
    output: OutputConfig = Field(default_factory=OutputConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)

    @model_validator(mode="before")
    @classmethod
    def _no_credentials(cls, data: Any) -> Any:
        def walk(node: Any, path: str) -> None:
            if isinstance(node, dict):
                for key, value in node.items():
                    if isinstance(key, str) and _CREDENTIAL_KEY.search(key):
                        raise ValueError(
                            f"credential-like key '{path}{key}' is not allowed in weft.yaml; "
                            "use environment variables instead"
                        )
                    walk(value, f"{path}{key}.")
            elif isinstance(node, list):
                for item in node:
                    walk(item, path)

        walk(data, "")
        return data

    def classify(self, path: str) -> Classification:
        """Return the most restrictive classification matching ``path`` (default public)."""
        order = list(Classification)
        result = Classification.PUBLIC
        for rule in self.classification:
            if fnmatch.fnmatchcase(path, rule.pattern) and order.index(rule.level) > order.index(result):
                result = rule.level
        return result


def load_config(path: str | Path = DEFAULT_CONFIG_FILE) -> WeftConfig:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return WeftConfig.model_validate(data)


def render_default_config(url: str, name: str | None = None) -> str:
    cfg = {
        "site": {"url": url, **({"name": name} if name else {})},
        "crawl": {"max_pages": 200, "requests_per_second": 2.0, "include": [], "exclude": []},
        "classification": [],
        "output": {"directory": "weft-output", "public_directory": "weft-public"},
        "security": {"block_on": "critical", "accepted_risks": []},
    }
    header = (
        "# WEFT configuration. Never put credentials in this file.\n"
        "# Only crawl sites you own or are authorised to process.\n"
    )
    return header + yaml.safe_dump(cfg, sort_keys=False)
