"""``weft-tools`` command-line interface (also ``python -m weft_tools``).

Exit codes: 0 success, 1 blocked or invalid, 2 usage/configuration error.
"""

from __future__ import annotations

import json
from pathlib import Path

import typer

from weft_tools import SPEC_VERSION, __version__
from weft_tools.config import DEFAULT_CONFIG_FILE, OutputConfig, WeftConfig, load_config, render_default_config
from weft_tools.workspace import ensure_gitignored

app = typer.Typer(
    name="weft-tools",
    help="WEFT: make websites understandable to AI agents, and check what you expose.",
    no_args_is_help=True,
    add_completion=False,
)
security_app = typer.Typer(help="Security assurance commands.", no_args_is_help=True)
app.add_typer(security_app, name="security")

ConfigOpt = typer.Option(DEFAULT_CONFIG_FILE, "--config", "-c", help="Path to weft.yaml.")


def _load(config: str) -> tuple[WeftConfig, Path]:
    path = Path(config)
    if not path.is_file():
        typer.echo(f"error: {path} not found. Run `weft-tools init --url <site>` first.", err=True)
        raise typer.Exit(2)
    try:
        return load_config(path), path.parent
    except Exception as exc:  # pydantic/yaml errors
        typer.echo(f"error: invalid configuration: {exc}", err=True)
        raise typer.Exit(2) from exc


@app.command()
def version() -> None:
    """Show tool and format versions."""
    typer.echo(f"weft-tools {__version__} (representation format {SPEC_VERSION})")


@app.command()
def init(
    url: str = typer.Option(..., help="Website URL you own or are authorised to process."),
    name: str | None = typer.Option(None, help="Site name."),
    config: str = ConfigOpt,
    force: bool = typer.Option(False, help="Overwrite an existing configuration file."),
    gitignore: bool = typer.Option(True, help="Add the workspace and unapproved output directories to .gitignore next to weft.yaml."),
) -> None:
    """Create weft.yaml."""
    path = Path(config)
    if path.exists() and not force:
        typer.echo(f"error: {path} already exists (use --force to overwrite)", err=True)
        raise typer.Exit(2)
    text = render_default_config(url, name)
    try:
        WeftConfig.model_validate(__import__("yaml").safe_load(text))
    except Exception as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    path.write_text(text, encoding="utf-8")
    typer.echo(f"wrote {path}")
    defaults = OutputConfig()
    private = [f"{defaults.workspace}/", f"{defaults.directory}/"]
    if gitignore:
        added = ensure_gitignored(path.resolve().parent, private)
        if added:
            typer.echo(f"added {', '.join(added)} to .gitignore (raw pages, reports and unapproved output can contain secrets)")
    else:
        typer.echo(f"reminder: never commit {' or '.join(private)}: they can contain secrets")


