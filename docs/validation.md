# Validation: how faithfully WEFT extracts real sites

This page summarises the multi-site validation run of 19 December 2026. The
full report, with every number, the raw JSON and the generator configs, is in
[test-runs/2026-12-19-multisite](test-runs/2026-12-19-multisite/README.md).

**What this measures.** Whether WEFT's output keeps the text, headings, links
and navigation of a site's main content, compared with the site's own HTML.

**What it does not measure.**
- Whether an AI agent answers questions better from WEFT than from raw HTML.
  That benchmark has not been run yet.
- Semantic accuracy: text that is present can still be attached to the wrong section.
- Token savings.

## Headline results

These were measured with the same harness, before and after the Phase 2
extraction fixes:

| Site | Metric | Before | After |
|---|---|---|---|
| MkDocs (Click's documentation) | Pages extracted | 1 | **38 of 38** |
| Pelican blog | Content characters found (character fidelity) | 80.7% | **99.7%** |
| Sphinx (WEFT's own docs) | Reference headings found | 0% | **100%** |

What went wrong before:

- **MkDocs:** the crawler removed trailing slashes, so `/page/` and the server's redirect back to `/page/` looped. Only the home page was extracted.
- **Pelican:** post titles, bylines and tags inside `<article>` headers were dropped as site chrome.
- **Sphinx:** the permalink symbol `¶` was glued to every heading's text.

Each defect now has a regression test.

> **Character fidelity is not semantic accuracy.** It is the share of the
> reference region's visible characters that appear somewhere in WEFT's text
> for that page. It says that text is *present*, not that it sits in the
> right section or means the same thing. Heading level and order agreement
> (below) are the structural checks.

## The five test sites

| Site | Generator and characteristics | Size | Reference region (chosen by a person) |
|---|---|---|---|
| `mkdocs-click` | Click 8.5.1's Markdown docs built with MkDocs 1.6.1; directory URLs, `toc.permalink`, Bootstrap theme | 38 pages | `div[role=main]` |
| `sphinx-weft` | WEFT's docs built with Sphinx 9.1.1 + MyST; alabaster theme, `¶` permalinks, `role="navigation"` sidebar | 9 pages, a duplicate, 2 broken links | `div.body` |
| `pelican-blog` | 15 synthetic posts with Pelican 4.12.0; pagination, categories, tags, authors, Atom feed | 48 pages | `section#content` |
| `spa-shell` | A client-rendered app shell: empty `#root`, scripts, `<noscript>` | 1 page | `body` |
| `portfolio` | The author's live single-page Next.js portfolio, crawled with permission | 1 page | `body` |

The first four were built locally and served from `127.0.0.1`. Only the
portfolio was fetched over the internet.

## Results after Phase 2

| Site | Pages extracted | Content characters | Headings found | Level / order agreement | Internal links resolved | Navigation entries | Security gate |
|---|---|---|---|---|---|---|---|
| mkdocs-click | 38 / 38 | 100% | 100% (242) | 100% / 100% | 100% (5) | 0 (see limitations) | pass, 2 info |
| sphinx-weft | 9 (+1 duplicate) | 100% | 100% (75) | 100% / 100% | 100% (11) | 9 | pass, 2 medium (true positives) |
| pelican-blog | 48 (+1 duplicate) | 99.7% | 100% (197) | 100% / 100% | 100% (251) | 19 | pass, 0 findings |
| spa-shell | 1 (empty) | — | — | — | — | 0 | pass; warned `likely_requires_javascript_rendering` |
| portfolio | 1 | 99.4% | 100% (27) | 100% / 100% | — | 6, all to sections | pass, 3 info |

Before Phase 2, for comparison:

| Site | Pages | Content characters | Headings | Internal links |
|---|---|---|---|---|
| mkdocs-click | 1 | — (1 page) | 0% | — |
| sphinx-weft | 9 | 100% | 0% | 100% |
| pelican-blog | 48 | 80.7% | 68.5% | 48.6% |
| portfolio | 1 | 99.5% | 77.8% | — |

The portfolio's character figure dropped from 99.5% to 99.4%. The cause is the
"Back to top" link, which is now dropped as interface text, on purpose.

**Security gate notes.** Sphinx's two medium findings are correct: a docs
page quotes "ignore previous instructions" as an example of an attack.
Prompt-injection rules are heuristic and never block by default. An
intermediate run found three false positives on Click's docs ("You are now
using your virtualenv"); the rule was tightened before the final run.

## Metric definitions

These are unchanged from [the test-runs method](test-runs/README.md):

| Metric | Definition |
|---|---|
| Pages extracted | Pages written to the representation (duplicates and skipped URLs are counted separately) |
| Content characters (character fidelity) | Share of the reference region's visible text, by characters, that appears in the WEFT page's text. Hidden elements are excluded from the reference |
| Content fragments | The same share counted per text node instead of per character |
| Headings found | Reference-region headings (`h1`–`h6`, permalink glyphs removed) whose text is a WEFT section heading |
| Level agreement | Found headings whose WEFT level equals the HTML level |
| Order agreement | Longest common subsequence of HTML and WEFT heading order, over the reference count |
| Internal links resolved | Region links to crawled pages whose WEFT link carries the target `page_id` |
| Navigation entries | Site-map navigation entries, and how many resolve to a page or section |

The reference region is a CSS selector picked by a person from each site's
template. It is independent of WEFT's own content detection, so WEFT is not
graded by its own rules.

## Known limitations

- **Matching is by text.** A fragment that also appears elsewhere on the page counts as found.
- **Only the reference region is graded.** Text outside it, such as menus, is excluded from the content metrics on purpose.
- **Pagination labels.** Pelican's paginator text ("Page 1 / 3") lives in a `<nav>` and is not extracted. The arrow links are kept as page links.
- **MkDocs navigation.** The default MkDocs theme renders its menu as a `div` with no `<nav>` element or `role`, so the site map has no navigation entries for it. Pages and links are unaffected.
- **JavaScript-only sites** are detected and flagged, not extracted. Browser rendering is not implemented.
- **Coverage.**
  - Four of the sites are local builds of one generator each, plus a synthetic shell.
  - No third-party live site was crawled.
  - Results on other site styles may differ.
- **Timing.** Durations come from one run on a shared container; treat them as rough.

## Reproduce

```bash
pip install -e ".[dev]"
python benchmarks/site_validation/run.py --site pelican-blog --dir path/to/built/pelican/site \
    --port 8903 --content-selector 'section#content' --out results/ --work work/pelican-blog
```

The harness serves the directory on `127.0.0.1` and writes
`<site>.summary.json` and `<site>.pages.json`. Generator configs and the
blog's source posts are in
[`sources/`](https://github.com/Its-Suryakumar/agentweb/tree/main/docs/test-runs/2026-12-19-multisite/sources).
The exact commands for every site are at the end of
[the full report](test-runs/2026-12-19-multisite/README.md#reproduce). To
measure the "before" state, run the same commands with `PYTHONPATH` pointing
at a checkout of commit `250b388`.
