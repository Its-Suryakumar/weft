"""Publishing gate, HTTP serving and an independent agent consuming the result over real sockets."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest
from agent_client import WeftClient
from sitekit import LocalServer, Site, site_handler
from typer.testing import CliRunner

from weft_tools.cli.main import app
from weft_tools.publishing.publisher import ApprovalError, PublishBlocked, load_approved_files
from weft_tools.publishing.server import make_server

NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _serve(files):
    server = make_server(files, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address[:2]
    return server, f"http://{host}:{port}"


def test_publish_blocked_on_leak_writes_nothing(build_site, tmp_path, secrets):
    site = Site(overrides={"/contact": f"<html><body><main><h1>C</h1><p>{secrets.stripe_key}</p></main></body></html>"})
    aw, _ = build_site(site)
    with pytest.raises(PublishBlocked):
        aw.publish(approved_by="tester")
    assert not (tmp_path / "weft-public").exists()
    assert not (tmp_path / ".weft-tools/approval.json").exists()


def test_publish_requires_an_approver(build_site):
    aw, _ = build_site()
    with pytest.raises(ValueError):
        aw.publish(approved_by="  ")


def test_publish_and_tamper_detection(build_site, tmp_path):
    aw, _ = build_site()
    result = aw.publish(approved_by="tester")
    assert ".well-known/weft.json" in result.files and len(result.files) == 9
    approval = json.loads((tmp_path / ".weft-tools/approval.json").read_text())
    assert approval["approved_by"] == "tester" and approval["gate"]["decision"] == "pass"
    files = load_approved_files(aw.config, tmp_path)
    assert set(files) == set(result.files)

    public = tmp_path / "weft-public"
    (public / ".well-known/weft/extra.json").write_text("{}")
    with pytest.raises(ApprovalError, match="unapproved file"):
        load_approved_files(aw.config, tmp_path)
    (public / ".well-known/weft/extra.json").unlink()
    about = public / ".well-known/weft/pages/about.json"
    about.write_text(about.read_text().replace("Education", "Injected"))
    with pytest.raises(ApprovalError, match="modified after approval"):
        load_approved_files(aw.config, tmp_path)


def test_server_serves_only_approved_files(build_site, tmp_path):
    aw, _ = build_site()
    aw.publish(approved_by="tester")
    server, base = _serve(load_approved_files(aw.config, tmp_path))
    try:
        with NO_PROXY.open(base + "/.well-known/weft.json") as resp:
            assert resp.status == 200
            assert resp.headers["Content-Type"] == "application/json; charset=utf-8"
            assert resp.headers["X-Content-Type-Options"] == "nosniff"
            etag = resp.headers["ETag"]
        req = urllib.request.Request(base + "/.well-known/weft.json", headers={"If-None-Match": etag})
        with pytest.raises(urllib.error.HTTPError) as not_modified:
            NO_PROXY.open(req)
        assert not_modified.value.code == 304
        for path in ("/", "/.weft-build.json", "/.well-known/../.weft-tools/approval.json", "/etc/passwd"):
            with pytest.raises(urllib.error.HTTPError) as err:
                NO_PROXY.open(base + path)
            assert err.value.code == 404, path
    finally:
        server.shutdown()
        server.server_close()


def test_end_to_end_independent_agent(tmp_path):
    """Real HTTP site -> crawl -> build -> validate -> scan -> publish -> serve -> independent agent."""
    from conftest import make_config

    from weft_tools import Weft

    site = Site()
    with LocalServer(site_handler(site)) as origin:
        site.base = origin.base
        aw = Weft(config=make_config(origin.base), base_dir=tmp_path)
        aw.build()
    assert aw.build_result.page_count == 7
    assert aw.validate().ok
    aw.publish(approved_by="e2e-test")

    server, base = _serve(load_approved_files(aw.config, tmp_path))
    try:
        agent = WeftClient(base)
        answer = agent.answer("Where did she study for her degrees?")
        assert answer.page_id == "about" and answer.section_heading == "Education"
        assert "Example University" in answer.text
        assert answer.source_url == f"{origin.base}/about"

        # Routing relies on verbatim excerpts: project-a has no description and no heading mentioning "queue".
        answer = WeftClient(base).answer("How do I use the queue library?")
        assert answer.page_id == "projects/project-a"
        assert answer.source_url.startswith(f"{origin.base}/projects/project-a")
        assert "queue library" in answer.text
        assert answer.requests_made == 3  # manifest, site map, one page
    finally:
        server.shutdown()
        server.server_close()


def test_cli_full_workflow(tmp_path, monkeypatch, secrets):
    runner = CliRunner()
    site = Site()
    with LocalServer(site_handler(site)) as origin:
        site.base = origin.base
        monkeypatch.chdir(tmp_path)
        assert runner.invoke(app, ["init", "--url", origin.base]).exit_code == 0
        assert runner.invoke(app, ["init", "--url", origin.base]).exit_code == 2  # no silent overwrite
        result = runner.invoke(app, ["build"])
        assert result.exit_code == 0, result.output
        assert "generated 7 page document(s) in weft-output" in result.output  # paths shown relative to cwd
        assert runner.invoke(app, ["validate"]).exit_code == 0
        scan = runner.invoke(app, ["security", "scan"])
        assert scan.exit_code == 0 and "GATE: PASS" in scan.output
        assert "reports: .weft-tools/reports" in scan.output
        pub = runner.invoke(app, ["publish", "--approved-by", "cli-test"])
        assert pub.exit_code == 0, pub.output
        assert "into weft-public" in pub.output and "approval record: .weft-tools/approval.json" in pub.output

        site.overrides["/contact"] = f"<html><body><main><h1>C</h1><p>{secrets.github_token}</p></main></body></html>"
        assert runner.invoke(app, ["build"]).exit_code == 0
        scan = runner.invoke(app, ["security", "scan"])
        assert scan.exit_code == 1 and "GATE: BLOCK" in scan.output
        assert secrets.github_token not in scan.output
        assert runner.invoke(app, ["publish", "--approved-by", "cli-test"]).exit_code == 1


def test_cli_missing_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(app, ["build"])
    assert result.exit_code == 2
