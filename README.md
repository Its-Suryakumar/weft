# WEFT: Web Extraction Framework for Tools

WEFT turns a website you own into a structured, provenance-aware
representation that AI agents can discover and read directly. Before anything
is published, it checks that the representation doesn't expose credentials,
personal data or other sensitive information.

> **Status: pre-alpha (0.1.0.dev0).** The core pipeline works end to end and
> is covered by tests. Read [docs/status.md](docs/status.md) for what is and
> isn't implemented. MCP, AI features and real-site benchmarks are not built yet.

> **Naming.** The project was called AgentWeb until December 2026. On PyPI it
> is `weft-tools`, because `weft` is taken by an unrelated agent-orchestration
> project. Its import package and command are both `weft`, so the two
> projects cannot be installed in the same environment. See
> [docs/what-we-built.md](docs/what-we-built.md#naming).

## Why

Agents usually rebuild a site's structure by crawling and parsing HTML made for
people. WEFT produces the agent-facing view once, at the publisher's end:

- **Structure preserved:** page hierarchy, heading-based sections, typed
  blocks (paragraphs, lists, tables, code, quotes, images), links, navigation.
- **Original content only:** verbatim text, no LLM summaries. Hierarchy is
  marked `derived`; content is marked `source`.
- **Provenance and integrity:** source URL, fetch time, HTTP metadata and
  content hashes for every page. A SHA-256 chain runs from the manifest to the
  site map to each page.
- **A security gate:** the raw HTML and the generated files are scanned
  separately. Confirmed critical leaks block publishing. Reports stay out of
  the published files.

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"      # distribution name: weft-tools

weft init --url https://your-site.example     # writes weft.yaml
weft build                                     # crawl, extract, generate → weft-output/
weft validate                                  # schemas, digests, references
weft security scan                             # report in .weft/reports/, exit 1 if blocked
weft publish --approved-by "your name"         # re-scan; approved snapshot → weft-public/
weft serve                                     # local preview on 127.0.0.1:8765
```

Then ask the example agent a question. It uses only the standard library and
knows nothing but the base URL:

```bash
python examples/agent_client.py http://127.0.0.1:8765 "Where did she study?"
```

To deploy, copy `weft-public/.well-known/` to your web root.

Only run WEFT on sites you own or are authorised to process.

## Output

```
/.well-known/weft.json                   manifest: discovery entry point
/.well-known/weft/site-map.json          hierarchy, outlines, verbatim excerpts, digests
/.well-known/weft/pages/<page_id>.json   sections, blocks, links, media, provenance
```

Format specification: [specification/weft-0.1.md](specification/weft-0.1.md).
JSON Schemas: [specification/schemas/](specification/schemas/).

## Python SDK

```python
from weft import WEFT

site = WEFT(url="https://your-site.example")
site.build()                       # discover + generate
assert site.validate().ok
report = site.security_scan()
if not report.blocked:
    site.publish(approved_by="you")
```

## Configuration (`weft.yaml`)

```yaml
site:
  url: https://your-site.example
crawl:
  max_pages: 200
  requests_per_second: 2.0
  exclude: ["/drafts/*"]
classification:                 # non-public pages are never emitted
  - { pattern: "/internal/*", level: confidential }
security:
  block_on: critical            # critical | high | medium | low | info
  block_on_source_findings: false
  accepted_risks:
    - fingerprint: 3f2a9c...    # from the report
      justification: "Public demo key, restricted by referrer"
      approved_by: "your name"
      expires: "2027-03-31"
```

Credentials are rejected in this file by design.

## Security

Read [SECURITY.md](SECURITY.md) for the security model: what is guaranteed,
what isn't, and how to report a vulnerability. A passing scan is not proof
that a site is secure.

## Documentation

- [docs/architecture.md](docs/architecture.md): pipeline, critique of the
  build specification, decision records, comparison with MCP, NLWeb, WebMCP and llms.txt
- [docs/status.md](docs/status.md): implementation status against the v1 success criteria
- `BUILD.md`: the master project specification

## Development

```bash
pip install -e ".[dev]"
pytest                 # all tests, no network needed
weft schema        # regenerate JSON Schemas after changing models
```

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
