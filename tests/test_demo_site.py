"""The demo site in examples/demo must keep working end to end (README and launch demo depend on it)."""

from __future__ import annotations

import functools
import json
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from weft_tools import Weft
from weft_tools.config import WeftConfig

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "examples" / "demo"
pytestmark = pytest.mark.skipif(not DEMO.is_dir(), reason="examples/demo is not part of this distribution")


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        pass


def _serve(directory: Path) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(directory)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def _build(site_dir: Path, work: Path) -> Weft:
    httpd = _serve(site_dir)
    try:
        url = f"http://127.0.0.1:{httpd.server_address[1]}/"
        cfg = WeftConfig.model_validate({"site": {"url": url}, "crawl": {"requests_per_second": 20}})
        weft = Weft(config=cfg, base_dir=work)
        weft.build()
    finally:
        httpd.shutdown()
    return weft


def test_demo_site_builds_validates_passes_and_answers(tmp_path):
    weft = _build(DEMO / "site", tmp_path)
    assert weft.build_result is not None and weft.build_result.page_count == 6
    assert weft.validate().ok
    report = weft.security_scan()
    assert not report.blocked
    assert {f.severity.value for f in report.findings} <= {"info"}
    weft.publish(approved_by="test")

    sys.path.insert(0, str(ROOT / "examples"))
    try:
        from agent_client import WeftClient
    finally:
        sys.path.pop(0)
    public = tmp_path / "weft-public"
    httpd = _serve(public)
    try:
        client = WeftClient(f"http://127.0.0.1:{httpd.server_address[1]}")
        ans = client.answer("How long is the frame warranty?")
        assert (ans.page_id, ans.section_heading) == ("support/warranty", "Frame warranty")
        ans = WeftClient(client.base_url).answer("What torque for the stem faceplate bolts?")
        assert "Stem faceplate bolts: 5 Nm" in ans.text
    finally:
        httpd.shutdown()

    bikes = json.loads((public / ".well-known/weft/pages/bikes.json").read_text())
    sizing = bikes["sections"][0]["sections"][1]["blocks"][0]
    assert sizing["headers"] == ["Frame size", "Rider height / From", "Rider height / To"]


def test_demo_leak_variant_blocks_publishing(tmp_path):
    import shutil

    site = tmp_path / "site"
    shutil.copytree(DEMO / "site", site)
    shutil.copy(DEMO / "leak/support/returns/index.html", site / "support/returns/index.html")
    weft = _build(site, tmp_path / "work")
    report = weft.security_scan()
    assert report.blocked
    assert {f.rule_id for f in report.findings if f.severity.value == "critical"} == {"connection-string"}
    secret = "Tr4ck-Refunds-91"  # gitleaks:allow (fictional password from the demo leak page)
    for path in (tmp_path / "work/.weft-tools/reports").iterdir():
        assert secret not in path.read_text(), f"secret leaked into {path.name}"
