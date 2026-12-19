"""Publishing gate: produce an approved, immutable snapshot of the representation.

``publish`` never trusts an earlier report: it re-runs validation and the
security scan against the current output, and only if the gate passes does it
copy the representation into the public directory and record an approval
(digests of every approved file) in the workspace. ``serve`` refuses to serve
anything that does not match that approval.

Publishing here means "approved for deployment". Copying the snapshot to a
production web server remains an explicit developer action.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from weft_tools.config import LEGACY_WORKSPACE, WeftConfig
from weft_tools.generation.builder import BUILD_MARKER, _safe_replace_dir, dump_json
from weft_tools.security.engine import SecurityReport, representation_digest, run_security_scan
from weft_tools.workspace import write_private

APPROVAL_FILE = "approval.json"


class PublishBlocked(Exception):
    def __init__(self, reasons: list[str], report: SecurityReport | None = None) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons
        self.report = report


class ApprovalError(Exception):
    pass


@dataclass
class PublishResult:
    public_dir: Path
    approval_path: Path
    files: dict[str, str]
    report: SecurityReport


def publish(config: WeftConfig, base_dir: str | Path = ".", *, approved_by: str) -> PublishResult:
    if not approved_by.strip():
        raise ValueError("approved_by is required: publishing is an explicit developer decision")
    base = Path(base_dir)
    output_dir = base / config.output.directory
    public_dir = base / config.output.public_directory
    workspace = base / config.output.workspace

    digest_before = representation_digest(output_dir)
    report = run_security_scan(config, base)
    if report.blocked:
        raise PublishBlocked(report.gate.reasons, report)
    if digest_before is None or report.representation_digest != digest_before:
        raise PublishBlocked(["representation changed during the security scan"], report)

    files: dict[str, str] = {}
    staged = Path(tempfile.mkdtemp(prefix=".weft-publish-", dir=public_dir.parent if public_dir.parent.exists() else base))
    try:
        for src in sorted(p for p in output_dir.rglob("*") if p.is_file() and p.name != BUILD_MARKER):
            rel = src.relative_to(output_dir).as_posix()
            dest = staged / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = src.read_bytes()
            dest.write_bytes(data)
            files[rel] = hashlib.sha256(data).hexdigest()
        now = datetime.now(UTC)
        (staged / BUILD_MARKER).write_bytes(dump_json({"approved_at": now.isoformat()}))
        if representation_digest(staged) != digest_before:
            raise PublishBlocked(["snapshot digest differs from the scanned representation"], report)
        _safe_replace_dir(public_dir, staged)
    except BaseException:
        shutil.rmtree(staged, ignore_errors=True)
        raise

    report_path = workspace / "reports" / "security-report.json"
    approval = {
        "approved_at": now.isoformat(),
        "approved_by": approved_by,
        "representation_digest": digest_before,
        "public_directory": config.output.public_directory,
        "files": files,
        "security_report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest() if report_path.is_file() else None,
        "gate": report.gate.model_dump(mode="json"),
        "summary": report.summary,
    }
    approval_path = workspace / APPROVAL_FILE
    write_private(approval_path, dump_json(approval))
    return PublishResult(public_dir=public_dir, approval_path=approval_path, files=files, report=report)


def _approved_path(public_dir: Path, root: Path, rel: str) -> Path:
    """Resolve an approval-record path, refusing anything outside the public directory.

    The approval record is trusted only as far as its paths stay inside
    ``public_dir``: absolute paths, ``..`` segments and symlinks anywhere on the
    way (not only the final file) are rejected.
    """
    parts = PurePosixPath(rel).parts
    if not rel or rel.startswith(("/", "\\")) or "\\" in rel or ".." in parts or ":" in rel:
        raise ApprovalError(f"approval record lists a path outside the public directory: {rel!r}")
    path = public_dir
    for part in parts:
        path = path / part
        if path.is_symlink():
            raise ApprovalError(f"approved file missing or not a regular file: {rel}")
    if not path.resolve().is_relative_to(root):
        raise ApprovalError(f"approval record lists a path outside the public directory: {rel!r}")
    return path


def load_approved_files(config: WeftConfig, base_dir: str | Path = ".") -> dict[str, bytes]:
    """Return approved files (path -> bytes) after verifying them against the approval record."""
    base = Path(base_dir)
    approval_path = base / config.output.workspace / APPROVAL_FILE
    public_dir = base / config.output.public_directory
    if not approval_path.is_file():
        hint = ""
        legacy = base / LEGACY_WORKSPACE / APPROVAL_FILE
        if config.output.workspace != LEGACY_WORKSPACE and legacy.is_file():
            hint = (
                f" (found {LEGACY_WORKSPACE}/{APPROVAL_FILE} from an older version: run "
                "`weft-tools publish` again, or set output.workspace: .weft in weft.yaml)"
            )
        raise ApprovalError("no approval record found; run `weft-tools publish` first" + hint)
    approval = json.loads(approval_path.read_text(encoding="utf-8"))
    expected: dict[str, str] = approval["files"]
    files: dict[str, bytes] = {}
    root = public_dir.resolve()
    for rel, digest in expected.items():
        path = _approved_path(public_dir, root, rel)
        if not path.is_file():
            raise ApprovalError(f"approved file missing or not a regular file: {rel}")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ApprovalError(f"approved file was modified after approval: {rel}")
        files[rel] = data
    for path in public_dir.rglob("*"):
        if path.is_file() and path.name != BUILD_MARKER:
            rel = path.relative_to(public_dir).as_posix()
            if rel not in expected:
                raise ApprovalError(f"unapproved file present in public directory: {rel}")
    return files
