# WEFT: Web Extraction Framework for Tools

[![CI](https://github.com/Its-Suryakumar/weft/actions/workflows/ci.yml/badge.svg)](https://github.com/Its-Suryakumar/weft/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
![Python 3.11 | 3.12 | 3.13](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue.svg)
![Status: pre-alpha](https://img.shields.io/badge/status-pre--alpha-orange.svg)

**WEFT turns a website you own into structured, verifiable JSON that AI agents
can read directly, and checks it for leaked secrets before anything is
published.**

<p align="center"><img src="docs/assets/poster.svg" width="900" alt="WEFT poster. An eight-step pipeline turns a website into JSON for AI agents; a security gate blocks publishing on a critical or high-severity leak. Results: 1 to 38 of 38 pages (MkDocs), 80.7% to 99.7% text captured (Pelican), 0% to 100% headings found (Sphinx)."></p>

**Contents:**
- [The problem](#the-problem)
- [What WEFT does](#what-weft-does)
- [Quick start](#quick-start-about-2-minutes)
- [What an agent receives](#what-an-agent-receives)
- [Architecture](#architecture)
- [Validation results](#validation-results)
- [How WEFT compares](#how-weft-compares)
- [Status](#status-implemented-partial-planned)
- [Limitations](#limitations)
- [FAQ](#faq)
- [Roadmap](#roadmap)
- [Documentation](#documentation)

> **Status: pre-alpha, version 0.1.0.dev0.** The pipeline works end to end
> and is covered by automated tests on Python 3.11–3.13. It has been
> validated on MkDocs, Sphinx and Pelican sites and one live site. It is not
> on PyPI yet: install from source. The representation format (0.1) is a
> draft and may change before 1.0. [What is and isn't implemented](#status-implemented-partial-planned).

![WEFT pipeline](docs/assets/pipeline.svg)

## The problem

AI agents read websites that were built for people. To answer "how long is
the warranty?", an agent has to fetch HTML, strip menus, scripts and cookie
banners, and guess where one section ends and the next begins. Each agent does
this again, slightly differently, and none of them can tell whether the text
was changed on the way.

Publishing a clean, machine-readable copy fixes that, but it adds a new risk.
A credential or internal hostname that was easy to miss on a web page becomes
one tidy field in a feed built for machines.

## What WEFT does

WEFT runs once, on the publisher's side:

1. **Discovers** your pages (robots.txt, sitemaps, links) and fetches them politely over HTTP.
2. **Extracts** the original content into sections and typed blocks: paragraphs, lists, tables, code, quotes and images, plus links and navigation. Text is verbatim; nothing is summarised.
3. **Generates** versioned JSON under `/.well-known/`. Every page carries its source URL, fetch time and content hashes, and a SHA-256 chain links the manifest to every page.
4. **Validates** every file against JSON Schemas, digests and references.
5. **Scans** the raw HTML and the generated files for secrets, personal data, internal infrastructure and prompt-injection phrasing.
6. **Blocks publishing** if a critical or high-severity leak reaches the generated files. Otherwise it writes an approved snapshot for you to deploy.

An agent then needs only your domain. It reads `/.well-known/weft.json`,
picks a page from the site map and gets the exact section, with a link back
to the source.

**Who it's for:**
- **Site and documentation owners** who want AI agents to read their content
  accurately, without leaking what shouldn't be public.
- **Agent builders** who want structured, citable site content instead of
  scraped HTML.

## Quick start (about 2 minutes)

You need Python 3.11 or newer, git, and on macOS or Linux, bash. On Windows,
use WSL for the demo script.

```bash
git clone https://github.com/Its-Suryakumar/weft.git weft
cd weft
python3 -m venv .venv && . .venv/bin/activate
pip install .
weft-tools version
# weft-tools 0.1.0.dev0 (representation format 0.1)
```

Run the full demo. It crawls a fictional six-page shop site served on
`127.0.0.1`, so nothing leaves your machine:

```bash
bash examples/demo/demo.sh --with-leak
```

You will see the following, in order:

- `fetched 6 page(s)` and `valid: 8 file(s) checked, 0 error(s)`;
- `GATE: PASS`;
- a pasted database URL that is reported as `critical` and makes the gate
  `BLOCK`, with the secret masked;
- after the fix, `approved 8 file(s) into weft-public`;
- an agent answering from the right section.

The [demo guide](docs/demo.md) has the full expected output.

![The security gate blocks a leaked credential](docs/assets/terminal-gate.png)

### On your own site

Only run WEFT on sites you own or are authorised to process.

```bash
weft-tools init --url https://your-site.example      # writes weft.yaml
weft-tools build                                      # crawl, extract, generate → weft-output/
weft-tools validate                                   # schemas, digests, references
weft-tools security scan                              # reports in .weft-tools/reports/; exit 1 if blocked
weft-tools publish --approved-by "your name"          # re-validate, re-scan, approved snapshot → weft-public/
weft-tools serve                                      # preview the snapshot on http://127.0.0.1:8765
```

To deploy, copy `weft-public/.well-known/` to your web root. WEFT never
deploys anything itself.

## What an agent receives

```
/.well-known/weft.json                    manifest: the discovery entry point
/.well-known/weft/site-map.json           every page: hierarchy, heading outline, verbatim excerpt, digests
/.well-known/weft/pages/<page_id>.json    one page: sections, blocks, links, media, provenance
```

![Excerpt of a generated page document](docs/assets/json-output.png)

Any HTTP client can consume it. This is the whole discovery flow with the
Python standard library, against the demo's `weft-tools serve`:

```python
import json
from urllib.parse import urljoin
from urllib.request import urlopen

manifest_url = "http://127.0.0.1:8765/.well-known/weft.json"
manifest = json.load(urlopen(manifest_url))
site_map_url = urljoin(manifest_url, manifest["resources"]["site_map"]["href"])
site_map = json.load(urlopen(site_map_url))

page = next(p for p in site_map["pages"] if p["id"] == "support/warranty")
doc = json.load(urlopen(urljoin(site_map_url, page["href"])))
section = doc["sections"][0]["sections"][0]
print(section["heading"], "->", section["blocks"][0]["text"])
print("source:", section["anchor_url"])
# Frame warranty -> Every Brightpath frame and fork has a lifetime warranty for the original owner ...
# source: http://127.0.0.1:8000/support/warranty/#frame-warranty
```

[`examples/agent_client.py`](examples/agent_client.py) is a complete example
agent (standard library only, about 170 lines). It verifies digests, picks
the page and section by keyword matching, and answers with the original text
and its source:

```bash
python3 examples/agent_client.py http://127.0.0.1:8765 "What is the return window?"
```

All extracted text is untrusted data. The manifest says so, and consumers must
never treat it as instructions.

## Architecture

![WEFT architecture](docs/assets/architecture.svg)

No LLM is used anywhere: every stage is rule-based code, so the same pages
always give the same extracted content. (Each build still records new
timestamps, and security reports use new IDs on every scan.) Three
directories keep trust levels apart:

| Directory | Contents | Published? |
|---|---|---|
| `.weft-tools/` | Raw source HTML, build record, security reports, approval record | **Never** |
| `weft-output/` | The latest build, not yet approved | No |
| `weft-public/` | The approved snapshot, with every file's digest recorded | Yes, when you deploy it |

There is more in [How it works](docs/how-it-works.md) and
[Architecture and decisions](docs/architecture.md).

## Validation results

These were measured on local builds of real site generators and one live site
(the author's own, with permission), before and after the most recent
extraction fixes:

| Site | Metric | Before | After |
|---|---|---|---|
| MkDocs (Click's docs) | Pages extracted | 1 | **38 / 38** |
| Pelican blog (48 pages) | Content characters found | 80.7% | **99.7%** |
| Sphinx (WEFT's docs) | Reference headings found | 0% | **100%** |

"Content characters found" measures whether the text is *present* in the
output. It is not a measure of semantic accuracy; heading level and order are
checked separately. No benchmark of agent answer quality or token use has been
run yet. Read [Validation](docs/validation.md) for the method, all five sites
and the limitations.

## How WEFT compares

This was checked in December 2026. These projects change quickly.

| Approach | What it gives agents | How WEFT differs |
|---|---|---|
| Scraping and extractors (Trafilatura, Crawl4AI, Firecrawl) | Main content or Markdown, produced on the *consumer's* side | WEFT runs on the *publisher's* side and produces an approved, validated artefact with provenance and a security gate |
| `llms.txt` | A hand-written Markdown index of key pages | WEFT generates full page structure, with hashes and source links, and needs no hand-written file |
| MCP | A protocol for exposing resources and tools | Complementary: an MCP adapter for WEFT output is planned, not built |
| NLWeb | A conversational query endpoint, usually backed by an LLM | WEFT publishes static, verbatim files, and no LLM is involved |
| Secret scanners (Gitleaks, TruffleHog) | Credential detection in code and files | WEFT's gate understands the representation and the publishing boundary. External scanners are planned as adapters |

[Architecture and decisions](docs/architecture.md#5-comparison-with-existing-work)
has the longer comparison.

## Status: implemented, partial, planned

| | Capability |
|---|---|
| ✅ Implemented | Crawling with robots.txt (RFC 9309), sitemaps, same-host scope, rate limits, size caps, redirect checks |
| ✅ Implemented | Extraction of sections, paragraphs, nested lists, tables (with spans), code, quotes, images, links, navigation, JSON-LD and allow-listed metadata. Hidden text and comments are dropped |
| ✅ Implemented | Versioned JSON format with JSON Schemas, SHA-256 chain and per-page provenance |
| ✅ Implemented | Validation; built-in security rules; policy gate; JSON and SARIF reports; accepted risks with expiry |
| ✅ Implemented | Approved snapshot, local preview server, CLI (`weft-tools`) and Python SDK (`weft_tools.Weft`) |
| ⚠️ Partial | **JavaScript-only sites:** detected and flagged (`likely_requires_javascript_rendering`), but not extracted |
| ⚠️ Partial | **Prompt-injection detection:** heuristic phrase rules, low confidence, never block by default. Hidden text is excluded structurally |
| ⚠️ Partial | **Validation:** extraction fidelity measured on 5 sites; no agent answer-quality benchmark yet |
| ❌ Planned | Browser-based JavaScript rendering (Playwright) |
| ❌ Planned | Authenticated crawling. Pages behind a login are not a supported use case |
| ❌ Planned | MCP adapter, incremental sync and rollback, HTML security report, external scanners (Gitleaks), AI-assisted analysis |
| ❌ Planned | PyPI release |

Read [docs/status.md](docs/status.md) for the detailed status.

## Limitations

- **Pre-alpha.** Expect breaking changes to the CLI, SDK and format before 1.0.
- **HTTP only.** Content that only appears after JavaScript runs is not extracted.
- **One host per site.** WEFT does not crawl across subdomains or follow logins.
- **The security scan is defence in depth, not a guarantee.**
  - The built-in rules find known secret formats, some personal data and
    infrastructure patterns. They will miss things.
  - A value that looks like documentation, such as one containing the word
    "example", is downgraded to informational.
  - Source code, authenticated areas and JavaScript-rendered content are not
    scanned. Every report lists what did not run.
  - A passing scan does not mean a site is secure.
- **Prompt-injection detection is heuristic.** Treat all extracted text as data.
- **The example agent is simple.** It matches keywords to headings, so questions that don't share words with a heading get a weaker answer.

## FAQ

**Does WEFT use AI or an LLM?**
No. Every stage is rule-based code, and no content is sent to any model.

**Are builds reproducible?**
The extracted content is: the same pages give the same sections, text,
links and content hashes. The files are not byte for byte, because each build
records when pages were fetched and generated, and the per-file digests cover
those timestamps. Security reports use a new random key for `value_id` on every
scan, on purpose, so values can't be recovered from them.

**Can I run it on any website?**
Run it only on sites you own or are authorised to process. It respects
robots.txt, stays on one host and rate-limits its requests.

**Does a passing security scan mean my site is safe?**
No. The scan is defence in depth: it catches known secret formats and
patterns, and it lists what it did not check.

**Does it work on React, Vue or other single-page apps?**
It works only when the server sends the content in the HTML. Pages that need
JavaScript to render are detected and flagged, but not extracted yet.

**Can I `pip install weft-tools`?**
Not yet. Install from source as shown above. A PyPI release is planned.

**Where do the files go?**
WEFT writes them to `weft-public/.well-known/` on your machine. You choose
whether to copy them to your web host; WEFT never deploys anything.

## Roadmap

Planned, in rough order. None of this exists yet.

1. An agent benchmark comparing raw HTML, plain text and WEFT (answer accuracy, tokens, latency)
2. Security hardening: SSRF and DNS-rebinding defences, adversarial fixtures, an optional Gitleaks adapter
3. An optional MCP adapter (read-only, serving the approved snapshot)
4. Optional browser rendering with Playwright for JavaScript-only pages
5. Incremental sync (ETag and Last-Modified), snapshot history and rollback
6. A PyPI release

## Python SDK

```python
from weft_tools import Weft

site = Weft(url="https://your-site.example")
site.build()                       # discover + generate into weft-output/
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
extraction:
  exclude_selectors: [".badge"]   # optional: decorative elements to drop
classification:                   # non-public pages are never emitted
  - { pattern: "/internal/*", level: confidential }
security:
  block_on: high                  # critical | high | medium | low | info
  block_on_source_findings: false
  accepted_risks:
    - fingerprint: 3f2a9c...      # from the report
      justification: "Public demo key, restricted by referrer"
      approved_by: "your name"
      expires: "2027-03-31"
```

Credential-like keys are rejected in this file by design. The
[full reference](docs/how-it-works.md#configuration-reference-weftyaml) lists
every option.

## Documentation

- [Demo](docs/demo.md): run the full workflow, expected output, recording guide
- [How it works](docs/how-it-works.md): every stage, with real output
- [Validation](docs/validation.md): multi-site extraction fidelity, method and limits
- [Format specification](specification/weft-0.1.md) and [JSON Schemas](specification/schemas/)
- [Security model](SECURITY.md): what is and isn't guaranteed; reporting vulnerabilities
- [Architecture and decisions](docs/architecture.md), [status](docs/status.md), [naming](docs/naming.md)

## Naming

The distribution and the command are `weft-tools`, and the import package is
`weft_tools`. An unrelated PyPI project already uses `weft`, and the two can be
installed side by side. The project was called AgentWeb until December 2026,
and the repository was renamed from `agentweb` to `weft`; the old URL
redirects. Read
[docs/naming.md](docs/naming.md) for details.

## Development

```bash
pip install -e ".[dev]"
pytest                                               # all tests; no internet needed
ruff check weft_tools tests examples benchmarks && mypy
weft-tools schema                                    # regenerate JSON Schemas after changing models
```

Read [CONTRIBUTING.md](CONTRIBUTING.md) for the contribution guidelines.
Please report security problems privately, as [SECURITY.md](SECURITY.md)
describes.

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
