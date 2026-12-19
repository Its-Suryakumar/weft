"""Package naming and installation contract (Phase 1).

The import package and command must not be ``weft``: an unrelated PyPI
project installs both. These tests pin the chosen names so a regression is
caught before release.
"""

from __future__ import annotations

import json
import subprocess
import sys
from importlib.metadata import distribution

import pytest
from conftest import make_config

import weft_tools
from weft_tools.config import DEFAULT_WORKSPACE, LEGACY_WORKSPACE, OutputConfig
from weft_tools.publishing.publisher import ApprovalError, load_approved_files


def test_public_api():
    assert weft_tools.Weft.__name__ == "Weft"
    assert weft_tools.SPEC_VERSION == "0.1"
    assert set(weft_tools.__all__) == {"Weft", "SPEC_VERSION", "__version__"}


def test_distribution_metadata():
    dist = distribution("weft-tools")
    scripts = {ep.name: ep.value for ep in dist.entry_points if ep.group == "console_scripts"}
    assert scripts == {"weft-tools": "weft_tools.cli.main:app"}, "no `weft` command: it collides with PyPI `weft`"
    assert dist.version == weft_tools.__version__
    assert dist.metadata["License-Expression"] == "Apache-2.0"
    top_level = {f.parts[0] for f in dist.files or [] if f.suffix == ".py"}
    assert "weft" not in top_level


def test_python_dash_m_runs_cli():
    out = subprocess.run([sys.executable, "-m", "weft_tools", "version"], capture_output=True, text=True, check=True)
    assert out.stdout.startswith(f"weft-tools {weft_tools.__version__} (representation format 0.1)")


def test_published_format_names_unchanged():
    """The tool was renamed; the representation format was not (no consumer breakage)."""
    from weft_tools.generation.builder import MANIFEST_PATH, SITE_MAP_PATH
    from weft_tools.schemas.representation import Generator

    assert MANIFEST_PATH == ".well-known/weft.json"
    assert SITE_MAP_PATH == ".well-known/weft/site-map.json"
    assert Generator(version="x").name == "weft"


def test_default_workspace_does_not_collide():
    assert DEFAULT_WORKSPACE == ".weft-tools"
    assert OutputConfig().workspace == DEFAULT_WORKSPACE
    assert LEGACY_WORKSPACE == ".weft"


def test_legacy_workspace_hint(tmp_path):
    cfg = make_config("https://example.com")
    legacy = tmp_path / LEGACY_WORKSPACE
    legacy.mkdir()
    (legacy / "approval.json").write_text(json.dumps({"files": {}}))
    with pytest.raises(ApprovalError, match=r"older version.*output\.workspace: \.weft"):
        load_approved_files(cfg, tmp_path)


def test_no_legacy_hint_without_legacy_workspace(tmp_path):
    with pytest.raises(ApprovalError) as exc:
        load_approved_files(make_config("https://example.com"), tmp_path)
    assert "older version" not in str(exc.value)
