# What we have built so far

Status as of 19 December 2026: **version 0.1.0.dev0, pre-alpha.** BUILD.md
Milestones 1 to 5 work end to end and are covered by 173 automated tests on
Python 3.11–3.13. WEFT has been validated on one live site (the author's
portfolio, with permission) and on local builds of MkDocs, Sphinx and Pelican
sites ([multi-site validation](test-runs/2026-12-19-multisite/README.md)).
Milestone 6 (AI) has not started. Of milestone 7, the extraction-fidelity
validation is done; the agent benchmark (raw HTML vs WEFT) is not.

`BUILD.md` was the project's original internal specification. It is not
published; references to its sections are kept for traceability.

## In one paragraph

WEFT is a Python command-line tool and library. Given a website URL, it crawls
the site politely and extracts each page's original content into a tree of
headings and typed blocks. It writes that as versioned JSON files under
`/.well-known/weft/`, validates the files, and scans both the raw website and
the generated files for leaked secrets, personal data, internal
infrastructure and prompt-injection text. Only if a policy gate passes does it
produce an approved snapshot that can be served to AI agents. A separate
example agent, which knows only the site's address, shows that the output can
be discovered and used without WEFT's code.

## Components

| Component | Code | What it does |
|---|---|---|
| Configuration | `weft_tools/config.py` | Loads and validates `weft.yaml`. Rejects credential-like keys. Classification rules (public / internal / confidential / restricted). |
| URL handling | `weft_tools/discovery/urls.py` | Normalises URLs, enforces same-host scope, derives page ids, redacts URLs for logs. |
| robots.txt | `weft_tools/discovery/robots.py` | RFC 9309 semantics: 4xx allows crawling; 5xx or no answer disallows everything. |
| Crawler | `weft_tools/discovery/crawler.py` | Breadth-first crawl from the start URL, sitemaps and seed URLs. Rate limiting, size caps, manual redirect checks, `noindex`/`nofollow`. |
| Extractor | `weft_tools/extraction/html.py` | HTML → sections and blocks (paragraph, list, table, code, quote, image), links, media, allow-listed meta tags, JSON-LD, navigation. Drops hidden elements and comments. |
| Hierarchy | `weft_tools/structure/hierarchy.py` | Parent/child/depth from URL paths. |
| Builder | `weft_tools/generation/builder.py` | Writes the manifest, site map and page documents, with hashes and provenance. Writes the raw HTML and build record to the private workspace. |
| Schemas | `weft_tools/schemas/` | Pydantic models (the source of truth) and JSON Schema export. Unknown fields are rejected. |
| Validator | `weft_tools/validation/validator.py` | Schema, digest, reference, hierarchy and unexpected-file checks. |
| Security engine | `weft_tools/security/` | Built-in detectors, two-stage scan, redaction, fingerprints, accepted risks, publishing gate, JSON and SARIF reports. |
| Publisher | `weft_tools/publishing/publisher.py` | Re-validates and re-scans, then writes an approved snapshot and an approval record. |
| Server | `weft_tools/publishing/server.py` | Serves only approved, digest-verified files (standard library HTTP). |
| CLI | `weft_tools/cli/main.py` | `init`, `build`, `validate`, `security scan`, `publish`, `serve`, `schema`, `version`. |
| SDK | `weft_tools/sdk.py` | `Weft` class wrapping the same stages for Python use. |
| Example agent | `examples/agent_client.py` | Independent consumer using only the standard library. Discovers, verifies digests, answers questions with source links. |
| Specification | `specification/weft-0.1.md`, `specification/schemas/` | Draft format specification and generated JSON Schemas. |

## How it got here

| Step | What happened |
|---|---|
| 1 | Read the BUILD.md specification, critiqued it, and researched overlapping work (MCP, NLWeb, WebMCP, llms.txt). Findings are in [Architecture](architecture.md). |
| 2 | Built the vertical slice: crawl → extract → represent → validate → scan → publish → serve → agent. Tested end to end on a synthetic 7-page portfolio fixture. |
| 3 | Documentation, format specification, security model, CI (Python 3.11–3.13). |
| 4 | Licensed under Apache-2.0. Moved the repository from SHA-256 to SHA-1 git format, verifying every commit. |
| 5 | Renamed AgentWeb → WEFT (see [Naming](#naming)). |
| 6 | First real-website run on the author's portfolio (with permission). It found three extraction bugs that the synthetic fixture had missed. All three are fixed, with regression tests. |
| 7 | Release-readiness audit; renamed the import package to `weft_tools` and the command to `weft-tools` ([naming](naming.md)). |
| 8 | Multi-site validation on MkDocs, Sphinx and Pelican builds; 18 extraction and scanner defects fixed with regression tests ([report](test-runs/2026-12-19-multisite/README.md)). |
| 9 | Launch preparation: demo site and script ([demo](demo.md)), diagrams, README rewrite. |

## What is not built yet

From [status](status.md), in rough priority order:

- Agent benchmark comparing raw HTML, plain text and WEFT (accuracy, tokens, latency)
- MCP adapter (HTTP works today)
- HTML security report (JSON and SARIF exist)
- External scanner adapters, starting with Gitleaks
- Optional JavaScript rendering through Playwright
- Incremental sync, version history and rollback
- AI features: provider interface, enrichment, model-based classification, agent attack simulation
- Sharded site maps for large sites

## Naming

The project began as **AgentWeb** and was renamed **WEFT (Web Extraction
Framework for Tools)** in December 2026 because the old name collides with a
startup. Two things to know:

- **PyPI:** the name `weft` is already taken by an unrelated project, "the
  durable task substrate for agent systems" (github.com/VanL/weft), also in
  the AI-agent space. WEFT's distribution name is therefore `weft-tools`.
- **Import and command clash (resolved):** the import package is now
  `weft_tools` and the command `weft-tools`, so both projects can be installed
  together. See [naming.md](naming.md).

The GitHub repository was renamed from `agentweb` to `weft`; GitHub redirects
the old URL.
