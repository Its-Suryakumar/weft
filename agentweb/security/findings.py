"""Finding model, severity ordering, redaction and fingerprints.

Raw sensitive values never leave this module: a :class:`Finding` stores only a
redacted preview and a SHA-256 of the value (for correlation and fingerprints).
"""

from __future__ import annotations

import hashlib
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @property
    def rank(self) -> int:
        return {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}[self.value]


class Confidence(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Stage(str, Enum):
    SOURCE = "source"  # raw HTML fetched from the website
    GENERATED = "generated"  # the AgentWeb representation that would be published


class Location(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str | None = Field(default=None, description="Path relative to the output dir or workspace.")
    url: str | None = None
    line: int | None = None
    json_pointer: str | None = None


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    category: str
    title: str
    severity: Severity
    confidence: Confidence
    stage: Stage
    location: Location
    evidence: str = Field(description="Redacted preview; never the full value.")
    value_sha256: str = Field(description="SHA-256 of the matched value, for correlation without disclosure.")
    impact: str
    remediation: str
    fingerprint: str
    propagated_to_representation: bool | None = Field(
        default=None, description="Source-stage only: whether the same value appears in the representation."
    )
    accepted: bool = False
    acceptance_justification: str | None = None
    notes: list[str] = Field(default_factory=list)


def value_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()


def redact(value: str, keep: int = 4) -> str:
    """Return a non-reversible preview such as ``AKIA…[20 chars]``."""
    value = value.strip()
    if "@" in value and " " not in value and value.count("@") == 1 and "://" not in value:
        local, domain = value.split("@", 1)
        return f"{local[:1]}***@{domain}"
    if len(value) <= 8:
        keep = min(keep, 1)
    elif len(value) <= 16:
        keep = min(keep, 2)
    return f"{value[:keep]}…[{len(value)} chars]"


def fingerprint(rule_id: str, stage: Stage, where: str, vhash: str) -> str:
    """Stable id independent of line numbers, so accepted risks survive unrelated edits."""
    return hashlib.sha256(f"{rule_id}|{stage.value}|{where}|{vhash}".encode()).hexdigest()[:24]
