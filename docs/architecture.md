# Architecture and decision record

This document covers four things: how the v0.1 implementation is put together,
a critical review of `BUILD.md`, the decisions taken for the unresolved items
in BUILD.md §18, and how WEFT compares with existing work.

`BUILD.md` was the project's original internal specification. It is not
published; references to its sections are kept for traceability.

## 1. Pipeline as implemented

```
weft.yaml
    │
    ▼
discovery/crawler.py ──► robots.txt (RFC 9309), sitemaps (defusedxml), same-host scope,
    │                     manual redirect checks, size caps, noindex/nofollow
    ▼
extraction/html.py ────► sections + typed blocks, links, media, allow-listed meta, JSON-LD
    │                     (hidden elements and comments excluded)
    ▼
structure/hierarchy.py ► parent/child/depth from URL paths
    ▼
generation/builder.py ─► weft-output/.well-known/...   (unapproved staging)
    │                     .weft-tools/source/*.html + build.json (workspace, never published)
    ▼
validation/validator.py  schemas, digests, references, hierarchy, unexpected files
    ▼
security/engine.py ────► source stage + generated stage + access-boundary check
    │                     → .weft-tools/reports/security-report.{json,sarif}
    ▼
publishing/publisher.py  re-validate, re-scan, gate → weft-public/ + .weft-tools/approval.json
    ▼
publishing/server.py ──► serves only approved, digest-verified files (stdlib HTTP)
    ▼
examples/agent_client.py independent consumer (stdlib only, no weft import)
```

Three directories keep trust levels apart:

| Directory | Contents | Published? |
|---|---|---|
| `weft-output/` | Latest build. Not yet approved. | No |
| `.weft-tools/` | Raw source HTML, build record, security reports, approval record. | **Never** |
| `weft-public/` | Snapshot that passed the gate, with every file digest recorded. | Yes, deployed by the developer |

## 2. Critical review of BUILD.md

These are the weaknesses found while implementing, with what v0.1 does about each.

1. **The format alone does not differentiate WEFT.** NLWeb, llms.txt and
   "markdown for agents" features at CDNs and hosts all give agents a
   machine-friendly view of a site. The defensible parts are (a) provenance
   and integrity, and (b) a security gate between extraction and publication.
   v0.1 puts its effort there. The value claim still needs the benchmarks in
   §15. None have been run yet (see `docs/status.md`).
2. **"Confirmed critical leak" was undefined.** v0.1 defines it as a
   generated-stage finding from a high-signal detector at or above
   `security.block_on`. Blocking does not depend on confidence. The only way
   past a block is an explicit, justified, optionally expiring accepted risk,
   keyed by fingerprint.
3. **Secrets already present in public HTML are already exposed.** WEFT
   cannot un-leak them. Its specific job is not to *amplify* them into a
   structured, agent-optimised feed, and to tell the developer. The report
   therefore separates `source` and `generated` findings, and states for each
   source finding whether it propagated into the representation.
4. **Excluding hidden content is a security control.** Text that humans cannot
   see (hidden elements, comments) is the main carrier of indirect prompt
   injection. Leaving it out of the representation is a stronger mitigation
   than any heuristic classifier. The scanner still reports it from the raw HTML.
5. **Prompt-injection detection is weak by nature.** The built-in heuristics
   are low confidence and do not block by default. The structural mitigations
   above, and consumers treating content as data, matter more. Model-based
   classification should be added only as an optional complement, never as a
   gate on its own.
6. **The model-orchestration scope (four tiers, routing, budgets, fallbacks) is
   premature.** No v1 task has yet been shown to need an LLM. LLM enrichment
   also risks blurring source and inferred content. Recommendation: add one
   provider interface when a specific AI task with a measurable benefit is
   chosen, not before.
7. **Agent attack simulation is costly, non-deterministic and easy to
   overclaim.** It belongs in a separate, opt-in harness with synthetic
   secrets. It must never be part of the default gate. Its results should be
   reported as observations about the specific models tested.
8. **The well-known path is not registered.** RFC 8615 expects registration.
   Until then, document the path and consider extra discovery hints (a `<link
   rel="alternate">` in HTML, or a line in `llms.txt`).
9. **No authenticity.** Digests give integrity, but nothing proves the site
   owner produced the files beyond the serving origin. Signatures (for example
   a detached JWS over the manifest) are a later option.
10. **Staleness.** A representation drifts from the live site. v0.1 records
    hashes and timestamps but has no incremental sync. Consumers should treat
    `generated_at` as the age of the data.
11. **Scale.** A single site map works for portfolio-sized sites. Sites with
    thousands of pages will need a sharded or paginated site map. Not addressed in 0.1.
12. **Scope of crawling.** The tool republishes content in a new form, so it is
    meant for sites the operator owns or is authorised to process. The CLI and
    config say so. Public availability is not permission.
13. **MCP SDK churn.** The Python SDK's v2 renamed core classes. The MCP
    adapter should pin a major version when it is built.

## 3. Decisions (BUILD.md §18)

Each record gives the alternatives, the decision and the rationale. Items not
listed here are open (see §4).

### D1. Manifest and page schema (§18.1)

- **Alternatives:** one large JSON file; a manifest plus per-page documents; Markdown files.
- **Decision:** a small manifest, one site map, and one JSON document per page. Pydantic models are the source of truth, unknown fields are rejected, and JSON Schemas are generated and checked in CI by a test.
- **Rationale:** agents fetch only what they need (the e2e test answers a question in 3 requests). Strict schemas stop unexpected data reaching the public output. Generated schemas cannot drift from the code.
- **Security:** `extra="forbid"` plus the validator's unexpected-file check guard the publish boundary.

