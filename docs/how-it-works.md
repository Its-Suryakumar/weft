# How it works

This page follows one website through every stage. The examples are real
output from the demo site in `examples/demo/` (a fictional bike shop, served
on 127.0.0.1 by `examples/demo/demo.sh`). See [the demo](demo.md) to run it
yourself.

## The big picture

```
weft.yaml
   │
   ▼
1 Discover ──► 2 Extract ──► 3 Structure ──► 4 Generate ──► 5 Validate ──► 6 Scan + gate ──► 7 Publish ──► 8 Serve ──► agents
   crawler      HTML→tree     hierarchy       JSON files     integrity      security          approval      HTTP
```

WEFT keeps three directories apart, because they hold data of different trust:

| Directory | Holds | Ever published? |
|---|---|---|
| `weft-output/` | The latest build (not yet approved) | No |
| `.weft-tools/` | Raw HTML, build record, security reports, approval record | **Never** |
| `weft-public/` | The snapshot that passed the gate | Yes, when you deploy it |

## 1. Discover (`weft-tools build`, first half)

The crawler starts from `site.url`. It also queues URLs from the sitemaps
listed in robots.txt (or `/sitemap.xml`) and any `crawl.seed_urls`.

For every URL it:

1. **Normalises** it: lower-case host, no default port, no fragment, no
   tracking parameters (`utm_*`, `fbclid`, …), sorted query. `/about` and
   `/about?utm_source=x` are the same page. A trailing slash is kept:
   `/docs/` and `/docs` can be different resources.
2. **Checks scope:** same host and port only, plus `include`/`exclude` globs.
3. **Checks robots.txt**, following RFC 9309. If robots.txt can't be reached,
   nothing is crawled.
4. **Fetches politely:** at most `requests_per_second` (default 2), body capped
   at 5 MB, redirects followed by hand so every hop is re-checked for scope
   and robots.
5. **Honours publisher signals:** `noindex` pages are left out, and links on
   `nofollow` pages are not followed.

Demo run: robots.txt allows everything; the crawl follows links from the home
page and fetches 6 pages in about 3 seconds at the default 2 requests per second.

## 2. Extract

Each HTML page becomes a tree of **sections** (one per heading) holding typed
**blocks**:

| Block | From |
|---|---|
| `paragraph` | `<p>` and loose text |
| `list` | `<ul>`, `<ol>` (nested lists kept in `sublists`), `<dl>` (as "term: description") |
| `table` | `<table>`: caption, headers (multi-row headers joined with " / "), rows with `rowspan`/`colspan` expanded |
| `code` | `<pre>`: whitespace kept, language from `class="language-…"` |
| `quote` | `<blockquote>` with `cite` |
| `image` | `<img>` / `<figure>`: src, alt, caption |

Rules that matter:

- **Original text only.** Whitespace is collapsed; nothing is summarised or rewritten.
- **Where content is taken from:** inside `<main>` (or a single `<article>`,
  or `<body>`), plus any element the site's own navigation links to, such as
  a contact section in `<footer id="contact">` linked by `href="#contact"`.
- **What is dropped:** scripts, styles, forms, buttons, site chrome
  (`nav`, `aside` and body-level `header`/`footer`, or their ARIA roles;
  a header or footer inside an article stays), "Back to top" links,
  permalink glyphs such as `¶`, anything matching
  `extraction.exclude_selectors`, HTML comments, and **hidden elements** (`hidden`, `aria-hidden="true"`,
  `display:none`). Hidden text is where prompt injection usually hides. The
  security scan still reads it from the raw HTML.
- **Metadata:** title, description, language, allow-listed meta tags (Open
  Graph, author, …), and JSON-LD exactly as authored. Other meta tags, such
  as `csrf-token`, are never copied.

A real section from the demo site (`examples/demo/site/guides/assembly/`),
with its nested list kept in `sublists`:

