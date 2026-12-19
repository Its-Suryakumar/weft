"""Security scan orchestration and publishing-gate decision.

Stages scanned:
1. ``source``: raw HTML captured during the build (workspace, never published).
   This includes comments, scripts and hidden elements that extraction drops.
2. ``generated``: every string (and key) in every JSON document of the
   representation, located by JSON Pointer.

Plus independent checks: schema/integrity validation, and that no page whose
path is classified as non-public appears in the representation.

The gate blocks on unaccepted *generated*-stage findings at or above
``security.block_on`` (default ``high``). Source-only findings are
reported but do not block unless ``block_on_source_findings`` is set, because
they describe the existing website rather than what WEFT would publish.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from weft_tools import __version__
from weft_tools.config import WeftConfig
from weft_tools.discovery.crawler import decode_body
from weft_tools.generation.builder import BUILD_MARKER
from weft_tools.schemas.representation import Classification
from weft_tools.security.findings import (
    Confidence,
    Finding,
    Location,
    Severity,
    Stage,
    ValueIds,
    fingerprint,
    mask_urls,
    redact,
    value_hash,
)
from weft_tools.security.scanners.builtin import RULESET_VERSION, Match, all_rules, scan_text
from weft_tools.validation.validator import validate_output

REPORT_VERSION = "0.2"  # 0.2: value_sha256 replaced by per-report value_id; fingerprint v2
MAX_SCAN_BYTES = 10_000_000

NOT_EXECUTED_ALWAYS = [
    ("source-code-repository", "No repository provided: URL-only mode cannot inspect unseen source code or private resources."),
    ("authenticated-areas", "Authenticated content is never crawled in v0.1."),
    ("javascript-rendered-content", "HTTP-only extraction; content rendered by JavaScript was not inspected."),
    ("external-scanners", "Gitleaks, Semgrep, Trivy and similar tools are not integrated in v0.1."),
    ("ai-assisted-analysis", "No AI provider is configured; no model-based classification was performed."),
    ("agent-attack-simulation", "AI red-team simulation is not implemented in v0.1."),
    ("dynamic-testing", "Active/DAST testing is out of scope for the default passive scan."),
    ("published-interfaces", "Live HTTP/MCP endpoints are not probed; the approved files are scanned instead."),
]


class GateDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: str  # "pass" | "block"
    block_on: str
    block_on_source_findings: bool
    blocking_findings: list[str] = Field(default_factory=list, description="Fingerprints.")
    reasons: list[str] = Field(default_factory=list)


class SecurityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    report_version: str = REPORT_VERSION
    tool: dict[str, Any]
    generated_at: datetime
    target: dict[str, Any]
    mode: str = "url-only"
    representation_digest: str | None
    coverage: dict[str, Any]
    validation: dict[str, Any]
    summary: dict[str, Any]
    findings: list[Finding]
    gate: GateDecision
    disclaimer: str = (
        "This report lists issues found by the checks listed under coverage.executed. "
        "It does not prove that the website or its representation is secure."
    )

    @property
    def blocked(self) -> bool:
        return self.gate.decision == "block"


# ---------------------------------------------------------------------- helpers


def representation_digest(output_dir: Path) -> str | None:
    """Digest over (path, sha256) of every representation file, used to bind approvals to content."""
    if not output_dir.is_dir():
        return None
    h = hashlib.sha256()
    for path in sorted(p for p in output_dir.rglob("*") if p.is_file() and p.name != BUILD_MARKER):
        rel = path.relative_to(output_dir).as_posix()
        h.update(f"{rel}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n".encode())
    return h.hexdigest()


def _walk_json(node: Any, pointer: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(node, dict):
        for key, value in node.items():
            child = f"{pointer}/{str(key).replace('~', '~0').replace('/', '~1')}"
            yield child + "#key", str(key)
            yield from _walk_json(value, child)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _walk_json(value, f"{pointer}/{i}")
    elif isinstance(node, str):
        yield pointer, node


_DIGEST = re.compile(r"^[0-9a-f]{64}$")


def _is_weft_digest(pointer: str, value: str) -> bool:
    """SHA-256 values WEFT computed itself (``sha256``, ``content_sha256``, ...).

    They are not website content, and random hex triggers number-based rules
    (a 15-digit run can pass the Luhn check). Only exact 64-hex values under a
    ``*sha256`` key are skipped, so nothing else can hide there.
    """
    return pointer.rsplit("/", 1)[-1].endswith("sha256") and bool(_DIGEST.match(value))


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _finding(match: Match, stage: Stage, location: Location, where: str, ids: ValueIds) -> Finding:
    rule = match.rule
    if location.url:
        location.url = mask_urls(location.url)
    return Finding(
        rule_id=rule.id,
        category=rule.category,
        title=rule.title,
        severity=match.severity,
        confidence=rule.confidence,
        stage=stage,
        location=location,
        evidence=redact(match.value) if rule.category in ("secret", "pii") else safe_evidence(match.value),
        value_id=ids(match.value),
        impact=rule.impact,
        remediation=rule.remediation,
        fingerprint=fingerprint(rule.id, stage, where, value_hash(match.value)),
        notes=list(match.notes),
    )


def safe_evidence(value: str) -> str:
    """Evidence for non-secret findings (for example a URL): secrets inside it are masked.

    Infrastructure rules match whole URLs, which can carry ``user:password@`` or
    a token in the query string; neither may reach a report or the console.
    """
    text = value
    for m in scan_text(value):
        if m.rule.category in ("secret", "pii") and m.value:
            text = text.replace(m.value, redact(m.value))
    return _short(mask_urls(text))


def _short(value: str, limit: int = 120) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


# ---------------------------------------------------------------------- stages


def _scan_sources(workspace: Path, findings: list[Finding], executed: list[str], not_executed: list[dict], ids: ValueIds) -> None:
    record_path = workspace / "build.json"
    if not record_path.is_file():
        not_executed.append({"check": "source-stage-scan", "reason": "No build record found; run `weft-tools build` first."})
        return
    record = json.loads(record_path.read_text(encoding="utf-8"))
    scanned = 0
    for src in record.get("sources", []):
        path = workspace / src["source_file"]
        if not path.is_file():
            continue
        # Decode exactly as extraction did, so a charset trick cannot hide content from the scan.
        text = decode_body(path.read_bytes()[:MAX_SCAN_BYTES], src.get("encoding") or "utf-8")
        for match in scan_text(text):
            loc = Location(file=f"{workspace.name}/{src['source_file']}", url=src["url"], line=_line_of(text, match.start))
            findings.append(_finding(match, Stage.SOURCE, loc, src["url"], ids))
        scanned += 1
    executed.append(f"source-stage-scan ({scanned} pages of raw HTML, including comments, scripts and hidden elements)")


def _scan_generated(output_dir: Path, findings: list[Finding], executed: list[str], not_executed: list[dict], ids: ValueIds) -> None:
    if not output_dir.is_dir():
        not_executed.append({"check": "generated-stage-scan", "reason": f"Output directory {output_dir} not found."})
        return
    count = 0
    for path in sorted(p for p in output_dir.rglob("*") if p.is_file() and p.name != BUILD_MARKER):
        rel = path.relative_to(output_dir).as_posix()
        raw = path.read_bytes()[:MAX_SCAN_BYTES]
        try:
            doc = json.loads(raw)
        except json.JSONDecodeError:
            text = raw.decode("utf-8", errors="replace")
            for match in scan_text(text):
                findings.append(_finding(match, Stage.GENERATED, Location(file=rel, line=_line_of(text, match.start)), rel, ids))
            count += 1
            continue
        for pointer, value in _walk_json(doc):
            if _is_weft_digest(pointer, value):
                continue
            for match in scan_text(value):
                findings.append(_finding(match, Stage.GENERATED, Location(file=rel, json_pointer=pointer), rel, ids))
        count += 1
    executed.append(f"generated-stage-scan ({count} representation files, every JSON string and key)")


def _check_classification(config: WeftConfig, output_dir: Path, findings: list[Finding], executed: list[str], ids: ValueIds) -> None:
    site_map = output_dir / ".well-known/weft/site-map.json"
    if not site_map.is_file():
        return
    data = json.loads(site_map.read_text(encoding="utf-8"))
    for entry in data.get("pages", []):
        path = urlsplit(entry.get("url", "")).path or "/"
        level = config.classify(path)
        if level is not Classification.PUBLIC:
            vh = value_hash(entry["url"])
            findings.append(
                Finding(
                    rule_id="classified-content-published",
                    category="access_boundary",
                    title=f"Page classified '{level.value}' is present in the representation",
                    severity=Severity.CRITICAL,
                    confidence=Confidence.HIGH,
                    stage=Stage.GENERATED,
                    location=Location(file=f".well-known/weft/{entry.get('href', '')}", url=mask_urls(entry["url"])),
                    evidence=mask_urls(path),
                    value_id=ids(entry["url"]),
                    impact="Content the developer classified as non-public would be exposed to agents.",
                    remediation="Rebuild so the page is excluded, or correct the classification rules.",
                    fingerprint=fingerprint("classified-content-published", Stage.GENERATED, path, vh),
                )
            )
    executed.append("access-boundary-check (classification rules vs. published pages)")


# ---------------------------------------------------------------------- policy


def _dedupe(findings: list[Finding]) -> list[Finding]:
    seen: dict[str, Finding] = {}
    for f in findings:
        if f.fingerprint in seen:
            first = seen[f.fingerprint]
            note = "additional occurrences in the same location were collapsed"
            if note not in first.notes:
                first.notes.append(note)
            continue
        seen[f.fingerprint] = f
    return list(seen.values())


def _apply_acceptances(config: WeftConfig, findings: list[Finding], today: date) -> None:
    accepted = {a.fingerprint: a for a in config.security.accepted_risks}
    for f in findings:
        risk = accepted.get(f.fingerprint)
        if risk is None:
            continue
        if risk.expires and date.fromisoformat(risk.expires) < today:
            f.notes.append(f"risk acceptance expired on {risk.expires}")
            continue
        f.accepted = True
        f.acceptance_justification = f"{risk.justification} (approved by {risk.approved_by})"


def evaluate_gate(config: WeftConfig, findings: list[Finding], validation_ok: bool) -> GateDecision:
    threshold = Severity(config.security.block_on)
    gate = GateDecision(decision="pass", block_on=threshold.value, block_on_source_findings=config.security.block_on_source_findings)
    if not validation_ok:
        gate.reasons.append("representation failed validation")
    for f in findings:
        if f.accepted or f.severity.rank < threshold.rank:
            continue
        if f.stage is Stage.SOURCE and not config.security.block_on_source_findings:
            continue
        gate.blocking_findings.append(f.fingerprint)
    if gate.blocking_findings:
        gate.reasons.append(
            f"{len(gate.blocking_findings)} unaccepted finding(s) at or above '{threshold.value}' severity"
            + ("" if config.security.block_on_source_findings else " in the generated representation")
        )
    if gate.reasons:
        gate.decision = "block"
    return gate


# ---------------------------------------------------------------------- entry point


def run_security_scan(config: WeftConfig, base_dir: str | Path = ".", now: datetime | None = None, write: bool = True) -> SecurityReport:
    base = Path(base_dir)
    now = now or datetime.now(UTC)
    output_dir = base / config.output.directory
    workspace = base / config.output.workspace
    findings: list[Finding] = []
    executed: list[str] = []
    not_executed: list[dict] = [{"check": c, "reason": r} for c, r in NOT_EXECUTED_ALWAYS]

    ids = ValueIds()  # key lives only for this scan
    validation = validate_output(output_dir)
    executed.append("schema-and-integrity-validation")
    _scan_sources(workspace, findings, executed, not_executed, ids)
    _scan_generated(output_dir, findings, executed, not_executed, ids)
    _check_classification(config, output_dir, findings, executed, ids)

    findings = _dedupe(findings)
    generated_ids = {(f.rule_id, f.value_id) for f in findings if f.stage is Stage.GENERATED}
    for f in findings:
        if f.stage is Stage.SOURCE:
            f.propagated_to_representation = (f.rule_id, f.value_id) in generated_ids
    _apply_acceptances(config, findings, now.date())
    findings.sort(key=lambda f: (-f.severity.rank, f.stage.value, f.rule_id, f.location.file or ""))

    gate = evaluate_gate(config, findings, validation.ok)
    summary = {
        "total": len(findings),
        "by_severity": {s.value: sum(1 for f in findings if f.severity is s) for s in Severity},
        "by_stage": {s.value: sum(1 for f in findings if f.stage is s) for s in Stage},
        "accepted": sum(1 for f in findings if f.accepted),
    }
    report = SecurityReport(
        tool={"name": "weft-tools", "version": __version__, "ruleset": f"builtin {RULESET_VERSION}", "rule_count": len(all_rules())},
        generated_at=now,
        target={"site_url": config.site.url, "output_dir": config.output.directory},
        representation_digest=representation_digest(output_dir),
        coverage={"executed": executed, "not_executed": not_executed},
        validation=validation.to_dict(),
        summary=summary,
        findings=findings,
        gate=gate,
    )
    if write:
        from weft_tools.security.reporting import write_reports

        write_reports(report, config, base)
    return report
