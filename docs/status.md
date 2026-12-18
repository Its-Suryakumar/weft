# Implementation status

Last updated: 2026-12-18. Evidence is the automated test suite (`pytest`) unless
stated otherwise.

## BUILD.md §22: Version 1 success criteria

| # | Criterion | Status | Evidence / gap |
|---|---|---|---|
| 1 | Install AgentWeb | ✅ | `pip install -e .`; `agentweb` console script. Not yet on PyPI. |
| 2 | Provide an authorised website URL | ✅ | `agentweb init --url`. |
| 3 | Discover eligible pages | ✅ | Sitemaps, links, seed URLs, robots.txt, scope (`tests/test_discovery.py`). |
| 4 | Extract and preserve original content | ✅ | `tests/test_extraction.py`. HTTP-only, no JS rendering. |
| 5 | Generate a structured representation | ✅ | `tests/test_build_validate.py`. |
| 6 | Validate it | ✅ | Schemas, digests, references, hierarchy, unexpected files. |
| 7 | Deterministic security checks | ✅ | Built-in rules over source and generated stages (`tests/test_security.py`). |
| 8 | Detect and prevent confirmed leaks | ✅ | Gate blocks; publish writes nothing (`test_publish_blocked_on_leak_writes_nothing`). |
| 9 | Separate security report | ✅ | JSON + SARIF in `.agentweb/reports/`. **HTML report not implemented.** |
| 10 | Publish approved resources over HTTP | ✅ | Approved snapshot + `agentweb serve`. |
| 11 | Independent agent discovers and consumes | ✅ (deterministic agent) | `examples/agent_client.py`, stdlib only, real sockets. **No LLM-based agent tested yet.** |
| 12 | Reproducible through automated tests | ✅ | 74 tests; CI workflow included. |
| — | Works on an actual website | ⚠️ **Not yet demonstrated** | Every run so far used the synthetic fixture site over HTTP. This environment's network policy blocks arbitrary sites. A real authorised site still has to be run. |

## Milestones (BUILD.md §19)

| Milestone | Status |
|---|---|
| M1 Foundation | ✅ packaging, config, schemas, CLI, ADRs |
| M2 Ingestion | ✅ |
| M3 Representation | ✅ (relationships file deferred by design, see spec §9) |
| M4 Security foundation | ✅ |
| M5 Agent access | ✅ HTTP. ❌ MCP adapter not started |
| M6 AI integration | ❌ not started (see architecture critique items 5 and 6) |
| M7 Verification | ⚠️ partial: tests and synthetic security cases done. Real-site run and HTML-vs-AgentWeb benchmark not done |

## Not implemented (known)

- MCP adapter
- AI provider abstraction, semantic enrichment, model-based security inference
- Agent attack simulation and AI red teaming
- HTML security report
- External scanner adapters (Gitleaks, etc.)
- Playwright rendering backend (pages that look JS-rendered produce a warning)
- Incremental crawling and sync (conditional requests); versioning and rollback history
- `security baseline` and `security compare` commands
- Benchmarks (§15): coverage, fidelity, token and latency comparison against raw HTML
- Sharded site maps for large sites; nested list structure (flattened in 0.1)
- MkDocs site (docs are plain Markdown for now)

## Measured so far

On the 7-page fixture site, the example agent answered "Where did she study for
her degrees?" with 3 HTTP requests (manifest, site map, one page). This is a
functional check, not a benchmark: the fixture is too small and too artificial
to support claims about token savings.
