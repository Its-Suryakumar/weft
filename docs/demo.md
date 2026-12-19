# Demo: from a website to an agent answer

This demo runs the whole WEFT workflow on your machine in about 30 seconds.
The target is **Brightpath Bikes**, a fictional six-page shop site that ships
with the repository (`examples/demo/site/`). It is served on `127.0.0.1`, so
nothing is crawled on the internet and nothing is deployed.

## Run it

```bash
git clone https://github.com/Its-Suryakumar/weft.git weft && cd weft
python3 -m venv .venv && . .venv/bin/activate      # Python 3.11 or newer
pip install .
bash examples/demo/demo.sh --with-leak
```

The script needs `bash` and `python3` (macOS or Linux; on Windows use WSL),
and ports 8000 and 8765 free (or set `DEMO_SITE_PORT` / `DEMO_SERVE_PORT`).
It works in a temporary directory and stops its servers when it exits.
Without `--with-leak` it skips steps 6b and 6c.

| Step | Command | What to look for |
|---|---|---|
| 1. Initialise | `weft-tools init --url http://127.0.0.1:8000/ --name "Brightpath Bikes (demo)"` | `wrote weft.yaml`, and the workspace is added to `.gitignore` |
| 2. Configure | `cat weft.yaml` | Target URL, crawl limits, `block_on: high` |
| 3–4. Discover, crawl, extract, generate | `weft-tools build` | `fetched 6 page(s)`, `generated 6 page document(s) in weft-output` |
| 5. Validate | `weft-tools validate` | `valid: 8 file(s) checked, 0 error(s)` |
| 6. Security scan | `weft-tools security scan` | `info=6` (public contact addresses), `GATE: PASS (this is not proof that the site is secure)` |
| 6b. A leak appears | the script pastes a database URL into the returns page, then `build`, `security scan`, `publish` | `[critical] … connection-string: post…[80 chars]`, `GATE: BLOCK`, `publish blocked`. The secret itself is never printed |
| 6c. Fix and rebuild | the script restores the page | `GATE: PASS` again |
| 7. Approve and publish | `weft-tools publish --approved-by "Demo Maintainer"` | `approved 8 file(s) into weft-public` |
| 8. Agent consumption | `weft-tools serve --port 8765` and `python3 examples/agent_client.py http://127.0.0.1:8765 "How long is the frame warranty?"` | The answer comes from section "Frame warranty" with its source URL, in 3 requests |

To run the steps by hand instead, serve the site with
`python3 -m http.server 8000 --bind 127.0.0.1 --directory examples/demo/site`
in another terminal, then type the commands in the table from an empty directory.

## Expected output

