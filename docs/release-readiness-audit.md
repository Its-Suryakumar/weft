# Release-readiness audit

**Date:** 19 December 2026 · **Baseline:** commit `732a778` (`main`), version
0.1.0.dev0 · **Scope:** Phase 0 of the post-v0.1 brief. No production code
was changed before this audit was written.

## 1. How the audit was done

| Check | Method | Result |
|---|---|---|
| Test suite | `pytest` in fresh virtual environments | **77 passed** on Python 3.11.15, 3.12.3 and 3.13.18 (≈22 s each) |
| Packaging | `uv build` (wheel and sdist), contents listed | Builds; **sdist content problem** (§4) |
| Lint | `ruff check` with E, F, W, I, B, UP, S and SIM rules (not configured in the repo) | 26 findings in package code; none is a functional bug (§3.4) |
| Types | `mypy weft --ignore-missing-imports` (not configured in the repo) | 13 errors in 3 files: type-narrowing gaps, one reused variable (§3.4) |
| Dependency licences | Installed distribution metadata | All permissive (§4.3) |
| Name collision | PyPI JSON API, plus inspection of the unrelated `weft` wheel's metadata (not executed) | **Hard collision** on import package and command (§4.1) |
| Extraction | Targeted HTML probes against `extract_page` | **5 defects confirmed**, including 1 data loss (§2.2) |
| Docs vs code | README, spec and docs read against the implementation | **3 inconsistencies** (§5) |
| TODO/FIXME | `grep` over package, tests and examples | None in code; one intentional TODO inside a test fixture |

## 2. Existing functionality

### 2.1 What works (tested)

| Stage | Module | State |
|---|---|---|
| Configuration | `weft/config.py` | Strict Pydantic model; credential-like keys rejected; classification rules |
| Discovery | `weft/discovery/` | robots.txt (RFC 9309 status semantics), sitemaps via defusedxml (index depth ≤ 2), same-host scope, manual redirect checks, size cap, rate limit and crawl-delay, `noindex`/`nofollow`, tracking-parameter removal |
| Extraction | `weft/extraction/html.py` | Sections from headings; paragraph, list, table, code, quote and image blocks; hidden elements and comments dropped; allow-listed meta tags; JSON-LD kept verbatim; nav targets outside `<main>`; inline spacing |
| Structure | `weft/structure/hierarchy.py` | Parent from nearest URL-path ancestor |
| Generation | `weft/generation/builder.py` | Manifest, site map, pages; SHA-256 chain; staging directory then swap; refuses to overwrite non-WEFT directories; URL-independent de-duplication |
| Validation | `weft/validation/validator.py` | Schemas, digests, references, hierarchy, unexpected files, symlinks |
| Security | `weft/security/` | 25 built-in rules (secrets, PII, infrastructure, prompt injection); source and generated stages; redaction; fingerprints; accepted risks with expiry; gate; JSON and SARIF reports |
| Publishing | `weft/publishing/` | Re-validation and re-scan at publish; digest binding; approval record; exact-path static server |
| SDK and CLI | `weft/sdk.py`, `weft/cli/main.py` | `init`, `build`, `validate`, `security scan`, `publish`, `serve`, `schema`, `version` |