def _shown(path: Path | str) -> str:
    """A path as the user would type it: relative when it is under the current directory."""
    p = Path(path).resolve()
    try:
        return str(p.relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(p)


@app.command()
def build(config: str = ConfigOpt) -> None:
    """Discover, extract and generate the representation (unapproved staging output)."""
    from weft_tools.sdk import Weft

    cfg, base = _load(config)
    aw = Weft(config=cfg, base_dir=base)
    typer.echo(f"crawling {cfg.site.url} (max {cfg.crawl.max_pages} pages, {cfg.crawl.requests_per_second} req/s)")
    crawl = aw.discover()
    typer.echo(f"robots.txt: {crawl.robots_status}; fetched {len(crawl.pages)} page(s); skipped {len(crawl.skipped)}")
    if crawl.crawl_delay_capped:
        from weft_tools.discovery.crawler import MAX_CRAWL_DELAY

        typer.echo(f"note: robots.txt asked for Crawl-delay {crawl.crawl_delay_capped:g}s; capped at {MAX_CRAWL_DELAY:g}s")
    if crawl.robots_status == "unreachable":
        typer.echo("warning: robots.txt was unreachable, so the site is treated as disallowed (RFC 9309)", err=True)
    result = aw.generate()
    typer.echo(f"generated {result.page_count} page document(s) in {_shown(result.output_dir)}")
    for w in result.warnings:
        typer.echo(f"warning: {w['url']}: {w['warning']}", err=True)
    if result.excluded:
        typer.echo(f"excluded {len(result.excluded)} non-public page(s) by classification rules")
    typer.echo("next: weft-tools validate && weft-tools security scan")


@app.command()
def validate(config: str = ConfigOpt, as_json: bool = typer.Option(False, "--json", help="Print the full result as JSON.")) -> None:
    """Validate the generated representation (schemas, digests, references, unexpected files)."""
    from weft_tools.validation.validator import validate_output

    cfg, base = _load(config)
    report = validate_output(base / cfg.output.directory)
    if as_json:
        typer.echo(json.dumps(report.to_dict(), indent=2))
    else:
        for e in report.errors:
            typer.echo(f"error [{e.code}] {e.file or ''}: {e.message}", err=True)
        typer.echo(f"{'valid' if report.ok else 'INVALID'}: {len(report.files_checked)} file(s) checked, {len(report.errors)} error(s)")
    raise typer.Exit(0 if report.ok else 1)


@security_app.command("scan")
def security_scan(config: str = ConfigOpt) -> None:
    """Run deterministic security checks and evaluate the publishing gate."""
    from weft_tools.security.engine import run_security_scan
    from weft_tools.security.reporting import report_dir

    cfg, base = _load(config)
    report = run_security_scan(cfg, base)
    s = report.summary
    typer.echo("findings: " + ", ".join(f"{k}={v}" for k, v in s["by_severity"].items()) + f" (accepted={s['accepted']})")
    for f in report.findings:
        if f.severity.rank >= 2:
            where = f.location.url or f.location.file
            label = f.stage.value
            if f.stage.value == "source":
                label += ", in representation" if f.propagated_to_representation else ", not in representation"
            if f.accepted:
                label += ", accepted"
            typer.echo(f"  [{f.severity.value}] ({label}) {f.rule_id}: {f.evidence} @ {where} (fp {f.fingerprint})")
    typer.echo("not executed: " + ", ".join(n["check"] for n in report.coverage["not_executed"]))
    typer.echo(f"reports: {_shown(report_dir(cfg, base))}")
    if report.blocked:
        typer.echo("GATE: BLOCK - " + "; ".join(report.gate.reasons), err=True)
        raise typer.Exit(1)
    typer.echo("GATE: PASS (this is not proof that the site is secure)")


@app.command()
def publish(
    approved_by: str = typer.Option(..., "--approved-by", help="Who approves this snapshot for deployment."),
    config: str = ConfigOpt,
) -> None:
    """Re-validate, re-scan and, if the gate passes, write the approved snapshot."""
    from weft_tools.publishing.publisher import PublishBlocked
    from weft_tools.publishing.publisher import publish as do_publish

    cfg, base = _load(config)
    try:
        result = do_publish(cfg, base, approved_by=approved_by)
    except PublishBlocked as exc:
        typer.echo("publish blocked: " + "; ".join(exc.reasons), err=True)
        raise typer.Exit(1) from exc
    except RuntimeError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(f"approved {len(result.files)} file(s) into {_shown(result.public_dir)}")
    typer.echo(f"approval record: {_shown(result.approval_path)}")
    typer.echo("deploy by copying the .well-known/ directory of the snapshot to your web root")


@app.command()
def serve(
    config: str = ConfigOpt,
    host: str = typer.Option("127.0.0.1", help="Bind address. Exposing beyond localhost is your decision."),
    port: int = typer.Option(8765),
) -> None:
    """Serve the approved snapshot over HTTP (refuses unapproved or modified files)."""
    from weft_tools.publishing.publisher import ApprovalError, load_approved_files
    from weft_tools.publishing.server import make_server

    cfg, base = _load(config)
    try:
        files = load_approved_files(cfg, base)
    except ApprovalError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    server = make_server(files, host, port)
    typer.echo(f"serving {len(files)} approved file(s) at http://{host}:{port}/.well-known/weft.json (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


@app.command()
def schema(output: str = typer.Option("specification/schemas", help="Directory for JSON Schema files.")) -> None:
    """Export JSON Schemas for the representation documents."""
    from weft_tools.schemas.export import write_schemas

    for path in write_schemas(Path(output)):
        typer.echo(f"wrote {path}")


if __name__ == "__main__":
    app()
