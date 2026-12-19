# Implementation status

Last updated: 2026-12-19. Evidence is the automated test suite (`pytest`) unless
stated otherwise.

`BUILD.md` was the project's original internal specification. It is not
published; references to its sections are kept for traceability.

## BUILD.md §22: Version 1 success criteria

| # | Criterion | Status | Evidence / gap |
|---|---|---|---|
| 1 | Install WEFT | ✅ (from source) | `pip install .` from a clone, verified in clean virtual environments on Python 3.11, 3.12 and 3.13; Python 3.10 is refused with a clear message. `weft-tools` console script and `python -m weft_tools`. **Not on PyPI.** |
| 2 | Provide an authorised website URL | ✅ | `weft-tools init --url`. |
| 3 | Discover eligible pages | ✅ | Sitemaps, links, seed URLs, robots.txt, scope (`tests/test_discovery.py`). |
| 4 | Extract and preserve original content | ✅ | `tests/test_extraction.py`. HTTP-only, no JS rendering. |
| 5 | Generate a structured representation | ✅ | `tests/test_build_validate.py`. |
| 6 | Validate it | ✅ | Schemas, digests, references, hierarchy, unexpected files. |
| 7 | Deterministic security checks | ✅ | Built-in rules over source and generated stages (`tests/test_security.py`). |
| 8 | Detect and prevent confirmed leaks | ✅ for what the built-in rules detect | Gate blocks; publish writes nothing (`test_publish_blocked_on_leak_writes_nothing`, `test_demo_leak_variant_blocks_publishing`). Detection is pattern-based and will miss unknown secret formats; values containing "example" are downgraded to info. |
| 9 | Separate security report | ✅ | JSON + SARIF in `.weft-tools/reports/`. **HTML report not implemented.** |
| 10 | Publish approved resources over HTTP | ✅ | Approved snapshot + `weft-tools serve`. |
| 11 | Independent agent discovers and consumes | ✅ (deterministic agent) | `examples/agent_client.py`, stdlib only, real sockets. **No LLM-based agent tested yet.** |
| 12 | Reproducible through automated tests | ✅ | 173 tests on Python 3.11–3.13; ruff (including security rules and formatting) and mypy clean; CI also installs the built wheel and runs the suite against it. |
| — | Works on an actual website | ✅ (one live site) | The author's single-page Next.js portfolio, crawled with permission: 99.5% of visible text captured, gate passed, agent answered 5/6 questions from the right section. The run report is not published because it contains the owner's personal content. |
| — | Works on multi-page sites | ✅ (local builds of real generators) | MkDocs (38 pages), Sphinx, Pelican (48 pages): 100% of headings, ≥99.7% of content characters, 100% of internal links. See [the multi-site run](test-runs/2026-12-19-multisite/README.md). These were static builds served locally; no third-party live site has been crawled. |

## Milestones (BUILD.md §19)

| Milestone | Status |
|---|---|
| M1 Foundation | ✅ packaging, config, schemas, CLI, ADRs |
| M2 Ingestion | ✅ |
| M3 Representation | ✅ (relationships file deferred by design, see spec §9) |
| M4 Security foundation | ✅ |
| M5 Agent access | ✅ HTTP. ❌ MCP adapter not started |
| M6 AI integration | ❌ not started (see architecture critique items 5 and 6) |
| M7 Verification | ⚠️ partial: tests, synthetic security cases, one live site and a multi-site validation harness done. HTML-vs-WEFT benchmark not done |

## Capability summary

| Status | Capability |
|---|---|
| Implemented | Crawl, extract, generate, validate, scan, gate, publish, serve; CLI and SDK; JSON Schemas; JSON and SARIF reports; demo site and script |
| Partially implemented | JavaScript-only sites: detected and flagged (`likely_requires_javascript_rendering`), not extracted |
| Partially implemented | Prompt-injection detection: heuristic phrase rules, low confidence, never blocking by default; hidden text excluded structurally |
| Partially implemented | Verification: extraction fidelity measured on five sites ([validation](validation.md)); no agent answer-quality or token benchmark |
| Not supported | Authenticated crawling: WEFT sends no credentials and treats login-protected pages as out of scope |
| Planned | Everything in the list below |

## Not implemented (known)

- Browser-based JavaScript rendering
- Authenticated crawling