```json
{
  "id": "steps",
  "heading": "Steps",
  "level": 2,
  "anchor_url": "http://127.0.0.1:8000/guides/assembly/#steps",
  "anchor_kind": "heading",
  "blocks": [
    {"type": "list", "ordered": true,
     "items": ["Unpack the bike and remove the fork spacer.", "Fit the handlebar:",
               "Fit the pedals. The left pedal has a reverse thread.", "Inflate the tyres to …"],
     "sublists": [[], [{"type": "list", "ordered": true,
                        "items": ["Open the stem faceplate.", "Centre the handlebar.",
                                  "Tighten the four faceplate bolts in a cross pattern."],
                        "sublists": []}], [], []]}
  ],
  "sections": []
}
```

It sits at level 2 under "Assembly guide" (h1), exactly as on the page.

## 3. Structure

Page hierarchy comes from URL paths: `/projects/a` is a child of
`/projects` if that page exists, otherwise of the home page. It is marked
`derived`, so nobody mistakes it for something the site stated. Navigation
menus are recorded separately. On the demo site, the `<nav>` menu becomes:

```json
[{"text": "Home",           "url": "http://127.0.0.1:8000/",                 "page_id": "home",            "section_id": null},
 {"text": "Assembly guide", "url": "http://127.0.0.1:8000/guides/assembly/", "page_id": "guides/assembly", "section_id": null},
 "… Bikes, Warranty, Returns, About"]
```

On a single-page site, in-page links such as `#experience` keep their
fragment and `section_id` names the section they open.

## 4. Generate

Three kinds of file, all under `/.well-known/`:

```
.well-known/weft.json                      manifest (1.1 KB for the 6-page demo site)
.well-known/weft/site-map.json             every page: outline, excerpts, hashes (10.7 KB)
.well-known/weft/pages/guides/assembly.json  full content of one page (3.8 KB)
```

- **Manifest:** the entry point. An agent needs only the site's origin to find it.
- **Site map:** for each page, its title, description, hierarchy, a
  **verbatim excerpt**, and an outline of every heading with its own excerpt.
  Agents use it to pick the right page without downloading every page.
- **Page:** sections, links (each tied to the section it appears in), media,
  metadata, JSON-LD, plus `source` and `freshness`.

Every page records its provenance:

```json
"source":    {"url": "http://127.0.0.1:8000/guides/assembly/", "fetched_at": "2026-12-19T12:07:01Z",
              "http_status": 200, "source_sha256": "1077a154…", "http_last_modified": "Sat, 19 Dec 2026 12:06:49 GMT"},
"freshness": {"extracted_at": "2026-12-19T12:07:03Z", "source_modified_at": "2026-12-01T09:00:00Z",
              "source_modified_basis": "meta", "content_sha256": "3c88eaaa…"},
"content_provenance": "source",
"hierarchy_provenance": "derived"
```

**Integrity chain:** the manifest stores the SHA-256 of the site map, and the
site map stores the SHA-256 of each page. Consumers can check that what they
received is what was generated.

The build writes into a temporary directory and swaps it into place. It
refuses to delete an existing output directory that WEFT didn't create.

## 5. Validate (`weft-tools validate`)

| Check | Catches |
|---|---|
| Schemas, with unknown fields rejected | Malformed output; unexpected data such as a stray `debug_token` field |
| SHA-256 digests | Files edited after generation |
| References stay inside the output | `href: "../../etc/passwd"` |
| Hierarchy and link consistency | Orphan parents, links to missing pages |
| No unexpected files | A security report or other file accidentally placed in the output |

## 6. Security scan and gate (`weft-tools security scan`)

The scan runs in two **stages**:

- **Source:** the raw HTML, including comments, scripts and hidden elements.
  This describes what the website already exposes.
- **Generated:** every string and key in every output JSON file, located by
  JSON Pointer (for example `/sections/1/sections/7/blocks/2/text`). This is
  what WEFT would publish.

For each source finding, the report records whether it **propagated into the
representation**. That separates "your site leaks this" from "WEFT would
amplify this".

| Detector group | Examples | Default severity |
|---|---|---|
| Secrets | AWS, GitHub, GitLab, Slack, Stripe, OpenAI and Anthropic keys; private keys; DB connection strings | critical |
| Secrets | JWTs, Google API keys, URLs with credentials, signed URLs | high |
| Secrets | `password = …` style assignments (entropy-checked) | medium |
| Personal data | Payment cards (Luhn-checked), SSN pattern | high |
| Personal data | Email addresses | info |
| Infrastructure | Private IPs, internal or staging hosts, `/.env`, `/.git`, `/admin` | medium–high |
| Prompt injection | "ignore previous instructions", chat-template tokens, exfiltration requests | low–medium (heuristic) |
| Access boundary | A page classified non-public appears in the output | critical |

