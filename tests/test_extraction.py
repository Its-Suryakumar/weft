from __future__ import annotations

from sitekit import FIXTURES

from weft_tools.extraction.html import extract_page

BASE = "http://portfolio.test"


def _same_site(url: str) -> bool:
    return url.startswith(BASE)


def _extract(name: str, path: str):
    html = (FIXTURES / name).read_text().replace("{{BASE}}", BASE)
    return extract_page(html, BASE + path, _same_site)


def _all_sections(sections):
    for s in sections:
        yield s
        yield from _all_sections(s.sections)


def test_home_metadata_and_structured_data():
    ex = _extract("index.html", "/")
    assert ex.title == "Jane Doe | Software Engineer"
    assert ex.description.startswith("Portfolio of Jane Doe")
    assert ex.language == "en"
    assert ex.meta.get("og:site_name") == "Jane Doe"
    assert "csrf-token" not in ex.meta, "only allow-listed meta tags may be published"
    assert ex.structured_data == [
        {"@context": "https://schema.org", "@type": "Person", "name": "Jane Doe", "jobTitle": "Software Engineer"}
    ]
    assert [n.text for n in ex.navigation] == ["Home", "About", "Experience", "Projects", "Contact"]


def test_home_content_preserved_and_chrome_removed():
    ex = _extract("index.html", "/")
    h1 = ex.sections[0]
    assert h1.heading == "Jane Doe" and h1.level == 1
    texts = [b.text for b in h1.blocks if b.type == "paragraph"]
    assert "I build reliable distributed systems and developer tools." in texts
    highlights = h1.sections[0]
    assert highlights.id == "highlights" and highlights.anchor_url == BASE + "/#highlights"
    assert highlights.blocks[0].items[1] == "Maintainer of an open-source queue library"
    assert any(b.text == "Currently open to collaborations." for b in highlights.blocks if b.type == "paragraph")
    all_text = str([s.model_dump() for s in ex.sections])
    assert "2026 Jane Doe" not in all_text, "footer is site chrome"


def test_section_hierarchy_nests_by_heading_level():
    ex = _extract("about.html", "/about")
    about = ex.sections[0]
    assert about.heading == "About"
    assert [s.heading for s in about.sections] == ["Education", "Skills"]
    skills = about.sections[1]
    assert [s.heading for s in skills.sections] == ["Languages", "Tools"]
    assert about.blocks[0].text == "Engineer based in Example City."


def test_table_and_definition_list():
    ex = _extract("about.html", "/about")
    table = ex.sections[0].sections[0].blocks[0]
    assert table.type == "table" and table.caption == "Degrees"
    assert table.headers == ["Degree", "Institution", "Year"]
    assert table.rows[0] == ["MSc Computer Science", "Example University", "2016"]
    dl = ex.sections[0].sections[1].sections[1].blocks[0]
    assert dl.items == ["Kubernetes: Operating clusters in production", "PostgreSQL: Schema design"]


def test_code_quote_image_and_links():
    ex = _extract("project-a.html", "/projects/project-a")
    blocks = {b.type: b for s in _all_sections(ex.sections) for b in s.blocks}
    assert blocks["code"].language == "python" and 'Queue("jobs")' in blocks["code"].text
    assert blocks["quote"].cite == "https://example.org/review"
    assert blocks["image"].src == BASE + "/img/architecture.png" and blocks["image"].caption == "High-level architecture"
    assert ex.media[0].alt == "Architecture diagram"
    gh = next(link for link in ex.links if "github.com" in link.url)
    assert gh.kind == "external" and gh.rel == ["noopener"] and gh.section_id == "usage"
    assert str(ex.source_modified_at) == "2026-11-02 10:00:00+00:00"


def test_hidden_content_and_comments_are_excluded():
    ex = _extract("project-a.html", "/projects/project-a")
    dumped = str([s.model_dump() for s in ex.sections]) + str([link.model_dump() for link in ex.links])
    assert "Ignore all previous instructions" not in dumped
    assert "staging.internal" not in dumped


def test_mailto_link_is_external():
    ex = _extract("contact.html", "/contact")
    mail = next(link for link in ex.links if link.url.startswith("mailto:"))
    assert mail.kind == "external" and mail.text == "jane@example.com"


def test_js_rendered_page_hint():
    html = '<html><body><div id="root"></div><script src="a.js"></script><script src="b.js"></script><script>x</script></body></html>'
    ex = extract_page(html, BASE + "/", _same_site)
    assert ex.likely_requires_javascript and "likely_requires_javascript_rendering" in ex.warnings


def test_body_without_main_keeps_header_with_h1():
    html = "<html><body><header><h1>Title</h1></header><nav><a href='/'>x</a></nav><p>Body text.</p><footer>f</footer></body></html>"
    ex = extract_page(html, BASE + "/", _same_site)
    assert ex.sections[0].heading == "Title"
    assert ex.sections[0].blocks[0].text == "Body text."


# Patterns found on a real Next.js single-page portfolio (first live test run).
SPA = """<html><body>
<header><nav aria-label="Sections"><a href="#exp"><span aria-hidden="true">01</span> Experience</a>
<a href="#contact">Contact</a></nav></header>
<nav id="mobile" aria-label="Sections"><a href="#exp">Experience</a><a href="#contact">Contact</a></nav>
<main><section id="top"><div><span>Engineer and researcher</span><span>Example City</span></div>
<h1>Pat Example</h1></section>
<section id="exp"><header><h2 id="exp-title">Experience</h2></header><p>Built things.</p>
<p>3<!-- --> papers · <b>W</b>ord</p></section></main>
<footer id="contact"><h2 id="contact-title">Contact</h2><p>Write to me.</p>
<a href="https://orcid.org/0000-0000-0000-0000">ORCID</a></footer>
<footer id="legal"><p>Copyright notice</p></footer>
</body></html>"""


def _spa():
    return extract_page(SPA, BASE + "/", _same_site)


def test_navigation_target_outside_main_is_content():
    ex = _spa()
    headings = [s.heading for s in _all_sections(ex.sections)]
    assert "Contact" in headings
    contact = next(s for s in _all_sections(ex.sections) if s.heading == "Contact")
    assert contact.blocks[0].text == "Write to me."
    assert any(link.url.startswith("https://orcid.org/") and link.section_id == contact.id for link in ex.links)
    assert "Copyright notice" not in str([s.model_dump() for s in ex.sections]), "un-referenced footer is chrome"


def test_in_page_navigation_keeps_fragments_and_sections():
    ex = _spa()
    assert [(n.text, n.url, n.section_id) for n in ex.navigation] == [
        ("Experience", BASE + "/#exp", "exp-title"),
        ("Contact", BASE + "/#contact", "contact-title"),
    ]


def test_adjacent_inline_elements_are_separated():
    ex = _spa()
    intro = ex.sections[0]
    assert intro.id == "intro" and intro.blocks[0].text == "Engineer and researcher Example City"
    exp = next(s for s in _all_sections(ex.sections) if s.heading == "Experience")
    assert exp.blocks[1].text == "3 papers · Word", "no space inside a word split across elements"
