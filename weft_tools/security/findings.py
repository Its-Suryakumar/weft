"""Finding model, severity ordering, redaction and fingerprints.

Raw sensitive values never leave this module. A :class:`Finding` stores only:

- a redacted preview (``evidence``);
- ``value_id``: an HMAC of the value under a random key that exists only for
  one scan, so equal values in one report share an id, but the id cannot be
  reversed or compared with another report;
- a ``fingerprint`` that is stable across runs and machines (so accepted risks
  keep matching) but includes only 16 bits of the value's hash. Brute-forcing
  it leaves tens of thousands of candidates for a 9-digit number, so it does
  not identify low-entropy values such as card or social security numbers.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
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
    GENERATED = "generated"  # the WEFT representation that would be published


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
    value_id: str = Field(
        description="Keyed hash of the matched value, unique to this report: equal values share an id. "
        "It cannot be reversed or compared across reports."
    )
    impact: str
    remediation: str
    fingerprint: str
    propagated_to_representation: bool | None = Field(
        default=None, description="Source-stage only: whether the same value appears in the representation."
    )
    accepted: bool = False
    acceptance_justification: str | None = None
    notes: list[str] = Field(default_factory=list)


# Bits of the value's SHA-256 that go into a fingerprint. Enough to tell two
# different values at the same location apart (collision chance 1 in 65,536),
# too few to recover the value by brute force.
FINGERPRINT_VALUE_HEX = 4


def value_hash(value: str) -> str:
    """Plain SHA-256 of a value. In memory only: never written to a report."""
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()


class ValueIds:
    """Per-scan keyed ids: correlation inside one report without a reversible hash."""

    def __init__(self, key: bytes | None = None) -> None:
        self._key = key or secrets.token_bytes(32)

    def __call__(self, value: str) -> str:
        return hmac.new(self._key, value.encode("utf-8", errors="replace"), hashlib.sha256).hexdigest()[:32]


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


# Over-masking is acceptable in a report; under-masking is not, so "/" is allowed
# in the user-info part (a password may contain it).
_URL_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s@'\"<>]+@")
_QUERY_VALUE = re.compile(r"([?&;][^=&#\s'\"<>]+=)[^&#\s'\"<>]+")


def mask_urls(text: str) -> str:
    """Hide credentials in URLs inside free text: ``user:pass@`` and every query value."""
    text = _URL_USERINFO.sub(r"\1***@", text)
    return _QUERY_VALUE.sub(r"\1***", text)


def fingerprint(rule_id: str, stage: Stage, where: str, vhash: str) -> str:
    """Stable id independent of line numbers, so accepted risks survive unrelated edits.

    ``vhash`` is the value's plain SHA-256; only its first
    :data:`FINGERPRINT_VALUE_HEX` hex digits are used (see module docstring).
    """
    partial = vhash[:FINGERPRINT_VALUE_HEX]
    return hashlib.sha256(f"v2|{rule_id}|{stage.value}|{where}|{partial}".encode()).hexdigest()[:24]
