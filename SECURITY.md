# Security

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub's
**Security → Report a vulnerability** (private vulnerability reporting) on this
repository. Do not open a public issue for security problems.

## Security model (v0.1)

### What WEFT is designed to guarantee

- **Nothing is published without a passing gate.** `weft-tools publish` re-runs
  validation and the security scan itself and does not trust an earlier report.
  It refuses to write the public snapshot if the gate blocks. The approval is
  bound to a digest of the exact files that were scanned.
- **Confirmed critical and high-severity leaks block by default.** A generated-stage finding at
  or above `security.block_on` (default `high`) blocks publishing unless
  the developer records an accepted risk with a fingerprint, a justification
  of at least 10 characters, an approver, and optionally an expiry date.
- **Reports never enter the representation.** Reports go to the workspace
  (`.weft-tools/reports/`). Writing them inside the output or public directory
  is refused, and the validator rejects any unexpected file in the output.
- **Secrets are not repeated in reports or on the console.** Findings hold a
  redacted preview (for example `AKIA…[20 chars]`), never the value itself.
  Evidence for other findings (such as an internal URL) has credentials in
  URLs, query values and any embedded secret masked. Reports carry no
  reversible hash: `value_id` is keyed with a random key that exists for one
  scan only, and the fingerprint uses only 16 bits of the value's hash, too
  few to recover even a 9-digit number.
- **The workspace is private.** `.weft-tools/` (raw pages, reports, approval
  record) is created readable by the current user only (0700/0600), and
  `weft-tools init` adds it and `weft-output/` to `.gitignore`.
- **Only approved bytes are served.** `weft-tools serve` checks every file
  against the approval record and serves an exact-path allowlist. Modified,
  missing or extra files stop it from starting.
- **Crawled content is untrusted.** Extraction excludes hidden elements and
  HTML comments. The manifest carries an untrusted-content notice. WEFT
  never turns page text into instructions. No LLM is used in v0.1.
- **Polite, bounded crawling.** Same-host scope, robots.txt per RFC 9309,
  noindex and nofollow honoured, rate limits, response-size caps, and
  redirect hops checked for scope and robots.
- **No credentials in configuration.** `weft.yaml` rejects
  credential-like keys and URLs with embedded credentials.

### What WEFT does not guarantee

- **A passing scan does not mean the site is secure.** The built-in
  detectors cover common credential formats, some personal data,
  infrastructure hints and prompt-injection phrasing. They will miss things.
- **Values that look like documentation are downgraded.** A secret-shaped
  match containing "example" (for example `AKIAIOSFODNN7EXAMPLE`, or a
  connection string to `db.example.com`) is reported as `info` and does not
  block. A real credential that happens to contain the word is downgraded too.
- **URL-only mode cannot see source code, private resources, or content
  rendered by JavaScript.** Each report lists these under `coverage.not_executed`.
- **Prompt-injection heuristics are low confidence** and do not block by default.
- **No authentication or authorisation layer.** v0.1 publishes public
  content only. Classification rules exclude non-public paths, but they rely
  on the developer configuring them correctly.
- **Integrity, not authenticity.** Digests detect inconsistency. They do not
  prove who produced the files; the serving origin (HTTPS) is the trust anchor.
- **Local workspace trust.** Anyone who can write to `.weft-tools/` can change
  the approval record. Protect the workspace like any other build directory.
- **No DNS-rebinding protection** for the configured host.

### Safe operation

- Only crawl sites you own or are authorised to process.
- Scanning is passive. WEFT sends no attack traffic and does no active
  testing in v0.1.
- `weft-tools serve` binds to `127.0.0.1` by default. It is a local preview and
  verification server. In production, deploy the approved snapshot's
  `.well-known/` directory to your web server or CDN.
- Test fixtures build synthetic credentials at runtime. Never use real secrets in tests.
