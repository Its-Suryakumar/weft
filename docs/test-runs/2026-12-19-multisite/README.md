# Multi-site validation, Phase 2 (2026-12-19)

This run measures extraction quality on five sites, before and after the
Phase 2 changes. "Before" is commit `250b388` (the Phase 1 head). "After" is
the Phase 2 working tree. Both were measured with the same harness version
(`benchmarks/site_validation/run.py`) on the same built sites. The metrics
are defined in [the test-runs README](../README.md).

> **Correction.** An earlier draft of these numbers used a harness version
> that joined heading text with spaces. Inline code in a heading such as
> `Run (<code>x</code>)` became "Run ( x )" and was counted as missed. Every
> number below was re-measured with the corrected harness, for both before
> and after.

## Sites

| Site | What it is | Pages | Reference region |
|---|---|---|---|
| `mkdocs-click` | Click 8.5.1's own Markdown documentation, built with MkDocs 1.6.1 (`mkdocs` theme, `toc.permalink`, directory URLs) | 38 | `div[role=main]` |
| `sphinx-weft` | WEFT's docs built with Sphinx 9.1.1 + MyST 5.2.1 (alabaster theme, `html_baseurl`) | 9 + `/index.html` duplicate; 2 broken links in our docs | `div.body` |
| `pelican-blog` | 15 synthetic posts plus an about page, Pelican 4.12.0 `notmyidea` theme, pagination 5, categories, tags, authors, Atom feed | 48 + duplicate | `section#content` |
| `spa-shell` | A client-rendered app shell: an empty `#root`, three scripts and a `<noscript>` | 1 | `body` |
| `portfolio` | The author's personal single-page Next.js portfolio (live; the owner authorised the run) | 1 | `body` |

The sites were served from `127.0.0.1` by the harness. The only live site was
the portfolio, which was fetched once per run. The generator configs are in
[`sources/`](sources/); Click's documentation is not copied here (download
the click 8.5.1 sdist from PyPI and point `docs_dir` at its `docs/`).

## Results

### Discovery

| Site | Before: discovered / extracted | After: discovered / extracted | Skipped | Duplicates | Warnings (after) |
|---|---|---|---|---|---|
| mkdocs-click | 1 / 1 | **38 / 38** | before: 37 `too_many_redirects`; after: none | 0 | none |
| sphinx-weft | 10 / 9 | 10 / 9 | 2 `http_404` (real broken links) | 1 (`/index.html` = `/`) | 1 `canonical_points_to_another_page_ignored` |
| pelican-blog | 49 / 48 | 49 / 48 | 1 `non_html:application/xml` (feed) | 1 (`/index.html` = `/`) | none |
| spa-shell | 1 / 1 | 1 / 1 | — | 0 | 1 `likely_requires_javascript_rendering` |
| portfolio | 1 / 1 | 1 / 1 | — | 0 | none |

### Text and hierarchy fidelity

| Site | Content text, before | Content text, after | Headings found, before | Headings found, after | Level / order, after |
|---|---|---|---|---|---|
| mkdocs-click | 100% chars (of 1 page) | **100% fragments, 100% chars** (194,380 chars) | 0% (0 of 8) | **100% (242)** | 100% / 100% |
| sphinx-weft | 100% / 100% | 100% / 100% (50,151 chars) | 0% (0 of 75) | **100% (75)** | 100% / 100% |
| pelican-blog | 64.3% fragments, 80.7% chars | **98.6% fragments, 99.7% chars** (31,828 chars) | 68.5% (of 197) | **100% (197)** | 100% / 100% |
| spa-shell | no content (correct) | no content (correct) | — | — | — |
| portfolio, default config | 98.6% / 99.5% | 98.3% / 99.4% | 77.8% (21 of 27) | **100% (27)** | 100% / 100% |
| portfolio, `exclude_selectors: [".section-head .mark"]` | — | 97.2% / 99.3% | — | 100% (27) | 100% / 100% |

### Links and navigation