- MCP adapter
- AI provider abstraction, semantic enrichment, model-based security inference
- Agent attack simulation and AI red teaming
- HTML security report
- External scanner adapters (Gitleaks, etc.)
- Incremental crawling and sync (conditional requests); versioning and rollback history
- `security baseline` and `security compare` commands
- Agent benchmark (§15): answer accuracy, tokens and latency against raw HTML and plain text (extraction fidelity is measured)
- Sharded site maps for large sites
- PyPI release
- Navigation menus built without `<nav>` or `role="navigation"` (for example the MkDocs default theme) are not recorded

## Measured so far

- **Synthetic fixture (7 pages):** the example agent answered from the correct
  section with 3 HTTP requests.
- **Real site** (the author's portfolio; report not published): 1 page,
  244/249 visible text chunks (99.5% of characters) captured, with only
  interface labels excluded. Crawl and build took 1.4 s. The agent picked
  the right section for 5 of 6 questions, using 3 requests and 34 KB per
  question (the raw HTML is 116 KB, but its visible text is only about 7.7 KB).
  These are functional checks on one small site, not a benchmark.

- **Multi-site validation** ([run](test-runs/2026-12-19-multisite/README.md)),
  before → after Phase 2:
  - MkDocs: pages 1 → 38 (a redirect loop on trailing slashes), headings 0% → 100%;
  - Sphinx: headings 0% → 100% (permalink `¶` glyphs), navigation 0 → 9 entries;
  - Pelican: content characters 80.7% → 99.7%, headings 68.5% → 100%,
    internal links 48.6% → 100%;
  - portfolio: headings 77.8% → 100%;
  - JS-only shell: correctly warned.

## Security fixes (December 2026 scan)

A strict scan of the repository (secrets across the full git history,
static analysis, dependency audit, workflow audit, manual review and an
end-to-end leak probe) found no real credentials. It found these defects in
WEFT itself, all fixed and covered by `tests/test_hardening.py`:

- **Secrets in report evidence.** Infrastructure findings (`internal-hostname`,
  `sensitive-path`) quoted whole URLs, including `user:password@` and query
  tokens, in the JSON and SARIF reports and on the console. Evidence for every
  non-secret finding is now masked.
- **Reversible hashes in reports.** `value_sha256` (a plain SHA-256 of each
  value) let low-entropy values such as social security numbers be recovered.
  Reports now carry a per-scan keyed `value_id`, and fingerprints use only
  16 bits of the value's hash (report format 0.2, fingerprint v2: accepted
  risks recorded before this change must be re-accepted).
- **Workspace permissions.** `.weft-tools/` is now 0700 with 0600 files, and
  `weft-tools init` adds it and `weft-output/` to `.gitignore`
  (`--no-gitignore` to skip).
- **Approval record paths.** `serve` rejects paths that leave the public
  directory or pass through a symlink.
- **Crawl-delay.** Capped at 60 seconds, with a note in the build output.
- **Example agent.** Follows only http(s) links on the manifest's origin and
  caps document size.
- **Preview server.** 10-second socket timeout per request.
- **Default gate.** `security.block_on` now defaults to `high`, so leaked JWTs,
  Google API keys, card and social security numbers also block publishing.
- **CI.** Actions pinned to commit SHAs, checkout credentials not persisted,
  concurrency limits, Dependabot for actions and pip, `ruff format --check`
  and ruff's security rules (`S`) enforced.

## Changes in Phase 2 (extraction quality)

Additive format fields (still `weft_version: "0.1"`; old documents stay valid):

- `ListBlock.sublists`: nested list structure;
- `TableBlock.header_rows`: tables with several header rows, and span expansion;
- `Section.anchor_kind`: heading or container anchors;
- `Freshness.source_modified_basis`: meta, JSON-LD, HTTP or sitemap.

Behaviour changes:

- **URL normalisation keeps trailing slashes.** Page ids are unchanged.
  `url` values for directory-style pages now end in `/`, as served.
- `<link rel=canonical>` is detected when `rel` holds several tokens or
  mixed case. Canonicals to another host, or to another fetched page, are
  ignored with a warning.
- The charset is taken from `<meta charset>` or a BOM when the HTTP header has none.
- Definition lists keep every term and description.
- ARIA landmark roles are recognised.
- Header and footer inside articles are kept.
- Permalink glyphs and "Back to top" links are dropped.
- Pagination arrows stay as page links.
- Links to duplicate URLs resolve.
- One failing page no longer aborts the build (`extraction_failed:<Type>` warning).
- Deep nesting (20,000 levels) no longer crashes.
- New option `extraction.exclude_selectors` (CSS selectors, validated at load).
- Security rules: `payment-card` no longer matches inside hex digests;
  `prompt-injection-role` requires a role-taking phrase after "you are now".
  WEFT's own `*sha256` digest fields are not scanned as secrets.
