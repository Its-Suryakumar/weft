# Test runs

Each test run builds a WEFT representation of a real or realistic site and
measures it against the site's own HTML. Runs are reproducible: every run
folder holds the generator configs (or the page itself), the exact commands
and the raw JSON the harness wrote.

| Run | Sites | Result |
|---|---|---|
| 2026-12-19 portfolio (report not published: it contains the owner's personal site content) | 1 live page (owner-authorised) | First end-to-end run of v0.1 |
| [2026-12-19 multi-site](2026-12-19-multisite/README.md) | MkDocs (38 pages), Sphinx (12 URLs), Pelican blog (49 URLs), JS-only shell, portfolio (live) | Phase 2 before/after |

## Harness

`benchmarks/site_validation/run.py` runs a site and measures it. It works on a
static directory, which it serves on `127.0.0.1` for the duration of the run.
It also works on a live URL, which requires `--authorised`: use that only for
sites you own or may process.

```bash
python benchmarks/site_validation/run.py --site NAME --dir path/to/built/site --port 8901 \
    --content-selector 'div[role=main]' --out results/ --work work/NAME
python benchmarks/site_validation/run.py --site NAME --url https://example.com/ --authorised \
    --content-selector main --out results/ --work work/NAME \
    --config '{"extraction": {"exclude_selectors": [".decorative"]}}'
```

It writes two files: `NAME.summary.json` for the site, and `NAME.pages.json`
with one record per page.

## What is measured

**Reference content region.** A person picks a CSS selector for each site
from its template, such as `div[role=main]` for MkDocs or `div.body` for
Sphinx. The selector is independent of WEFT's own content-root logic, so WEFT
is not graded by its own rules. Text inside the region is what an agent must
not lose.

| Metric | Definition |
|---|---|
| Pages discovered | URLs fetched: extracted pages plus skipped ones (by reason), duplicates, noindex pages and excluded pages |
| Pages extracted | Pages written to the representation |
| Text fidelity: fragments | Share of the region's visible text fragments (text nodes, whitespace-normalised, hidden elements excluded) that appear in the WEFT page's text |
| Text fidelity: characters | The same share, weighted by length |
| Text fidelity: all visible | The same share over the whole `<body>`, chrome included. This is context only: WEFT removes navigation, headers and footers on purpose |
| Headings found | Region headings (`h1`–`h6`, with permalink glyphs removed) whose text is a WEFT section heading |
| Level match | Found headings whose WEFT level equals the HTML level |
| Order | Longest common subsequence of HTML and WEFT heading order, over the reference count |
| Internal links resolved | The region's internal links whose target page was crawled, and whose WEFT link carries that page's `target_page_id` |
| Navigation | Site-map navigation entries, and how many resolve to a page or to an in-page section |
| Duplicates | Pages dropped because their content matched an earlier page |
| Duration | Crawl and generation wall time, in seconds, on the machine used |
| Warnings and failures | Build warnings and skip reasons, counted |
| Security | Gate decision and finding counts by severity |

**Limitations of the method.**
- Matching is by text, so a fragment repeated elsewhere on the page counts as found.
- Content outside the chosen region is not graded.
- A region selector that matches nothing is counted in `pages_without_reference_region`.
- Durations are from one run on a shared cloud container: treat them as orders of magnitude.