Values that look like documented examples (containing "example", such as
`AKIAIOSFODNN7EXAMPLE`) are downgraded to info. This avoids noise from
documentation, but a real credential containing the word is downgraded too. Every finding stores only a **redacted preview** (`h***@brightpath.example`,
`AKIA…[20 chars]`). Evidence for non-secret findings, such as an internal URL,
has credentials in URLs and query values masked. Reports hold no reversible
hash of a value: `value_id` is keyed per scan, and the fingerprint uses only
16 bits of the value's hash.

**The gate** blocks when a *generated*-stage finding is at or above
`security.block_on` (default `high`) and has not been accepted, or when
validation failed. Accepting a risk requires its fingerprint, a written
justification and an approver, and can carry an expiry date. Reports
(`.weft-tools/reports/security-report.json` and `.sarif`) can never be written into
the output.

The demo run produced 6 informational findings: the shop's public contact
addresses (in the raw HTML and in the generated files), which the site intends
to publish. The gate passed. With `--with-leak`, the demo pastes a database
URL into one page: the scan reports it as `critical`, the gate blocks, and
`publish` writes nothing. The report also
lists the checks that *did not* run (for example source-code scanning and
JavaScript rendering), so a pass is never mistaken for a full audit.

## 7. Publish (`weft-tools publish --approved-by NAME`)

Publishing does not trust an earlier scan. It:

1. hashes the current output,
2. re-runs validation and the security scan,
3. stops if the gate blocks; nothing is written,
4. copies the files into `weft-public/` and checks the copy hashes the same as what was scanned,
5. writes `.weft-tools/approval.json`: who approved, when, and the SHA-256 of every approved file.

Deploying means copying `weft-public/.well-known/` to your web root. That
step stays yours.

## 8. Serve (`weft-tools serve`)

A small standard-library HTTP server, for previewing and verification. At
start-up it checks every file against `approval.json` and refuses to start if
anything was changed, removed or added. It then serves an exact list of paths
(no directory browsing, no path traversal) with `nosniff`, `ETag`, CORS and
`Content-Security-Policy: default-src 'none'`. It binds to `127.0.0.1` by default.

## 9. How an agent uses it

`examples/agent_client.py` is deliberately independent: standard library only,
no WEFT imports. Asked "How long is the frame warranty?", it:

1. fetches `/.well-known/weft.json` (the manifest),
2. fetches the site map and checks its SHA-256 against the manifest,
3. scores pages and outline headings and excerpts against the question,
4. fetches the best page, checks its SHA-256, and picks the best section,
5. answers with that section's original text and its source URL.

Three requests, about 15 KB on the demo site. The agent is deliberately
simple (keyword matching): it answers "What is the return window?" from the
right section, but a question whose words match no heading, such as "Which
bike is best for touring and what does it weigh?", gets the home page. An
LLM-based agent would choose better; this one shows that the format can be
discovered and used without WEFT's code.

## Configuration reference (`weft.yaml`)

```yaml
site:
  url: https://your-site.example      # required; no embedded credentials
  name: Optional display name
crawl:
  max_pages: 200
  max_depth: 10
  include: []                          # path globs, empty = all
  exclude: ["/drafts/*"]
  seed_urls: []
  use_sitemap: true
  respect_robots: true
  requests_per_second: 2.0
  timeout_seconds: 15
  max_response_bytes: 5000000
classification:                        # non-public pages are never emitted
  - { pattern: "/internal/*", level: confidential }
output:
  directory: weft-output
  public_directory: weft-public
  workspace: .weft-tools
extraction:
  exclude_selectors: []               # CSS selectors to drop, e.g. [".decorative-number"]
security:
  block_on: high                       # critical | high | medium | low | info
  block_on_source_findings: false
  accepted_risks:
    - fingerprint: "<from the report>"
      justification: "Why this is acceptable"
      approved_by: "name"
      expires: "2027-03-31"
```
