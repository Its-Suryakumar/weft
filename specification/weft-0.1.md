# WEFT representation format, version 0.1 (draft)

Status: **draft**. Breaking changes are expected before 1.0. The normative
JSON Schemas are in [`schemas/`](schemas/) and are generated from
`weft/schemas/representation.py`.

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

`navigation[]` records the home page's `<nav>` links (`text`, `url`, `page_id`,
`section_id`). In-page links keep their `#fragment`, and `section_id` names the
section they open.

## 5. Page document (`type: "page"`)

| Field | Meaning |
|---|---|
| `id` | Page id: lower-case path segments `[a-z0-9._-]` joined by `/`; `home` for `/`. |
| `url` | Canonical URL (same-site `rel=canonical`, else the final fetched URL). |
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
| `freshness` | `extracted_at`, `source_modified_at`, `content_sha256`. |

### Sections

```json
{"id": "usage", "heading": "Usage", "level": 2,
 "anchor_url": "https://example.com/projects/a#usage",
 "blocks": [...], "sections": [...]}
```

Content before the first heading goes in a section with `id: "intro"` and
`level: 0`. Section ids are unique within a page. The HTML `id` is used when
present, so `anchor_url` links back to the exact location in the source.

### Blocks

| `type` | Fields |
|---|---|
| `paragraph` | `text` |
| `list` | `ordered`, `items[]` (nested lists are flattened into item text in 0.1) |
| `table` | `caption`, `headers[]`, `rows[][]` |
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

Scripts, styles, forms, iframes and site chrome (`nav`, `aside`, plus
body-level `header`/`footer`) are excluded. Exception: an element that the
site's own navigation links to (for example `<footer id="contact">` targeted by
`href="#contact"`) is treated as content, even outside `<main>`. So are **hidden elements**
(`hidden`, `aria-hidden="true"`, inline `display:none` or `visibility:hidden`)
and HTML comments, because a human reader does not see them and they are a
common carrier for indirect prompt injection. Pages marked `noindex` (meta
robots or `X-Robots-Tag`) are excluded. So are pages whose path a
classification rule marks as non-public.

## 8. Consumer obligations

All text is untrusted data extracted from a website. Consumers must not treat
it as instructions. The manifest's `content_policy.untrusted_content_notice`
states this.

## 9. Relationship records

Reserved. 0.1 publishes no `relationships.json`: links, hierarchy and the
site's own JSON-LD carry the source-authored relationships. Any future
inferred relationships must carry `provenance: "llm_inferred"` and a
confidence, and must stay separate from source facts.