### D2. JSON vs JSON-LD (§18.2)

- **Alternatives:** JSON-LD with a custom `@context`; Schema.org-only output; plain JSON.
- **Decision:** plain JSON for the canonical format. The site's own JSON-LD is embedded verbatim in `structured_data`, with source provenance.
- **Rationale:** no ontology before the basic representation is proven (BUILD.md §6.7). Existing Schema.org data is kept unchanged for interoperability. A JSON-LD `@context` can be added later without breaking consumers.

### D3. HTTP discovery convention (§18.3)

- **Decision:** `/.well-known/weft.json`, with relative references resolved per RFC 3986.
- **Trade-off:** dot-directories are awkward on some static hosts. Relative references let the files live at any base path.

### D4. Crawl scope and URL normalisation (§18.4)

- **Decision:** same hostname and port by default (other subdomains and hosts are out of scope); include/exclude path globs.
- **Normalisation:** lower-case scheme and host, default ports dropped, userinfo and fragments removed, dot segments resolved, trailing slashes **kept** (`/docs/` and `/docs` are different resources on most static hosts; removing the slash made directory-style sites redirect in a loop), tracking parameters dropped (`utm_*`, `fbclid`, …), remaining query parameters sorted.
- **Fetching:** redirects are followed manually so every hop is checked for scope and robots. This also blocks redirect-based SSRF to other hosts.
- **robots.txt:** per RFC 9309, 4xx means allow and 5xx or a network failure means disallow everything.
- **De-duplication:** pages are de-duplicated on a URL-independent content key, in addition to `rel=canonical`.
- **Known gap:** DNS rebinding of the configured host is not defended against.

### D5. Provenance and freshness (§18.6)

- **Decision:** content is `source`, hierarchy is `derived`, and `llm_inferred` is reserved.
- **Recorded per page:** raw-body SHA-256, canonical content SHA-256, fetch time, `Last-Modified`, `ETag`, and `article:modified_time`.
- **Rationale:** consumers can tell what the site said from what WEFT computed. Content hashes support future incremental sync.

### D6. Security scanner integration strategy (§18.7)

- **Decision:** a dependency-free built-in rule set behind a simple `Match` interface. External tools such as Gitleaks will be added as optional adapters that feed the same finding model.
- **Rationale:** the gate must work with zero external tools. Gitleaks (MIT) is the first adapter candidate. Semgrep, Trivy and Bandit target source code and dependencies, which matters only when a repository is provided.

### D7. Publishing and access-control model (§18.11)

- **Decision:** `publish` re-runs validation and the scan and does not trust earlier reports. It binds the approval to a digest of the exact representation. It writes an immutable snapshot plus an approval record that names the approver.
- **Serving:** `serve` checks every file against the approval record and serves an exact-path allowlist.
- **Classification:** rules (public, internal, confidential, restricted) exclude pages at build time, and the scanner checks again independently.
- **Rationale:** a human decision is explicit and auditable, and changing files after approval is detected. Deploying to production stays a developer action.

## 4. Open decisions

- Website framework or repository integration (§18.5): needed for source-code scanning. URL-only mode reports this gap.
- AI provider and security inference interfaces (§18.8, §18.9): see critique items 5 and 6.
- Safe agent-simulation architecture (§18.10): see critique item 7.
- Versioning and rollback (§18.12): the approved snapshot plus approval record is the natural unit. Keeping history is not implemented.
- MCP adapter: deferred until the HTTP format is stable; pin the SDK's major version.

## 5. Comparison with existing work

Status checked December 2026. These projects move quickly, so recheck before relying on this table.

| | What it is | Overlap with WEFT | Difference |
|---|---|---|---|
| **MCP** | Protocol for exposing resources and tools to AI applications | Planned transport for the representation | A protocol, not a representation generator or security gate. Complementary. |
| **NLWeb** (Microsoft) | Conversational `/ask` endpoint over Schema.org data; each instance is also an MCP server | Agent access to site content | A runtime query service, usually backed by an LLM and a vector store. WEFT produces static, verbatim, provenance-tagged files and gates them for leaks. They could work together: NLWeb could index WEFT output. |
| **WebMCP** | In-browser API for pages to expose tools to agents (W3C Community Group draft; API still moving) | Agent-facing interfaces | Actions inside a live page. WEFT is read-only content outside the browser. |
| **llms.txt** | Markdown index of key pages at `/llms.txt` | Discovery and an agent-friendly summary | Hand-written, no structure, provenance or integrity. Adoption is modest and AI crawlers rarely read it. WEFT could generate one as an interoperability output. |
| **Schema.org / JSON-LD** | Vocabulary for structured facts | Semantics | Covers entities, not page structure or content. Preserved verbatim by WEFT. |
| **XML sitemaps** | List of URLs for crawlers | Discovery | URLs only. WEFT reads them as input. |
| **Crawlers and extractors** (for example Trafilatura, Crawl4AI, Firecrawl) | Extract main content or Markdown | Extraction | Produce content for the *consumer's* pipeline. WEFT produces a *publisher-approved*, validated artifact with a security gate. |
| **Secret scanners** (Gitleaks, TruffleHog) | Detect credentials in code and files | Detection | Do not understand the representation or the publishing boundary. WEFT wraps detection in a stage-aware gate and should reuse them. |
