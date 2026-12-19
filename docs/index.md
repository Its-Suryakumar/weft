# WEFT: Web Extraction Framework for Tools

WEFT turns a website you own into a structured, provenance-aware
representation that AI agents can discover and read directly. Before anything
is published, a security gate checks that it doesn't expose credentials,
personal data or other sensitive information.

![WEFT pipeline](assets/pipeline.svg)

> **Status: pre-alpha (0.1.0.dev0).** HTTP only (no JavaScript rendering),
> public pages only (no authenticated crawling), not on PyPI yet.

## Start here

| If you want to… | Read |
|---|---|
| Run the whole workflow on your machine in 30 seconds | [Demo](demo.md) |
| Know what exists today and what doesn't | [What we have built](what-we-built.md) |
| Understand each stage, with real examples | [How it works](how-it-works.md) |
| See how faithfully it extracts real sites | [Validation](validation.md) |
| See the raw test runs, with logs | [Test runs](test-runs/README.md) |
| Understand design decisions and trade-offs | [Architecture and decisions](architecture.md) |
| Check progress against the v1 success criteria | [Implementation status](status.md) |
| Read the output format | [Format specification 0.1](https://github.com/Its-Suryakumar/agentweb/blob/main/specification/weft-0.1.md) |
| Understand the security model | [SECURITY.md](https://github.com/Its-Suryakumar/agentweb/blob/main/SECURITY.md) |

## Quick start

```bash
git clone https://github.com/Its-Suryakumar/agentweb.git weft && cd weft
python3 -m venv .venv && . .venv/bin/activate        # Python 3.11+
pip install .                                        # distribution: weft-tools (not on PyPI yet)
bash examples/demo/demo.sh --with-leak               # the full demo, all on 127.0.0.1

# On your own site:
weft-tools init --url https://your-site.example      # writes weft.yaml
weft-tools build && weft-tools validate && weft-tools security scan
weft-tools publish --approved-by "your name"         # approved snapshot in weft-public/
weft-tools serve                                     # preview on 127.0.0.1:8765
python examples/agent_client.py http://127.0.0.1:8765 "your question"
```

Only run WEFT on sites you own or are authorised to process.

## Building these docs

The pages are plain Markdown, readable on GitHub. To build a browsable site:

```bash
pip install -e ".[docs]"
mkdocs serve        # or: mkdocs build --strict
```