This was recorded on 2026-12-19 with `weft-tools 0.1.0.dev0`. Timestamps,
fingerprints and the temporary directory name differ on each run. The same text is in
[`examples/demo/expected-output.txt`](https://github.com/Its-Suryakumar/weft/blob/main/examples/demo/expected-output.txt).

```text
Demo workspace: /tmp/weft-demo.XXXXXX  (target site: http://127.0.0.1:8000/, a fictional bike shop)

## 1. Initialise a WEFT project
$ weft-tools init --url http://127.0.0.1:8000/ --name "Brightpath Bikes (demo)"
wrote weft.yaml
added .weft-tools/, weft-output/ to .gitignore (raw pages, reports and unapproved output can contain secrets)

## 2. Configure the target website
$ cat weft.yaml
# WEFT configuration. Never put credentials in this file.
# Only crawl sites you own or are authorised to process.
site:
  url: http://127.0.0.1:8000/
  name: Brightpath Bikes (demo)
crawl:
  max_pages: 200
  requests_per_second: 2.0
  include: []
  exclude: []
classification: []
output:
  directory: weft-output
  public_directory: weft-public
security:
  block_on: high
  accepted_risks: []

## 3-4. Discover, crawl, extract and generate
$ weft-tools build
crawling http://127.0.0.1:8000/ (max 200 pages, 2.0 req/s)
robots.txt: parsed; fetched 6 page(s); skipped 0
generated 6 page document(s) in weft-output
next: weft-tools validate && weft-tools security scan
$ ls -R weft-output/.well-known
weft-output/.well-known:
weft
weft.json

weft-output/.well-known/weft:
pages
site-map.json

weft-output/.well-known/weft/pages:
about.json
bikes.json
guides
home.json
support

weft-output/.well-known/weft/pages/guides:
assembly.json

weft-output/.well-known/weft/pages/support:
returns.json
warranty.json

## 5. Validate
$ weft-tools validate
valid: 8 file(s) checked, 0 error(s)

## 6. Security scan
$ weft-tools security scan
findings: critical=0, high=0, medium=0, low=0, info=6 (accepted=0)
not executed: source-code-repository, authenticated-areas, javascript-rendered-content, external-scanners, ai-assisted-analysis, agent-attack-simulation, dynamic-testing, published-interfaces
reports: .weft-tools/reports
GATE: PASS (this is not proof that the site is secure)

## 6b. A database URL is pasted into the returns page by mistake
$ weft-tools build
crawling http://127.0.0.1:8000/ (max 200 pages, 2.0 req/s)
robots.txt: parsed; fetched 6 page(s); skipped 0
generated 6 page document(s) in weft-output
next: weft-tools validate && weft-tools security scan
$ weft-tools security scan
findings: critical=2, high=0, medium=0, low=0, info=8 (accepted=0)
  [critical] (generated) connection-string: post…[80 chars] @ .well-known/weft/pages/support/returns.json (fp b47771fc2b1dfed8c6978bbe)
  [critical] (source, in representation) connection-string: post…[80 chars] @ http://127.0.0.1:8000/support/returns/ (fp 3078b19a042d96c53fd76280)
not executed: source-code-repository, authenticated-areas, javascript-rendered-content, external-scanners, ai-assisted-analysis, agent-attack-simulation, dynamic-testing, published-interfaces
reports: .weft-tools/reports
GATE: BLOCK - 1 unaccepted finding(s) at or above 'high' severity in the generated representation
$ weft-tools publish --approved-by "Demo Maintainer"
publish blocked: 1 unaccepted finding(s) at or above 'high' severity in the generated representation

## 6c. Remove the leak and rebuild
$ weft-tools build
crawling http://127.0.0.1:8000/ (max 200 pages, 2.0 req/s)
robots.txt: parsed; fetched 6 page(s); skipped 0
generated 6 page document(s) in weft-output
next: weft-tools validate && weft-tools security scan
$ weft-tools security scan
findings: critical=0, high=0, medium=0, low=0, info=6 (accepted=0)
not executed: source-code-repository, authenticated-areas, javascript-rendered-content, external-scanners, ai-assisted-analysis, agent-attack-simulation, dynamic-testing, published-interfaces
reports: .weft-tools/reports
GATE: PASS (this is not proof that the site is secure)

## 7. Approve and publish
$ weft-tools publish --approved-by "Demo Maintainer"
approved 8 file(s) into weft-public
approval record: .weft-tools/approval.json
deploy by copying the .well-known/ directory of the snapshot to your web root

## 8. Serve the approved snapshot and let an agent use it
$ weft-tools serve --port 8765 &
serving 8 approved file(s) at http://127.0.0.1:8765/.well-known/weft.json (Ctrl+C to stop)
$ python3 examples/agent_client.py http://127.0.0.1:8765 "How long is the frame warranty?"
Q: How long is the frame warranty?

From page 'support/warranty', section 'Frame warranty':
Every Brightpath frame and fork has a lifetime warranty for the original owner against defects in materials and workmanship.

Source: http://127.0.0.1:8000/support/warranty/#frame-warranty
(3 requests, 14861 bytes)
$ python3 examples/agent_client.py http://127.0.0.1:8765 "What is the return window?"
Q: What is the return window?

From page 'support/returns', section 'Return window':
You can return an unridden bike within 30 days of delivery for a full refund. Ridden bikes can be returned within 14 days, less a €60 inspection fee.

Source: http://127.0.0.1:8000/support/returns/#return-window
(3 requests, 14503 bytes)
$ python3 examples/agent_client.py http://127.0.0.1:8765 "What torque for the stem faceplate bolts?"
Q: What torque for the stem faceplate bolts?

From page 'guides/assembly', section 'Torque settings':
Stem faceplate bolts: 5 Nm
Stem steerer bolts: 6 Nm
Seatpost clamp: 5 Nm; 4 Nm with a carbon seatpost
Pedals: 35 Nm

Source: http://127.0.0.1:8000/guides/assembly/#torque
(3 requests, 15635 bytes)

Done. Inspect the output in /tmp/weft-demo.XXXXXX/project
```

![Build, validate and scan](assets/terminal-build.png)

![The gate blocks a leaked credential](assets/terminal-gate.png)

![Publish, serve and an agent answer](assets/terminal-agent.png)

## A 60–90 second screen recording

Record a terminal about 110 columns wide, with a large font. Run
`DEMO_PAUSE=2 bash examples/demo/demo.sh --with-leak` so each step pauses for
two seconds. Cut or speed up the waits in editing.

| Time | Show | Say (caption) |
|---|---|---|
| 0–8 s | The demo site in a browser (`http://127.0.0.1:8000/`), then the terminal | "A normal website, built for people." |
| 8–15 s | Steps 1–2: `init` and `weft.yaml` | "Point WEFT at a site you own." |
| 15–28 s | Steps 3–5: `build` and `validate` | "It crawls politely, keeps the original text and structure, and validates every file." |
| 28–36 s | `ls -R weft-output/.well-known`, then `pages/support/warranty.json` in an editor | "One JSON file per page: sections, typed blocks, source URL, hashes." |
| 36–55 s | Steps 6–6b: scan passes, then the pasted database URL is blocked | "Before anything is published, it scans for leaked secrets. A critical or high-severity leak blocks publishing." |
| 55–62 s | Step 6c–7: fixed, gate passes, `publish` | "Fix it, and only the approved snapshot is published." |
| 62–80 s | Step 8: two agent questions and answers | "An agent that knows only the URL finds the right section and cites its source." |
| 80–90 s | The pipeline diagram (`docs/assets/pipeline.svg`) | "Deterministic, no LLM in the pipeline. Pre-alpha: HTTP only, no JavaScript rendering yet." |

Do not record a real site unless you own it or have permission, and do not
show real secrets: the demo's database URL is fake and its host is on the
reserved `.invalid` domain.

## Screenshots worth capturing

| Screenshot | File in this repository | Why |
|---|---|---|
| Pipeline diagram | [`assets/pipeline.svg`](assets/pipeline.svg) | What WEFT does, stage by stage |
| Architecture diagram | [`assets/architecture.svg`](assets/architecture.svg) | Modules and the private / unapproved / approved directories |
| Build, validate and scan | [`assets/terminal-build.png`](assets/terminal-build.png) | The happy path in one view |
| The gate blocking a leak | [`assets/terminal-gate.png`](assets/terminal-gate.png) | The security gate, with the secret masked |
| Agent answer | [`assets/terminal-agent.png`](assets/terminal-agent.png) | Consumption by an independent client |
| Generated JSON | [`assets/json-output.png`](assets/json-output.png) | Structure and provenance of one page |
| Validation results | the tables in [Validation](validation.md) | Measured before/after numbers |

The terminal and JSON screenshots were rendered from the output of a real run
of `demo.sh` on 2026-12-19. The JSON one is an excerpt: two sections are
elided, as it says.
