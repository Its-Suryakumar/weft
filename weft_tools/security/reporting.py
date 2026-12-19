"""Security report writers (JSON and SARIF 2.1.0).

Reports are developer-facing and are written to the workspace. Writing them
anywhere inside the output or public directory is refused, so a report can
never become part of the published representation (BUILD.md 2.2).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from weft_tools import __version__
from weft_tools.config import WeftConfig
from weft_tools.security.engine import SecurityReport
from weft_tools.security.findings import Severity, Stage
from weft_tools.security.scanners.builtin import all_rules
from weft_tools.workspace import private_dir, write_private

_SARIF_LEVEL = {
    Severity.CRITICAL: "error",
    Severity.HIGH: "error",
    Severity.MEDIUM: "warning",
    Severity.LOW: "note",
    Severity.INFO: "note",
}
_SECURITY_SEVERITY = {
    Severity.CRITICAL: "9.5",
    Severity.HIGH: "8.0",
    Severity.MEDIUM: "5.5",
    Severity.LOW: "3.0",
    Severity.INFO: "0.0",
}


def report_dir(config: WeftConfig, base_dir: Path) -> Path:
    target = (base_dir / config.output.workspace / "reports").resolve()
    for forbidden in (config.output.directory, config.output.public_directory):
        root = (base_dir / forbidden).resolve()
        if target == root or root in target.parents:
            raise RuntimeError(f"refusing to write security reports inside {root}")
    return target


def to_sarif(report: SecurityReport) -> dict[str, Any]:
    rules = [
        {
            "id": r.id,
            "name": r.title,
            "shortDescription": {"text": r.title},
            "help": {"text": r.remediation},
            "properties": {"category": r.category, "security-severity": _SECURITY_SEVERITY[r.severity]},
        }
        for r in all_rules()
    ]
    rules.append(
        {
            "id": "classified-content-published",
            "name": "Classified content published",
            "shortDescription": {"text": "Non-public page present in the representation"},
            "help": {"text": "Rebuild so the page is excluded, or correct classification rules."},
            "properties": {"category": "access_boundary", "security-severity": "9.5"},
        }
    )
    results = []
    for f in report.findings:
        loc = f.location
        if f.stage is Stage.SOURCE and loc.url:
            artifact = {"uri": loc.url}
        else:
            artifact = {"uri": loc.file or "", "uriBaseId": "WEFT_OUTPUT"}
        physical: dict[str, Any] = {"artifactLocation": artifact}
        if loc.line:
            physical["region"] = {"startLine": loc.line}
        message = f"{f.title} [{f.stage.value}] evidence: {f.evidence}"
        if loc.json_pointer:
            message += f" at {loc.json_pointer}"
        result: dict[str, Any] = {
            "ruleId": f.rule_id,
            "level": _SARIF_LEVEL[f.severity],
            "message": {"text": message},
            "locations": [{"physicalLocation": physical}],
            "partialFingerprints": {"weftFingerprint/v2": f.fingerprint},
            "properties": {"severity": f.severity.value, "confidence": f.confidence.value, "stage": f.stage.value},
        }
        if f.accepted:
            result["suppressions"] = [{"kind": "external", "justification": f.acceptance_justification or ""}]
        results.append(result)
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "WEFT",
                        "version": __version__,
                        "informationUri": "https://github.com/Its-Suryakumar/weft",
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }


def write_reports(report: SecurityReport, config: WeftConfig, base_dir: Path) -> dict[str, Path]:
    out = report_dir(config, base_dir)
    private_dir(out.parent)
    private_dir(out)
    json_path = out / "security-report.json"
    sarif_path = out / "security-report.sarif"
    write_private(json_path, report.model_dump_json(indent=2) + "\n")
    write_private(sarif_path, json.dumps(to_sarif(report), indent=2) + "\n")
    return {"json": json_path, "sarif": sarif_path}
