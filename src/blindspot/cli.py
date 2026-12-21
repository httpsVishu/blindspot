"""Command line interface. Commands are added day by day following the build plan."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from .config import ConfigError, load_expected, load_manifest, load_rules
from .diff import diff_folders
from .expected import classify
from .sandbox import SandboxError

app = typer.Typer(add_completion=False, no_args_is_help=True)


@app.callback()
def main() -> None:
    """Blindspot shows the changes nobody declared. Evidence on these outputs, not proof."""


@app.command()
def diff(
    current: Annotated[Path, typer.Option("--current", help="Folder with the current outputs.")],
    candidate: Annotated[
        Path, typer.Option("--candidate", help="Folder with the candidate outputs.")
    ],
    expected: Annotated[
        Path | None, typer.Option("--expected", help="File with the declared changes.")
    ] = None,
    rules: Annotated[Path | None, typer.Option("--rules", help="Noise rules file.")] = None,
) -> None:
    """Compare two output folders. Reads compare settings from ./blindspot.yaml when present."""
    try:
        project_file = Path("blindspot.yaml")
        manifest = load_manifest(project_file) if project_file.exists() else None
        rules_file = load_rules(rules) if rules is not None else None
        expected_file = load_expected(expected) if expected is not None else None
        result = diff_folders(current, candidate, manifest=manifest, rules=rules_file)
        findings = classify(result.findings, expected_file).findings
    except (ConfigError, SandboxError) as exc:
        typer.echo(f"error {exc}", err=True)
        raise typer.Exit(2) from exc
    except Exception as exc:
        typer.echo(f"internal error {type(exc).__name__} {exc}", err=True)
        raise typer.Exit(2) from exc

    if rules is None:
        typer.echo("warning: noise not learned", err=True)

    # Interim output. The report module (Day 5) replaces this and adds verdicts.
    for f in findings:
        detail = ", ".join(f.columns or f.paths)
        line = f"{f.status} {f.artifact} {f.kind}"
        if detail:
            line += f" [{detail}]"
        if f.row_count:
            line += f" rows={f.row_count}"
        if f.line_count:
            line += f" lines={f.line_count}"
        if f.severity == "cosmetic":
            line += " (cosmetic)"
        if f.nearest_expectation is not None:
            near = f.nearest_expectation
            line += f" (entry {near.index} {near.reason})"
        typer.echo(line)
    typer.echo(f"{len(findings)} findings across {len(result.artifacts)} artifacts")
    typer.echo("evidence on these outputs, not proof")
    raise typer.Exit(1 if any(f.status != "EXPECTED" for f in findings) else 0)