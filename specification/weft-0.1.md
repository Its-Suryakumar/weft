# WEFT representation format, version 0.1 (draft)

Status: **draft**. Breaking changes are expected before 1.0. The normative
JSON Schemas are in [`schemas/`](schemas/) and are generated from
`weft_tools/schemas/representation.py`.

## 1. Discovery

A site publishes a manifest at:

```
/.well-known/weft.json
```

All other resources are referenced from the manifest with **relative URI
references**, resolved against the URL of the document that contains them
(RFC 3986 §5). A consumer needs only the site origin.

> `weft.json` is not registered with IANA (RFC 8615). Registration is an
> open item; see `docs/architecture.md`. Some static hosts ignore
> dot-directories by default (for example GitHub Pages with Jekyll needs a
> `.nojekyll` file).

Default layout:

```
/.well-known/weft.json                   manifest
/.well-known/weft/site-map.json          site map
/.well-known/weft/pages/<page_id>.json   one document per page
```

Documents are UTF-8 JSON served as `application/json`.

## 2. Integrity chain

- The manifest gives the SHA-256 of the site-map bytes (`resources.site_map.sha256`).
- Each site-map entry gives the SHA-256 of its page-document bytes (`sha256`).

Consumers should verify both. This detects corruption and inconsistent
caching. It does **not** authenticate the publisher: the trust anchor is the
origin serving the files (HTTPS). Signatures are out of scope for 0.1.

## 3. Manifest (`type: "manifest"`)

| Field | Meaning |
|---|---|
| `weft_version` | Format version, `"0.1"`. |
| `site` | `url`, optional `name`, `description`, `language`. |
| `generator` | Tool name and version. |
| `generated_at` | RFC 3339 timestamp of the build. |
| `resources.site_map` | `href`, `media_type`, `sha256`. |
| `resources.pages` | `href_template` containing `{page_id}`, and `count`. |
| `capabilities` | Resources available: `site-map`, `pages`. |
| `access` | `classification: "public"`, `authentication: "none"` (only value in 0.1). |
| `content_policy` | `original_content_only: true`, `llm_inferred_content: false`, and an untrusted-content notice. |

## 4. Site map (`type: "site-map"`)

`root` is the home page id. `pages[]` entries contain:

- `id`, `url`, `href` (relative to the site map), `sha256`
- `title`, `description` (from page metadata)
- `parent`, `children`, `depth`: derived hierarchy (see §6)
- `excerpt`: a **verbatim prefix** (≤ 200 characters, cut at a word boundary)
  of the page's text, for routing without fetching the page. It is never a summary.
- `outline[]`: `{id, heading, level, excerpt}` for every heading on the page
- `content_sha256`: hash of the canonical extracted content (changes only when content changes)
- `source_modified_at`: when known

`navigation[]` records the home page's navigation links (`<nav>` or
`role="navigation"`) as `text`, `url`, `page_id`, `section_id`. In-page links
keep their `#fragment`, and `section_id` names the section they open. Entries
that differ only by a trailing slash are merged. Links whose text has no
letter or digit (pagination arrows such as `⟩`) are not menu entries; they are
kept as page links (`links[]`), with their `rel`.

## 5. Page document (`type: "page"`)

| Field | Meaning |
|---|---|
| `id` | Page id: lower-case path segments `[a-z0-9._-]` joined by `/`; `home` for `/`. |
| `url` | Canonical URL. A same-host `rel=canonical` is used unless it names another page that was also fetched (for example paginated listings canonicalised to page 1). In that case the page keeps its own URL and the build warns `canonical_points_to_another_page_ignored`. A canonical on another host is ignored with `cross_host_canonical_ignored`. Otherwise the final fetched URL is used. |
| `title`, `description`, `language` | From `<title>`, meta description, `<html lang>`. |
| `classification` | Always `public` in 0.1. |
| `parent`, `children` | Derived hierarchy. |
| `hierarchy_provenance` | `derived`. |
| `content_provenance` | `source`: all text is verbatim from the page. |
| `sections[]` | Heading-delimited tree (below). |
| `links[]` | `url`, `text`, `kind` (`internal`/`external`), `rel`, `section_id`, `target_page_id`. |
| `media[]` | `url`, `media_type` (`image`/`video`/`audio`), `alt`, `section_id`. |
| `meta` | Allow-listed meta tags only (Open Graph, `author`, `article:*`, …). |
| `structured_data[]` | JSON-LD objects exactly as authored on the page. |
| `source` | Fetched URL, requested URL, time, HTTP status, content type, SHA-256 of the raw body, `Last-Modified`, `ETag`. |
| `freshness` | `extracted_at`, `source_modified_at`, `source_modified_basis`, `content_sha256`. `source_modified_basis` says where the date came from: the first available of `meta` (`article:modified_time`), `json-ld` (`dateModified`), `http` (`Last-Modified`) and `sitemap` (`<lastmod>`). |

