"""Command line interface. Commands are added day by day following the build plan."""

from __future__ import annotations

import sys
from enum import Enum
from pathlib import Path
from typing import Annotated

import typer

from .config import ConfigError, load_expected, load_manifest, load_rules
from .diff import diff_folders
from .draft import draft_expected, render_expected_yaml
from .expected import classify
from .learn import learn_noise, render_learn_result, rules_to_yaml
from .report import build_report, render_report, save_full_diffs
from .sandbox import SandboxError

app = typer.Typer(add_completion=False, no_args_is_help=True)


class ReportFormat(str, Enum):
    term = "term"
    md = "md"
    json = "json"
    html = "html"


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
    fmt: Annotated[
        ReportFormat, typer.Option("--format", help="Report format.")
    ] = ReportFormat.term,
    out: Annotated[
        Path | None, typer.Option("--out", help="Write the report to this file.")
    ] = None,
    allow_cosmetic: Annotated[
        bool, typer.Option("--allow-cosmetic", help="Show cosmetic differences as notes.")
    ] = False,
) -> None:
    """Compare two output folders. Reads compare settings from ./blindspot.yaml when present."""
    try:
        project_file = Path("blindspot.yaml")
        manifest = load_manifest(project_file) if project_file.exists() else None
        rules_file = load_rules(rules) if rules is not None else None
        expected_file = load_expected(expected) if expected is not None else None
        result = diff_folders(current, candidate, manifest=manifest, rules=rules_file)
        match = classify(result.findings, expected_file)
        report = build_report(
            mode="diff",
            artifacts=result.artifacts,
            findings=match.findings,
            expected=expected_file,
            used=match.used,
            rules=rules_file,
            allow_cosmetic=allow_cosmetic,
        )
        save_full_diffs(report)
        text = render_report(report, fmt.value, color=out is None and sys.stdout.isatty())
        if out is not None:
            out.write_text(text, encoding="utf-8")
    except (ConfigError, SandboxError) as exc:
        typer.echo(f"error {exc}", err=True)
        raise typer.Exit(2) from exc
    except Exception as exc:
        typer.echo(f"internal error {type(exc).__name__} {exc}", err=True)
        raise typer.Exit(2) from exc

    if out is None:
        typer.echo(text.rstrip("\n"))
    else:
        typer.echo(f"report written to {out}", err=True)
    raise typer.Exit(0 if report.verdict in ("CLEAN", "EXPECTED_ONLY") else 1)


@app.command("learn-noise")
def learn_noise_command(
    current: Annotated[Path, typer.Option("--current", help="First snapshot of the current outputs.")],
    current2: Annotated[
        Path, typer.Option("--current2", help="Second snapshot taken back to back.")
    ],
    out: Annotated[
        Path, typer.Option("--out", help="Rules file to write.")
    ] = Path("blindspot.rules.yaml"),
) -> None:
    """Learn which differences between two CURRENT snapshots are noise."""
    try:
        project_file = Path("blindspot.yaml")
        manifest = load_manifest(project_file) if project_file.exists() else None
        result = learn_noise([current, current2], manifest)
        replaced = out.exists()
        out.write_text(rules_to_yaml(result.rules), encoding="utf-8")
        text = render_learn_result(result, out, replaced, snapshots=2)
    except (ConfigError, SandboxError) as exc:
        typer.echo(f"error {exc}", err=True)
        raise typer.Exit(2) from exc
    except Exception as exc:
        typer.echo(f"internal error {type(exc).__name__} {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(text)
    raise typer.Exit(1 if result.unstable else 0)

@app.command("expect")
def expect_command(
    current: Annotated[Path, typer.Option("--current", help="Folder with the current outputs.")],
    candidate: Annotated[
        Path, typer.Option("--candidate", help="Folder with the candidate outputs.")
    ],
    out: Annotated[Path, typer.Option("--out", help="Expected changes file to write.")],
    from_diff: Annotated[
        bool, typer.Option("--from-diff", help="Draft the file from the differences found.")
    ] = False,
    rules: Annotated[Path | None, typer.Option("--rules", help="Noise rules file.")] = None,
) -> None:
    """Draft an expected changes file. Delete the entries you do not expect."""
    try:
        if not from_diff:
            raise ConfigError("expect needs --from-diff, it is the only mode")
        project_file = Path("blindspot.yaml")
        manifest = load_manifest(project_file) if project_file.exists() else None
        rules_file = load_rules(rules) if rules is not None else None
        result = diff_folders(current, candidate, manifest=manifest, rules=rules_file)
        draft = draft_expected(result.findings)
        replaced = out.exists()
        out.write_text(render_expected_yaml(draft.expected), encoding="utf-8")
    except (ConfigError, SandboxError) as exc:
        typer.echo(f"error {exc}", err=True)
        raise typer.Exit(2) from exc
    except Exception as exc:
        typer.echo(f"internal error {type(exc).__name__} {exc}", err=True)
        raise typer.Exit(2) from exc

    count = len(draft.expected.expect)
    typer.echo(f"Drafted {count} entries for {len(result.findings)} findings")
    typer.echo(f"Wrote {out}" + (" and replaced the file that was there" if replaced else ""))
    if draft.skipped:
        typer.echo(f"Skipped {len(draft.skipped)} that cannot be declared")
        for f in draft.skipped:
            typer.echo(f"  {f.artifact} {f.kind} {f.status}")
    if rules is None:
        typer.echo("warning: noise not learned, noise may be in the draft", err=True)
    typer.echo("Review the file and delete the entries you do not expect")