Real-world evidence: one single-page site (the owner's portfolio), 99.5%
visible-text capture, gate pass, agent answered 5 of 6 questions correctly.

### 2.2 Extraction defects confirmed by probes

| # | Input | Actual output | Impact |
|---|---|---|---|
| E1 | `<link rel="canonical" href="…">` (any form) | `canonical_url` is always `None` | **Canonical URLs never used.** The `rel` matcher iterates the characters of each value. No test covers it. |
| E2 | `<dl><dt>Term</dt><dd>d1</dd><dd>d2</dd></dl>` | `["Term: d1"]` | **Data loss:** every `<dd>` after the first is dropped. |
| E3 | `<ul><li>One<ul><li>One.a</li>…</ul></li></ul>` | `["One One.a One.b"]` | Nested lists flattened into one string; structure lost. |
| E4 | Two-row `<thead>` with `rowspan`/`colspan` | Second header row becomes a body row; spans ignored | Table headers misread. |
| E5 | Nested heading without `id` inside `<section id="exp">` | `anchor_url: null` | Source links point to the page top (also seen on the portfolio). |
| E6 | Page declares `<meta charset="windows-1252">`, no charset in `Content-Type` | Decoded as UTF-8 | Mojibake on non-UTF-8 pages (found by code reading). |
| E7 | Decorative labels ("05", "06") and footer colophons | Kept as content | Known from the portfolio run; needs a site-owner control, not a guess. |

## 3. Known technical debt

1. **No lint, type or packaging checks in CI.** CI runs `pytest` only.
2. **No end-to-end test on a real multi-page site**, and no benchmark against
   raw HTML or plain text.
3. **Single-threaded synchronous crawler.** This is a deliberate choice, but
   large sites are slow: 2 requests per second by default.
4. **Static-analysis results:**
   - ruff: unsorted imports, `typing.Callable` instead of `collections.abc`,
     `timezone.utc` instead of `UTC`, `str`+`Enum` instead of `StrEnum`, one
     unused loop variable, `zip()` without `strict=`.
   - mypy: bs4 attribute values typed as `str | list | None` and used as
     `str` in `crawler.py`, and a variable reused for `str` and `Path` in
     `builder.py`. None of these fail at runtime today, but the unchecked
     attribute types are how E1 slipped through.
5. **`examples/agent_client.py` is a keyword matcher.** It is useful as an
   independence check, not as evidence of agent benefit.
6. **The page hierarchy is URL-path based only.** Sites with flat URLs get a
   flat hierarchy.
7. **No changelog and no versioning policy.**

## 4. Packaging problems

### 4.1 Name collision (blocker for publishing)

| | WEFT (this project) | Unrelated PyPI `weft` 0.9.126 (VanL/weft, MIT, 128 releases) |
|---|---|---|
| Distribution | `weft-tools` (available on PyPI) | `weft` |
| Import package | `weft` | `weft` |
| Console script | `weft` → `weft.cli.main:app` | `weft` → `weft.bootstrap:main` |
| Python | ≥ 3.11 | ≥ 3.12 |

Installing both in one environment overwrites one package's files with the
other's, and the last one installed wins the `weft` command. This must be
fixed before any release (Phase 1).

### 4.2 Source distribution content

The sdist is built from the working tree minus `.gitignore` entries. So it
includes anything present locally:
- `docs/test-runs/*` (approval records, security reports, build records);
- `mkdocs.yml`;
- `.github/`.

A maintainer with a local `weft-output/` copy under a different name, or
other run artifacts, would ship them. **Fix:** an explicit sdist include list.

### 4.3 Dependency licences

| Licence | Packages |
|---|---|
| MIT | typer, pydantic, pydantic-core, beautifulsoup4, soupsieve, PyYAML, rich, h11, anyio, … |
| BSD-3-Clause | httpx, httpcore, idna |
| PSF | defusedxml, typing-extensions |
| MPL-2.0 | certifi (file-level copyleft; fine as an unmodified dependency) |
| Apache-2.0 | WEFT itself |

No GPL-family runtime dependencies. Dev-only: pytest (MIT), jsonschema (MIT).

### 4.4 Other

- Classifiers lack a licence classifier. That's fine: PEP 639 `license`
  expression is set. They also lack Python version classifiers.
- No `[project.urls]` in `pyproject.toml`.
- Clean-install from a built wheel isn't tested in CI.

## 5. Documentation inconsistencies

| Where | Problem |
|---|---|
| `README.md` SDK example | `from weft import WEFT` raises `ImportError`; the class is `Weft` (left over from the rename). |
| `README.md` | Refers to `BUILD.md`, which isn't in the repository. (Fixed: the README no longer cites it; other docs explain it.) |
| `specification/weft-0.1.md` §7 | "So are hidden elements" follows the nav-target exception, so it reads as if hidden elements are treated as content. They are excluded. |
| `docs/what-we-built.md`, README | Describe the name collision, but no decision has been made yet. |
| `docs/status.md` | Accurate at the time; will need updating after each phase. |

## 6. Security concerns (to investigate in Phase 5)

| # | Concern | Current state |
|---|---|---|
| S1 | SSRF and DNS rebinding | Scope is the configured host, so redirects to other hosts are refused. But the configured host is never checked for resolving to loopback or private ranges, and DNS is re-resolved per request. Low risk while the operator chooses the host; matters for any hosted or multi-tenant use. |
| S2 | Decompression bombs | The size cap applies to decoded bytes, which is correct, but one compressed chunk can expand a lot before the check. Peak memory needs measuring. |
| S3 | Approval-record tampering | `.weft/approval.json` isn't authenticated. Anyone who can write the workspace can rewrite approvals together with files. It's a local-trust model; this needs documenting, and optionally binding approvals to the security report digest (already recorded). |
| S4 | Concurrent build and publish | No lock. A build during a publish is caught by the digest comparison, but the error message is generic. |
| S5 | Symlinks | The validator rejects symlinks in output. The approved-file loader rejects symlinked files. Symlinked directories inside the public directory are not checked. |
| S6 | Charset confusion | See E6. Mis-decoding can hide content from the scanner. |
| S7 | Logs | URLs are redacted in skip lists and warnings. Exception messages from httpx are reduced to the class name. No full secrets appear in CLI output: evidence is redacted. |
| S8 | External scanners | None integrated; reported as "not executed". |
| S9 | Prompt injection | Heuristic rules (low confidence) plus a consumer notice. There is no claim of detection completeness. |

## 7. Recommended fixes, in order

1. **Phase 1:** move the import package to `weft_tools` and the command to
   `weft-tools`; add an explicit sdist include list; add project URLs and
   Python classifiers.
2. **Phase 2:** fix E1–E6 with regression tests. Add a developer-controlled
   `extraction.exclude_selectors` option for E7, instead of a heuristic that
   could delete real content.
3. **Add to CI:** ruff (fixable categories), mypy, a wheel build and a
   clean-install smoke test.
4. **Fix the docs:** the README SDK example and spec §7; remove or qualify
   the `BUILD.md` reference.
5. **Phase 3:** build the benchmark before making any efficiency claim.
6. **Phase 5:** address S1–S5 with adversarial tests.
