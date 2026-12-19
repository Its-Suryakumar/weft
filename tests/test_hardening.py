"""Regression tests for the December 2026 security scan findings (S1–S9)."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys

import httpx
import pytest
from conftest import make_config
from sitekit import Site
from typer.testing import CliRunner

from weft_tools.cli.main import app
from weft_tools.discovery.crawler import MAX_CRAWL_DELAY, Crawler
from weft_tools.publishing.publisher import ApprovalError, load_approved_files
from weft_tools.publishing.server import make_handler
from weft_tools.security.findings import FINGERPRINT_VALUE_HEX, ValueIds, fingerprint, mask_urls
from weft_tools.workspace import ensure_gitignored

PAGE = """<!doctype html><html lang="en"><head><title>Ops</title></head>
<body><main><h1>Ops</h1>{body}</main></body></html>"""

# Assembled at runtime so no credential-shaped literal is committed.
URL_PASSWORD = "Pr0be" + "-P4ss-" + "77"
QUERY_TOKEN = "QueryT0ken" + "Value99xyz"
SSN = "078-" + "05-" + "1120"


def _site(body: str) -> Site:
    return Site(overrides={"/contact": PAGE.format(body=body)})


# ---------------------------------------------------------------- S1


def test_url_credentials_never_reach_reports_or_console(build_site, tmp_path, monkeypatch):
    body = (
        f'<p><a href="https://admin:{URL_PASSWORD}@internal.ops.invalid/">ops</a></p>'
        f'<p><a href="https://ops.invalid/admin/?token={QUERY_TOKEN}">admin</a></p>'
    )
    aw, _ = build_site(_site(body))
    report = aw.security_scan()
    rules = {f.rule_id for f in report.findings}
    assert {"internal-hostname", "sensitive-path"} <= rules  # the checks still fire

    reports = tmp_path / ".weft-tools/reports"
    for path in reports.iterdir():
        text = path.read_text()
        assert URL_PASSWORD not in text, path.name
        assert QUERY_TOKEN not in text, path.name

    monkeypatch.chdir(tmp_path)
    (tmp_path / "weft.yaml").write_text(json.dumps(aw.config.model_dump(mode="json")))
    # The CLI needs a reachable site only for build; scan works on existing output.
    out = CliRunner().invoke(app, ["security", "scan"]).output
    assert "internal-hostname" in out
    assert URL_PASSWORD not in out and QUERY_TOKEN not in out


def test_mask_urls():
    masked = mask_urls(f"see https://admin:{URL_PASSWORD}@h.invalid/x?token={QUERY_TOKEN}&a=1 now")
    assert URL_PASSWORD not in masked and QUERY_TOKEN not in masked
    assert "https://***@h.invalid/x?token=***&a=*** now" in masked
    assert mask_urls("postgres://u:p/w@db/x") == "postgres://***@db/x"  # "/" in a password


# ---------------------------------------------------------------- S2


def test_reports_hold_no_reversible_value_hash(build_site, tmp_path):
    aw, _ = build_site(_site(f"<p>SSN {SSN}</p>"))
    first = aw.security_scan()
    raw = (tmp_path / ".weft-tools/reports/security-report.json").read_text()
    assert hashlib.sha256(SSN.encode()).hexdigest() not in raw
    assert "value_sha256" not in raw
    ssn = [f for f in first.findings if f.rule_id == "us-ssn"]
    assert ssn and all(f.value_id != hashlib.sha256(SSN.encode()).hexdigest()[:32] for f in ssn)

    second = aw.security_scan()
    fp1 = {f.fingerprint for f in first.findings if f.rule_id == "us-ssn"}
    fp2 = {f.fingerprint for f in second.findings if f.rule_id == "us-ssn"}
    assert fp1 == fp2  # stable across runs: accepted risks keep matching
    ids1 = {f.value_id for f in first.findings if f.rule_id == "us-ssn"}
    ids2 = {f.value_id for f in second.findings if f.rule_id == "us-ssn"}
    assert ids1.isdisjoint(ids2)  # keyed per scan: not comparable across reports


def test_value_ids_correlate_within_one_scan():
    ids = ValueIds()
    assert ids("a") == ids("a") != ids("b")
    assert ValueIds()("a") != ids("a")


def test_fingerprint_uses_only_a_few_bits_of_the_value():
    from weft_tools.security.findings import Stage

    h1 = "abcd" + "0" * 60
    h2 = "abcd" + "f" * 60  # same leading bits, different value
    assert FINGERPRINT_VALUE_HEX == 4
    assert fingerprint("r", Stage.GENERATED, "x", h1) == fingerprint("r", Stage.GENERATED, "x", h2)
    assert fingerprint("r", Stage.GENERATED, "x", h1) != fingerprint("r", Stage.GENERATED, "x", "abce" + "0" * 60)


# ---------------------------------------------------------------- S3


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_workspace_is_private(build_site, tmp_path):
    aw, _ = build_site()
    aw.publish(approved_by="tester")
    ws = tmp_path / ".weft-tools"
    for path in [ws, *ws.rglob("*")]:
        mode = stat.S_IMODE(path.stat().st_mode)
        assert mode == (0o700 if path.is_dir() else 0o600), (path, oct(mode))


def test_init_adds_private_directories_to_gitignore(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".gitignore").write_text("node_modules/")  # no trailing newline
    result = CliRunner().invoke(app, ["init", "--url", "https://example.com/"])
    assert result.exit_code == 0, result.output
    assert "added .weft-tools/, weft-output/ to .gitignore" in result.output
    lines = (tmp_path / ".gitignore").read_text().splitlines()
    assert lines[0] == "node_modules/" and ".weft-tools/" in lines and "weft-output/" in lines
    assert "weft-public/" not in lines  # the approved snapshot is the user's to deploy
    assert ensure_gitignored(tmp_path, [".weft-tools/", "weft-output/"]) == []  # idempotent


def test_init_can_skip_gitignore(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(app, ["init", "--url", "https://example.com/", "--no-gitignore"])
    assert result.exit_code == 0 and "reminder: never commit" in result.output
    assert not (tmp_path / ".gitignore").exists()


# ---------------------------------------------------------------- S4


def _tamper(tmp_path, rel: str, data: bytes) -> None:
    approval_path = tmp_path / ".weft-tools/approval.json"
    approval = json.loads(approval_path.read_text())
    approval["files"][rel] = hashlib.sha256(data).hexdigest()
    approval_path.write_text(json.dumps(approval))


@pytest.mark.parametrize("rel", ["../outside.txt", "/etc/hostname", ".well-known/../../outside.txt", "a\\..\\b"])
def test_approval_record_cannot_point_outside_public_dir(build_site, tmp_path, rel):
    aw, _ = build_site()
    aw.publish(approved_by="tester")
    data = b"not for agents"
    (tmp_path / "outside.txt").write_bytes(data)
    _tamper(tmp_path, rel, data)
    with pytest.raises(ApprovalError, match="outside the public directory"):
        load_approved_files(aw.config, tmp_path)


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks")
def test_approval_rejects_symlinked_parent_directory(build_site, tmp_path):
    aw, _ = build_site()
    aw.publish(approved_by="tester")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "x.json").write_bytes(b"{}")
    os.symlink(elsewhere, tmp_path / "weft-public/linked")
    _tamper(tmp_path, "linked/x.json", b"{}")
    with pytest.raises(ApprovalError, match="not a regular file"):
        load_approved_files(aw.config, tmp_path)


# ---------------------------------------------------------------- S5


def test_crawl_delay_is_capped():
    base = "https://site.test/"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nCrawl-delay: 100000\n")
        if request.url.path == "/":
            return httpx.Response(200, html='<a href="/b">b</a>', headers={"content-type": "text/html"})
        return httpx.Response(200, html="<p>b</p>", headers={"content-type": "text/html"})

    sleeps: list[float] = []
    cfg = make_config(base, crawl={"use_sitemap": False, "max_pages": 2})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = Crawler(cfg.site.url, cfg.crawl, client=client, sleep=sleeps.append).crawl()
    assert len(result.pages) == 2
    assert result.crawl_delay_capped == 100000
    assert sleeps and max(sleeps) <= MAX_CRAWL_DELAY


# ---------------------------------------------------------------- S6


def test_example_agent_follows_only_same_origin_http_links():
    from agent_client import WeftClient

    client = WeftClient("http://127.0.0.1:9/")
    for url in ("file:///etc/passwd", "http://other.invalid/.well-known/weft.json", "http://127.0.0.1:10/x"):
        with pytest.raises(ValueError, match="refusing to follow"):
            client._get(url)


# ---------------------------------------------------------------- S9


def test_preview_server_has_a_request_timeout():
    assert make_handler({}).timeout == 10