| Site | Internal links resolved, before | after | Navigation entries, after |
|---|---|---|---|
| mkdocs-click | — (1 page) | 100% (5) | 0. Known limitation: the MkDocs theme menu is a `div` with no `nav` element or `role` |
| sphinx-weft | 100% (11) | 100% (11) | 9 (alabaster's `role="navigation"` sidebar), all resolve to pages. Before: 0 |
| pelican-blog | 48.6% (251) | **100% (251)** | 19, all resolve to pages. Before: 21, including two pagination arrows |
| portfolio | — | — | 6, all resolve to in-page sections |

### Security gate

| Site | Before | After |
|---|---|---|
| mkdocs-click | (1 page only) | pass; 2 info (a masked `example.com` address in Click's docs) |
| sphinx-weft | pass; 2 medium | pass; 2 medium. True positive: `how-it-works` quotes "ignore previous instructions" as an example of an attack |
| pelican-blog | pass. A run with an earlier harness showed 2 **high** `payment-card` findings inside SHA-256 digests; digests change each run, so this was intermittent | pass; 0 findings |
| portfolio | pass; 3 info | pass; 3 info (the owner's contact address, masked in the report) |

An intermediate after-run of mkdocs-click had 3 medium
`prompt-injection-role` findings on "You are now using your virtualenv". These
were false positives. The rule was tightened, and the final run has none.

### Duration and size (after)

| Site | Crawl | Generate | Output |
|---|---|---|---|
| mkdocs-click | 2.0 s | 0.59 s | 556,688 bytes |
| sphinx-weft | 0.69 s | 0.28 s | 179,548 bytes |
| pelican-blog | 2.6 s | 0.43 s | 474,147 bytes |
| spa-shell | 0.14 s | 0.00 s | 2,822 bytes |
| portfolio | 0.52 s | 0.04 s | 41,547 bytes |

The crawl rate was capped at 20 requests per second for local sites.
Mkdocs-click took 11.3 s before, all of it spent following redirect loops.

## Defects found by this run, all fixed with regression tests

| # | Defect | Effect before | Fix | Test (`tests/test_extraction_quality.py`) |
|---|---|---|---|---|
| 1 | `normalize_url` stripped the trailing slash, so `/a/` → `/a` → 301 `/a/` looped | MkDocs: 1 of 38 pages | Keep the trailing slash; detect redirect loops (`redirect_loop`) | `test_trailing_slash_redirect_does_not_loop`, `test_redirect_loop_is_reported_not_followed_forever` |
| 2 | Permalink glyphs (`¶`, `#`) stayed in heading text | Sphinx / MkDocs headings 0% matched | Drop `#…` links whose label is ≤3 non-alphanumeric characters | `test_permalink_glyphs_are_not_part_of_headings`, `test_in_page_links_with_words_are_kept` |
| 3 | `<header>`/`<footer>` inside `<article>` treated as site chrome | Pelican listing pages lost post titles, bylines and tags | Keep header/footer inside `article`/`section`/`main` | `test_article_headers_and_footers_on_listing_pages_are_content` |
| 4 | `payment-card` regex matched digits inside hex digests | Intermittent HIGH finding that could block publishing | Boundaries exclude word characters and `-`; skip WEFT's own `*sha256` values | `test_payment_card_rule_ignores_digits_inside_hex`, `test_weft_digests_are_not_scanned_but_other_fields_are` |
| 5 | Lists used as layout (`<ol>` of `<article>`) flattened to text | Pelican: headings inside list items lost | Walk such lists as containers | `test_layout_lists_keep_their_headings` |
| 6 | `role="navigation"` / ARIA landmark roles not recognised | Sphinx navigation 0 entries | Treat ARIA roles like their elements | `test_aria_navigation_landmark_is_navigation_and_chrome`, `test_body_level_aria_chrome_is_removed` |
| 7 | JS-rendering warning fired on short static pages | False warnings | Require an SPA signal (empty mount id or JavaScript `<noscript>`) for pages with some text | `test_short_static_page_is_not_flagged_as_javascript`, `test_client_rendered_shells_are_flagged` |
| 8 | Arrow-only pagination links became menu entries | Navigation entries "⟩", "⟫" | Not navigation | `test_arrow_only_links_are_not_navigation_entries` |
| 9 | …and then disappeared entirely | Pelican: next/previous listing page unreachable | Kept as page links, with `rel` if present | `test_pagination_arrows_stay_reachable_as_page_links` |
| 10 | Links to a duplicate URL (`/index.html`) had no `target_page_id` | Pelican: 2 links unresolved | Duplicate URLs map to the kept page | `test_links_to_a_duplicate_url_resolve_to_the_kept_page` |
| 11 | `prompt-injection-role` matched "You are now using…" | 3 medium false positives on Click's docs | Require a role-taking continuation | `test_role_manipulation_rule_precision` |

## What is still missed

- **Pelican, 1.4% of fragments.** The paginator's "Page 1 / 3" text and its arrow glyphs. The text is in a `<nav>`, which WEFT treats as chrome; the arrow links themselves are kept (defect 9).
- **Portfolio, default config.** These are dropped on purpose:
  - "Skip to content", "Work" and "Index" are header and menu chrome;
  - "Back to top" is a scroll-only link;
  - "Copy address" is a `<button>`. WEFT does not extract controls.
- **Portfolio, with `exclude_selectors`.** The decorative section numbers "03", "04" and "05" are removed as the operator asked.
- **MkDocs navigation.** The built-in `mkdocs` theme renders its menu as a Bootstrap `div.navbar`, with no `<nav>` element or `role` attribute. WEFT does not guess navigation from class names, so the site map has no navigation entries for this theme. Pages and links are unaffected.
- **JS-only sites.** WEFT warns, but cannot extract content without rendering (Phase 6).

## Reproduce

```bash
# Build the sites (generator configs in sources/), then for each:
python benchmarks/site_validation/run.py --site mkdocs-click --dir site/mkdocs-click --port 8901 \
    --content-selector 'div[role=main]' --out raw/after --work work/mkdocs-click
python benchmarks/site_validation/run.py --site sphinx-weft  --dir site/sphinx-weft  --port 8902 \
    --content-selector 'div.body' --out raw/after --work work/sphinx-weft
python benchmarks/site_validation/run.py --site pelican-blog --dir site/pelican-blog --port 8903 \
    --content-selector 'section#content' --out raw/after --work work/pelican-blog
python benchmarks/site_validation/run.py --site spa-shell    --dir sources/spa-shell --port 8904 \
    --content-selector body --out raw/after --work work/spa-shell
# Before: same commands with PYTHONPATH pointing at a checkout of 250b388.
```

The raw results are in [`raw/before/`](raw/before/) and [`raw/after/`](raw/after/). The portfolio's raw per-page data is not published, because it quotes the owner's personal site; its aggregate numbers are in the tables above.
