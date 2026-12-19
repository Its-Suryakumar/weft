"""Private workspace files and git hygiene.

The workspace holds raw crawled HTML (which contains whatever secrets the site
exposes), security reports and the approval record. It is created readable by
the current user only (directories 0700, files 0600). On systems without POSIX
permissions (Windows) the modes are ignored.

``weft-output/`` (unapproved staging output) can also contain secrets until the
gate has passed, so both are added to ``.gitignore`` by ``weft-tools init``.
"""

from __future__ import annotations

import os
from pathlib import Path

DIR_MODE = 0o700
FILE_MODE = 0o600


def private_dir(path: Path) -> Path:
    """Create ``path`` (and parents) and restrict it to the current user."""
    path.mkdir(parents=True, exist_ok=True, mode=DIR_MODE)
    os.chmod(path, DIR_MODE)
    return path


def write_private(path: Path, data: bytes | str) -> None:
    """Write ``data`` to ``path`` with mode 0600, also when the file already exists."""
    private_dir(path.parent)
    raw = data.encode("utf-8") if isinstance(data, str) else data
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
    with os.fdopen(fd, "wb") as fh:
        fh.write(raw)
    os.chmod(path, FILE_MODE)


def ensure_gitignored(directory: Path, entries: list[str]) -> list[str]:
    """Append missing ``entries`` to ``directory/.gitignore``; return the ones added."""
    gitignore = directory / ".gitignore"
    existing = gitignore.read_text(encoding="utf-8") if gitignore.is_file() else ""
    present = {line.strip().rstrip("/") for line in existing.splitlines()}
    missing = [e for e in entries if e.rstrip("/") not in present and "/" + e.rstrip("/") not in present]
    if missing:
        prefix = "" if not existing or existing.endswith("\n") else "\n"
        block = "# WEFT: raw pages, reports and unapproved output can contain secrets\n" + "\n".join(missing) + "\n"
        with gitignore.open("a", encoding="utf-8") as fh:
            fh.write(prefix + block)
    return missing
