"""The multi-page validation harness must measure correctly (it produces published numbers)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def harness():
    spec = importlib.util.spec_from_file_location("site_validation", ROOT / "benchmarks/site_validation/run.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PAGE = {
    "sections": [
        {
            "heading": "Title",
            "level": 1,
            "blocks": [{"type": "paragraph", "text": "Hello world."}],
            "sections": [
                {
                    "heading": "Part",
                    "level": 2,
                    "blocks": [
                        {"type": "list", "items": ["One"], "sublists": [[{"type": "list", "items": ["Deep"], "sublists": []}]]},
                    ],
                    "sections": [],
                },
            ],
        },
    ],
    "links": [],
}


def test_measure_page_counts_fragments_and_headings(harness):
    raw = (
        "<html><body><nav>Menu</nav><main><h1>Title</h1><p>Hello world.</p><h2>Part</h2>"
        "<ul><li>One<ul><li>Deep</li></ul></li></ul><h3>Missing</h3><p hidden>secret</p></main></body></html>"
    )
    m = harness.measure_page(raw, PAGE, "main")
    assert m["content"]["fragments"] == 6  # Title, Hello world., Part, One, Deep, Missing (hidden excluded)
    assert m["content"]["fragments_found"] == 5
    assert m["content"]["missing_examples"] == ["Missing"]
    assert m["headings"] == {"reference": 3, "found": 2, "level_match": 2, "order_lcs": 2, "missing_examples": ["Missing"]}
    assert m["all_visible"]["fragments"] == 7  # plus "Menu"


def test_permalink_glyphs_and_inline_code_in_reference_headings(harness):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup('<div><h2>Run (<code>x</code>, y)<a class="headerlink" href="#a">¶</a></h2></div>', "html.parser")
    assert harness.reference_headings(soup.div) == [(2, "Run (x, y)")]


def test_end_to_end_on_a_static_directory(harness, tmp_path):
    site = tmp_path / "site"
    (site / "docs").mkdir(parents=True)
    (site / "index.html").write_text("<html><body><main><h1>Home</h1><p>Start.</p><a href='docs/'>Docs</a></main></body></html>")
    (site / "docs/index.html").write_text("<html><body><main><h1>Docs</h1><p>Read me.</p></main></body></html>")
    server = harness.serve_directory(site, 0)
    try:
        port = server.server_address[1]
        summary = harness.run("tiny", f"http://127.0.0.1:{port}/", "main", tmp_path / "out", tmp_path / "work")
    finally:
        server.shutdown()
    assert summary["discovery"]["extracted"] == 2
    assert summary["text_fidelity"]["content_chars_pct"] == 100.0
    assert summary["hierarchy_fidelity"]["headings_found_pct"] == 100.0
    assert summary["links"] == {"internal_expected": 1, "resolved_pct": 100.0}
    assert json.loads((tmp_path / "out/tiny.summary.json").read_text())["site"] == "tiny"