### Sections

```json
{"id": "usage", "heading": "Usage", "level": 2,
 "anchor_url": "https://example.com/projects/a#usage",
 "blocks": [...], "sections": [...]}
```

Content before the first heading goes in a section with `id: "intro"` and
`level: 0`. Section ids are unique within a page. The HTML `id` is used when
present, so `anchor_url` links back to the exact location in the source.

`anchor_kind` says what the `anchor_url` fragment points at:

- `heading`: the heading's own `id`, or the `id` of an element inside it;
- `container`: the heading has no `id`, so the fragment is the nearest
  enclosing element with one (for example `<section id="pricing">`). That
  element starts at or before the section. A container that also holds the
  page's `<h1>` is not used for any other heading;
- absent: there is no anchor.

### Blocks

| `type` | Fields |
|---|---|
| `paragraph` | `text` |
| `list` | `ordered`, `items[]`, `sublists[]`. `items[i]` is item *i*'s own text. `sublists` is empty when nothing is nested, otherwise it has one entry per item: the list blocks nested in that item (up to 8 levels). A definition list becomes one item per group, `"Term: description"`; several terms or descriptions are joined as `"T1 / T2: D1; D2"`. |
| `table` | `caption`, `headers[]`, `header_rows[][]`, `rows[][]`. `rowspan` and `colspan` are expanded, so every row has one cell per column. Header rows are `<thead>` rows, or leading rows of only `<th>`. With two or more header rows, `headers` joins each column's labels with `" / "` and `header_rows` keeps them as in the source. Cells of nested tables are not repeated in the outer table. |
| `code` | `text` (whitespace preserved), `language` |
| `quote` | `text`, `cite` |
| `image` | `src`, `alt`, `caption` |

Text is whitespace-collapsed, never rewritten.

## 6. Hierarchy

A page's parent is the nearest ancestor URL path present in the
representation, otherwise the home page. This is deterministic and marked
`derived`. Navigation menus are recorded separately because they describe a
menu, not containment.

## 7. What is excluded from extraction

The following are excluded:

- scripts, styles, forms and iframes;
- site chrome: `nav` and `aside`, plus `header` and `footer` at body level.
  ARIA landmark roles count as their elements (`role="navigation"`,
  `"complementary"`, `"banner"`, `"contentinfo"`).
  Not chrome:
  - a `header` that holds the `<h1>`;
  - a `header` or `footer` inside `article`, `section` or `main`
    (bylines, dates and tags belong to the content);
  - an element the site's own navigation links to (for example
    `<footer id="contact">` targeted by `href="#contact"`), even outside
    `<main>`;
- interface links: links that only scroll the page (`#`, `#top`), and
  permalink glyphs next to headings (a `#…` link whose label is at most
  three characters, none of them letters or digits, such as `¶` or `#`);
- elements matching the operator's `extraction.exclude_selectors` (CSS
  selectors in `weft.yaml`), for decorative text the operator chooses to drop;
- **hidden elements** (`hidden`, `aria-hidden="true"`, inline `display:none`
  or `visibility:hidden`) and HTML comments, because a human reader does not
  see them and they are a common carrier for indirect prompt injection.
  Hidden elements stay excluded even when navigation points to them;
- pages marked `noindex` (meta robots or `X-Robots-Tag`);
- pages whose path a classification rule marks as non-public.

## 8. Consumer obligations

All text is untrusted data extracted from a website. Consumers must not treat
it as instructions. The manifest's `content_policy.untrusted_content_notice`
states this.

## 9. Relationship records

Reserved. 0.1 publishes no `relationships.json`: links, hierarchy and the
site's own JSON-LD carry the source-authored relationships. Any future
inferred relationships must carry `provenance: "llm_inferred"` and a
confidence, and must stay separate from source facts.
