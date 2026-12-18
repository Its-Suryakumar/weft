# AgentWeb

AgentWeb turns a website you own into a structured, provenance-aware
representation that AI agents can discover and read directly. Before anything
is published, it checks that the representation doesn't expose credentials,
personal data or other sensitive information.

> **Status: pre-alpha (0.1.0.dev0).** The core pipeline works end to end and
> is covered by tests. Read [docs/status.md](docs/status.md) for what is and
> isn't implemented. MCP, AI features and real-site benchmarks are not built yet.

## Why

Agents usually rebuild a site's structure by crawling and parsing HTML made for
people. AgentWeb produces the agent-facing view once, at the publisher's end:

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
pip install -e ".[dev]"

agentweb init --url https://your-site.example     # writes agentweb.yaml
agentweb build                                     # crawl, extract, generate → agentweb-output/
agentweb validate                                  # schemas, digests, references
agentweb security scan                             # report in .agentweb/reports/, exit 1 if blocked
agentweb publish --approved-by "your name"         # re-scan; approved snapshot → agentweb-public/
agentweb serve                                     # local preview on 127.0.0.1:8765
```

Then ask the example agent a question. It uses only the standard library and
knows nothing but the base URL:

```bash
python examples/agent_client.py http://127.0.0.1:8765 "Where did she study?"
```

To deploy, copy `agentweb-public/.well-known/` to your web root.

Only run AgentWeb on sites you own or are authorised to process.

## Output

```
/.well-known/agentweb.json                   manifest: discovery entry point
/.well-known/agentweb/site-map.json          hierarchy, outlines, verbatim excerpts, digests
/.well-known/agentweb/pages/<page_id>.json   sections, blocks, links, media, provenance
```

Format specification: [specification/agentweb-0.1.md](specification/agentweb-0.1.md).
JSON Schemas: [specification/schemas/](specification/schemas/).

## Python SDK

```python
from agentweb import AgentWeb

site = AgentWeb(url="https://your-site.example")
site.build()                       # discover + generate
assert site.validate().ok
report = site.security_scan()
if not report.blocked:
    site.publish(approved_by="you")
```

## Configuration (`agentweb.yaml`)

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
agentweb schema        # regenerate JSON Schemas after changing models
```

## License

Not yet chosen. See the open question in [CONTRIBUTING.md](CONTRIBUTING.md).
