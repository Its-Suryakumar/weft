from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
from sitekit import Site

from weft_tools.schemas.export import render
from weft_tools.schemas.representation import DOCUMENT_MODELS
from weft_tools.validation.validator import validate_output

WK = ".well-known/weft"


def _json(path: Path):
    return json.loads(path.read_text())


def test_build_writes_expected_layout(build_site, tmp_path):
    aw, _ = build_site()
    out = aw.output_dir
    manifest = _json(out / ".well-known/weft.json")
    assert manifest["type"] == "manifest" and manifest["resources"]["pages"]["count"] == 7
    assert manifest["site"]["name"] == "Jane Doe"
    pages = sorted(p.relative_to(out / WK / "pages").as_posix() for p in (out / WK / "pages").rglob("*.json"))
    assert pages == [
        "about.json",
        "contact.json",
        "experience.json",
        "home.json",
        "projects.json",
        "projects/project-a.json",
        "projects/project-b.json",
    ]
    assert not (out / ".weft-tools").exists(), "workspace must not be inside the output"
    assert (tmp_path / ".weft-tools" / "build.json").is_file()


def test_hierarchy_and_link_resolution(build_site):
    aw, _ = build_site()
    sm = _json(aw.output_dir / WK / "site-map.json")
    entries = {e["id"]: e for e in sm["pages"]}
    assert sm["root"] == "home"
    assert entries["projects/project-a"]["parent"] == "projects"
    assert entries["projects"]["children"] == ["projects/project-a", "projects/project-b"]
    assert entries["projects/project-a"]["depth"] == 2
    assert [o["heading"] for o in entries["about"]["outline"]] == ["About", "Education", "Skills", "Languages", "Tools"]
    assert [n["page_id"] for n in sm["navigation"]] == ["home", "about", "experience", "projects", "contact"]
    home = _json(aw.output_dir / WK / "pages/home.json")
    queue_link = next(link for link in home["links"] if link["text"] == "queue library")
    assert queue_link["target_page_id"] == "projects/project-a"


def test_provenance_and_freshness(build_site):
    aw, _ = build_site()
    page = _json(aw.output_dir / WK / "pages/projects/project-a.json")
    assert page["content_provenance"] == "source" and page["hierarchy_provenance"] == "derived"
    assert page["source"]["http_status"] == 200 and len(page["source"]["source_sha256"]) == 64
    assert page["freshness"]["source_modified_at"].startswith("2026-11-02")
    assert page["classification"] == "public"


def test_outputs_validate_against_published_json_schemas(build_site):
    aw, _ = build_site()
    out = aw.output_dir
    docs = {
        "manifest": [out / ".well-known/weft.json"],
        "site-map": [out / WK / "site-map.json"],
        "page": list((out / WK / "pages").rglob("*.json")),
    }
    for name, paths in docs.items():
        schema = json.loads(render(name))
        for path in paths:
            jsonschema.validate(_json(path), schema)


def test_committed_schemas_are_in_sync():
    spec = Path(__file__).parent.parent / "specification" / "schemas"
    for name in DOCUMENT_MODELS:
        assert (spec / f"{name}.schema.json").read_text() == render(name), f"run `weft schema` ({name})"


def test_content_is_reproducible(build_site, tmp_path):
    aw, _ = build_site()
    first = {e["id"]: e["content_sha256"] for e in _json(aw.output_dir / WK / "site-map.json")["pages"]}
    aw.build()
    second = {e["id"]: e["content_sha256"] for e in _json(aw.output_dir / WK / "site-map.json")["pages"]}
    assert first == second


def test_duplicate_content_is_collapsed(build_site):
    site = Site()
    aw, _ = build_site(site, crawl={"seed_urls": ["/index.html"], "requests_per_second": 20})
    assert aw.build_result.page_count == 7
    assert aw.build_result.duplicates and aw.build_result.duplicates[0]["url"].endswith("/index.html")


def test_classification_excludes_non_public_pages(build_site):
    aw, _ = build_site(classification=[{"pattern": "/experience", "level": "confidential"}])
    ids = {e["id"] for e in _json(aw.output_dir / WK / "site-map.json")["pages"]}
    assert "experience" not in ids
    assert aw.build_result.excluded == [{"url": "http://portfolio.test/experience", "reason": "classified_confidential"}]


def test_validator_passes_on_clean_build(build_site):
    aw, _ = build_site()
    report = validate_output(aw.output_dir)
    assert report.ok, report.errors
    assert len(report.files_checked) == 9


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (
            lambda out: (out / WK / "pages/about.json").write_text(
                (out / WK / "pages/about.json").read_text().replace("Education", "Edited")
            ),
            "digest_mismatch",
        ),
        (lambda out: (out / WK / "security-report.json").write_text("{}"), "unexpected_file"),
        (lambda out: (out / WK / "pages/contact.json").unlink(), "missing_file"),
    ],
)
def test_validator_detects_tampering(build_site, mutate, code):
    aw, _ = build_site()
    mutate(aw.output_dir)
    report = validate_output(aw.output_dir)
    assert not report.ok and code in {e.code for e in report.errors}


def test_validator_rejects_unknown_fields_and_escaping_hrefs(build_site):
    aw, _ = build_site()
    mpath = aw.output_dir / ".well-known/weft.json"
    manifest = _json(mpath)
    manifest["resources"]["site_map"]["href"] = "../../etc/passwd"
    mpath.write_text(json.dumps(manifest))
    assert "bad_reference" in {e.code for e in validate_output(aw.output_dir).errors}
    manifest["resources"]["site_map"]["href"] = "weft/site-map.json"
    manifest["debug_token"] = "x"
    mpath.write_text(json.dumps(manifest))
    assert "schema" in {e.code for e in validate_output(aw.output_dir).errors}


def test_builder_refuses_to_overwrite_foreign_directory(tmp_path):
    from conftest import make_config

    from weft_tools import Weft

    (tmp_path / "weft-output").mkdir()
    (tmp_path / "weft-output" / "precious.txt").write_text("keep me")
    site = Site()
    aw = Weft(config=make_config(site.base), base_dir=tmp_path, client=site.client())
    with pytest.raises(RuntimeError, match="refusing to overwrite"):
        aw.build()
    assert (tmp_path / "weft-output" / "precious.txt").read_text() == "keep me"
    assert not list(tmp_path.glob(".weft-staging-*")), "staging dir must be cleaned up"
