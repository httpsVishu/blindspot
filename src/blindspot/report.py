"""Verdicts and reports (terminal, Markdown, JSON). The HTML report arrives on Days 8 and 9."""

from __future__ import annotations

import io
from collections import Counter
from collections.abc import Collection, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from jinja2 import Environment, FileSystemLoader
from rich.console import Console
from rich.text import Text

from . import __version__
from .compare.findings import Example, Finding
from .config import ArtifactRules, ConfigError, ExpectedFile, RulesFile
from .globs import glob_match

FOOTER = "evidence on these outputs, not proof"
Verdict = Literal["CLEAN", "EXPECTED_ONLY", "ATTENTION", "PASS", "FAIL"]
Mode = Literal["diff", "verify"]
ReportFormatName = Literal["term", "md", "json", "html"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Summary(_Model):
    artifacts: int
    clean: int
    expected: int
    unexpected: int
    unknown: int
    unused_expectations: int
    notes: int = 0


CaseStatus = Literal["MATCH", "MISMATCH", "OLD_UNSTABLE", "NEW_TIMEOUT", "ERROR"]


class CaseResult(_Model):
    id: str
    name: str | None = None
    status: CaseStatus
    detail: str | None = None


class Report(_Model):
    blindspot_version: str
    run_id: str
    mode: Mode
    verdict: Verdict
    summary: Summary
    findings: list[Finding]
    change: str | None = None
    allow_cosmetic: bool = False
    warnings: list[str] = Field(default_factory=list)
    noise_rules: dict[str, ArtifactRules] = Field(default_factory=dict)
    cases: list[CaseResult] = Field(default_factory=list)


# ---------------------------------------------------------------------- verdicts


def is_note(finding: Finding, allow_cosmetic: bool) -> bool:
    """With --allow-cosmetic an unexpected cosmetic finding becomes a note."""
    return allow_cosmetic and finding.severity == "cosmetic" and finding.status == "UNEXPECTED"


def compute_verdict(findings: Sequence[Finding], allow_cosmetic: bool = False) -> Verdict:
    live = [f for f in findings if not is_note(f, allow_cosmetic)]
    if not live:
        return "CLEAN"
    if all(f.status == "EXPECTED" for f in live):
        return "EXPECTED_ONLY"
    return "ATTENTION"


def unused_findings(expected: ExpectedFile | None, used: Collection[int]) -> list[Finding]:
    """One finding for every declared change that did not appear."""
    if expected is None:
        return []
    return [
        Finding(
            artifact=entry.artifact,
            kind=entry.kind,
            status="UNUSED_EXPECTATION",
            columns=list(entry.columns or []),
            paths=list(entry.paths or []),
            note=f"expectation {index} matched nothing, the declared change did not appear",
        )
        for index, entry in enumerate(expected.expect)
        if index not in used
    ]


def _applied_rules(rules: RulesFile | None, artifacts: Sequence[str]) -> dict[str, ArtifactRules]:
    if rules is None:
        return {}
    applied: dict[str, ArtifactRules] = {}
    for artifact in artifacts:
        if artifact in rules.artifacts:
            key: str | None = artifact
        else:
            key = next((p for p in rules.artifacts if glob_match(p, artifact)), None)
        if key is not None:
            applied[key] = rules.artifacts[key]
    return applied


def _artifact_key(f: Finding) -> str:
    return f"{f.case}/{f.artifact}" if f.case else f.artifact


def _final_verdict(
    mode: str,
    expected: ExpectedFile | None,
    findings: Sequence[Finding],
    allow_cosmetic: bool,
    cases: Sequence[CaseResult],
) -> Verdict:
    verdict = compute_verdict(findings, allow_cosmetic)
    if mode != "verify":
        return verdict
    broken = any(c.status in ("NEW_TIMEOUT", "ERROR") for c in cases)
    if expected is None:
        return "FAIL" if verdict != "CLEAN" or broken else "PASS"
    return "ATTENTION" if broken else verdict


_CASE_ORDER = ("MATCH", "MISMATCH", "OLD_UNSTABLE", "NEW_TIMEOUT", "ERROR")
_CASE_TONE = {
    "MATCH": "ok", "MISMATCH": "bad", "OLD_UNSTABLE": "warn", "NEW_TIMEOUT": "bad", "ERROR": "bad",
}
_CASE_STYLE = {"ok": "green", "bad": "red", "warn": "yellow"}


def _case_counts(cases: Sequence[CaseResult]) -> str:
    counts: Counter[str] = Counter(c.status for c in cases)
    parts = ", ".join(f"{counts[s]} {s}" for s in _CASE_ORDER if counts[s])
    return f"{len(cases)} cases, {parts}"


def _case_line(c: CaseResult) -> str:
    return c.id + (f" {c.name}" if c.name else "") + (f" {c.detail}" if c.detail else "")


def build_report(
    *,
    mode: Mode = "diff",
    artifacts: Sequence[str],
    findings: Sequence[Finding],
    expected: ExpectedFile | None = None,
    used: Collection[int] = (),
    rules: RulesFile | None = None,
    allow_cosmetic: bool = False,
    now: datetime | None = None,
    cases: Sequence[CaseResult] = (),
    artifact_names: Sequence[str] | None = None,
) -> Report:
    unused = unused_findings(expected, used)
    notes = [f for f in findings if is_note(f, allow_cosmetic)]
    expected_items = [f for f in findings if f.status == "EXPECTED"]
    attention = [f for f in findings if f not in notes and f.status != "EXPECTED"] + unused
    ordered = attention + expected_items + notes

    touched = {_artifact_key(f) for f in findings}
    summary = Summary(
        artifacts=len(artifacts),
        clean=sum(1 for a in artifacts if a not in touched),
        expected=len(expected_items),
        unexpected=sum(1 for f in attention if f.status == "UNEXPECTED"),
        unknown=sum(1 for f in attention if f.status == "UNKNOWN"),
        unused_expectations=len(unused),
        notes=len(notes),
    )
    stamp = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H-%M-%SZ")
    return Report(
        blindspot_version=__version__,
        run_id=stamp,
        mode=mode,
        verdict=_final_verdict(mode, expected, ordered, allow_cosmetic, cases),
        summary=summary,
        findings=ordered,
        change=expected.change if expected is not None else None,
        allow_cosmetic=allow_cosmetic,
        warnings=["noise not learned"] if rules is None else [],
        noise_rules=_applied_rules(rules, artifact_names if artifact_names is not None else artifacts),
        cases=list(cases),
    )


def diff_path(run_id: str, artifact: str, case: str | None = None) -> str:
    folder = f"{case}/" if case else ""
    return f".blindspot/runs/{run_id}/{folder}{artifact}.diff"


def save_full_diffs(report: Report, root: Path = Path(".blindspot")) -> list[Path]:
    """Write the full text diffs to .blindspot/runs/<run_id>/."""
    written: list[Path] = []
    for finding in report.findings:
        if finding.full_diff is None:
            continue
        path = root / "runs" / report.run_id / (finding.case or "") / f"{finding.artifact}.diff"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(finding.full_diff + "\n", encoding="utf-8")
        written.append(path)
    return written


# --------------------------------------------------------------------- rendering


def _partition(report: Report) -> tuple[list[Finding], list[Finding], list[Finding]]:
    notes = [f for f in report.findings if is_note(f, report.allow_cosmetic)]
    expected = [f for f in report.findings if f.status == "EXPECTED"]
    attention = [f for f in report.findings if f not in notes and f not in expected]
    return attention, expected, notes


def _clean(value: str) -> str:
    return value.replace("\r", "\\r").replace("\n", "\\n")


def _title(f: Finding) -> str:
    detail = ", ".join(f.columns or f.paths)
    title = f"{f.artifact} {f.kind}"
    if detail:
        title += f" [{detail}]"
    if f.severity == "cosmetic":
        title += " (cosmetic)"
    if f.case:
        title += f" (case {f.case})"
    return title


def _extent(f: Finding) -> str:
    parts = []
    if f.row_count:
        parts.append(f"{f.row_count} rows")
    if f.line_count:
        parts.append(f"{f.line_count} lines")
    return " " + ", ".join(parts) if parts else ""


def _example(ex: Example) -> str:
    head = " ".join(part for part in (ex.key, ex.column) if part)
    if ex.current is not None and ex.candidate is not None:
        body = f"{_clean(ex.current)} -> {_clean(ex.candidate)}"
    elif ex.current is not None:
        body = f"only in current {_clean(ex.current)}"
    elif ex.candidate is not None:
        body = f"only in candidate {_clean(ex.candidate)}"
    else:
        body = ""
    return f"{head} {body}".strip()


def _details(f: Finding, run_id: str) -> list[tuple[bool, str]]:
    """Detail lines for one finding. The flag marks lines that carry raw data."""
    lines: list[tuple[bool, str]] = []
    if f.case:
        lines.append((False, f"case {f.case}"))
    if f.note:
        lines.append((False, f.note))
    stats = []
    if f.row_count:
        stats.append(f"{f.row_count} rows")
    if f.line_count:
        stats.append(f"{f.line_count} lines")
    if f.max_abs_diff is not None:
        stats.append(f"max abs diff {f.max_abs_diff:g}")
    if stats:
        lines.append((False, ", ".join(stats)))
    if f.row_keys:
        shown = f.row_keys[:5]
        more = len(f.row_keys) - len(shown)
        keys = ", ".join(_clean(k) for k in shown)
        lines.append((False, f"row keys {keys}" + (f" and {more} more" if more else "")))
    lines.extend((True, _example(ex)) for ex in f.examples)
    if f.full_diff is not None:
        lines.append((False, f"full diff in {diff_path(run_id, f.artifact, f.case)}"))
    if f.nearest_expectation is not None:
        near = f.nearest_expectation
        lines.append((False, f"nearest expectation {near.index} {near.reason}"))
    return lines


def _counts(s: Summary) -> str:
    text = (
        f"{s.expected} expected, {s.unexpected} unexpected, {s.unknown} unknown, "
        f"{s.unused_expectations} unused expectations, {s.clean} of {s.artifacts} artifacts clean"
    )
    return text + (f", {s.notes} cosmetic notes" if s.notes else "")


def _rule_text(rule: ArtifactRules) -> str:
    text = (
        f"masks {', '.join(rule.masks) or 'none'}, order {rule.order}, "
        f"volatile columns {', '.join(rule.volatile_columns) or 'none'}"
    )
    if rule.float_tol is not None:
        text += f", float tolerance abs {rule.float_tol.abs_:g} rel {rule.float_tol.rel:g}"
    return text


def _covered_by(f: Finding) -> str:
    return f" covered by entry {f.nearest_expectation.index}" if f.nearest_expectation else ""


_STYLE = {
    "ATTENTION": "bold red",
    "FAIL": "bold red",
    "CLEAN": "bold green",
    "EXPECTED_ONLY": "bold green",
    "PASS": "bold green",
    "UNEXPECTED": "red",
    "UNKNOWN": "yellow",
    "UNUSED_EXPECTATION": "yellow",
    "EXPECTED": "green",
}


def render_term(report: Report, *, color: bool = False) -> str:
    buffer = io.StringIO()
    console = Console(
        file=buffer,
        force_terminal=color,
        color_system="standard" if color else None,
        no_color=not color,
        width=120,
        highlight=False,
    )

    def emit(*parts: str | tuple[str, str]) -> None:
        text = Text()
        for part in parts:
            if isinstance(part, tuple):
                text.append(part[0], style=part[1])
            else:
                text.append(part)
        console.print(text, soft_wrap=True)

    attention, expected, notes = _partition(report)
    emit(("Verdict ", "bold"), (report.verdict, _STYLE[report.verdict]))
    emit(_counts(report.summary))
    if report.change:
        emit(f"Change declared {report.change}")
    emit("")

    if attention:
        emit(("ATTENTION", "bold red"))
        for f in attention:
            emit("  ", (f.status, _STYLE[f.status]), f" {_title(f)}")
            for _raw, line in _details(f, report.run_id):
                emit(f"    {line}")
        emit("")
    if expected:
        emit(("EXPECTED", "bold green"), f" {len(expected)} collapsed")
        for f in expected:
            emit(f"  {_title(f)}{_extent(f)}{_covered_by(f)}")
        emit("")
    if notes:
        emit(("NOTES", "bold"), " cosmetic differences allowed by --allow-cosmetic")
        for f in notes:
            emit(f"  {_title(f)}" + (f" {f.note}" if f.note else ""))
        emit("")

    if report.cases:
        emit(("CASES", "bold"), f" {_case_counts(report.cases)}")
        for c in report.cases:
            emit("  ", (c.status, _CASE_STYLE[_CASE_TONE[c.status]]), f" {_case_line(c)}")
        emit("")

    emit(("NOISE", "bold"))
    for warning in report.warnings:
        emit("  ", ("warning ", "yellow"), warning)
    for pattern, rule in report.noise_rules.items():
        emit(f"  {pattern} {_rule_text(rule)}")
    if not report.warnings and not report.noise_rules:
        emit("  no noise rules applied")
    emit("")
    emit(FOOTER)
    return buffer.getvalue()


def _code(value: str) -> str:
    return "`" + value.replace("`", "'") + "`"


def render_md(report: Report) -> str:
    attention, expected, notes = _partition(report)
    out = ["# Blindspot report", "", f"**Verdict {report.verdict}**", "", _counts(report.summary)]
    out += ["", f"Run {_code(report.run_id)}"]
    if report.change:
        out += ["", f"Change declared {report.change}"]

    if attention:
        out += ["", "## Attention"]
        for f in attention:
            out += ["", f"### {f.status} {_code(f.artifact)} {f.kind}" + _md_detail(f)]
            for raw, line in _details(f, report.run_id):
                out.append(f"- {_code(line) if raw else line}")
    if expected:
        out += ["", "## Expected", "", f"<details><summary>{len(expected)} expected findings</summary>", ""]
        for f in expected:
            out.append(f"- {_code(f.artifact)} {f.kind}{_md_detail(f)}{_extent(f)}{_covered_by(f)}")
        out += ["", "</details>"]
    if notes:
        out += ["", "## Notes", "", "Cosmetic differences allowed by `--allow-cosmetic`.", ""]
        out += [f"- {_code(f.artifact)} {f.kind}" + (f" {f.note}" if f.note else "") for f in notes]

    if report.cases:
        out += ["", "## Cases", "", _case_counts(report.cases), ""]
        out += [f"- {c.status} {_code(c.id)}" + _case_line(c)[len(c.id):] for c in report.cases]

    out += ["", "## Noise", ""]
    out += [f"- warning {w}" for w in report.warnings]
    out += [f"- {_code(p)} {_rule_text(r)}" for p, r in report.noise_rules.items()]
    if not report.warnings and not report.noise_rules:
        out.append("- no noise rules applied")
    out += ["", "---", "", f"*{FOOTER}*", ""]
    return "\n".join(out)


def _md_detail(f: Finding) -> str:
    detail = ", ".join(f.columns or f.paths)
    text = f" [{detail}]" if detail else ""
    text += " (cosmetic)" if f.severity == "cosmetic" else ""
    return text + (f" (case {f.case})" if f.case else "")


def render_json(report: Report) -> str:
    return report.model_dump_json(indent=2) + "\n"


def render_report(report: Report, fmt: ReportFormatName, *, color: bool = False) -> str:
    if fmt == "md":
        return render_md(report)
    if fmt == "html":
        return render_html(report)
    if fmt == "json":
        return render_json(report)
    return render_term(report, color=color)

# ------------------------------------------------------------------------- html

_TEMPLATES = Path(__file__).parent / "templates"
_TONE = {
    "CLEAN": "ok", "EXPECTED_ONLY": "ok", "PASS": "ok", "ATTENTION": "bad", "FAIL": "bad",
}


def _card(f: Finding, run_id: str) -> dict[str, object]:
    return {
        "status": f.status,
        "tone": {"UNEXPECTED": "bad", "UNKNOWN": "warn", "UNUSED_EXPECTATION": "warn"}.get(
            f.status, "ok"
        ),
        "artifact": f.artifact,
        "kind": f.kind,
        "detail": ", ".join(f.columns or f.paths),
        "cosmetic": f.severity == "cosmetic",
        "extent": _extent(f).strip(),
        "covered": _covered_by(f).strip(),
        "lines": [{"raw": raw, "text": text} for raw, text in _details(f, run_id)],
    }


def render_html(report: Report) -> str:
    """One self-contained page. No scripts and no network requests."""
    env = Environment(
        loader=FileSystemLoader(_TEMPLATES), autoescape=True, trim_blocks=True, lstrip_blocks=True
    )
    attention, expected, notes = _partition(report)
    s = report.summary

    def tile(label: str, value: int | str, tone: str) -> dict[str, object]:
        return {"label": label, "value": value, "tone": tone}

    tiles = [
        tile("expected", s.expected, "ok" if s.expected else "none"),
        tile("unexpected", s.unexpected, "bad" if s.unexpected else "none"),
        tile("unknown", s.unknown, "warn" if s.unknown else "none"),
        tile("unused expectations", s.unused_expectations, "warn" if s.unused_expectations else "none"),
        tile("clean artifacts", f"{s.clean} of {s.artifacts}", "none"),
    ]
    if s.notes:
        tiles.append(tile("cosmetic notes", s.notes, "none"))
    return env.get_template("report.html").render(
        report=report,
        tone=_TONE[report.verdict],
        tiles=tiles,
        attention=[_card(f, report.run_id) for f in attention],
        expected=[_card(f, report.run_id) for f in expected],
        notes=[_card(f, report.run_id) for f in notes],
        rules=[(pattern, _rule_text(rule)) for pattern, rule in report.noise_rules.items()],
        footer=FOOTER,
        cases=[
            {"status": c.status, "tone": _CASE_TONE[c.status], "id": c.id, "name": c.name, "detail": c.detail}
            for c in report.cases
        ],
        case_counts=_case_counts(report.cases) if report.cases else "",
    )


# ------------------------------------------------------------------ stored results


def save_result(report: Report, root: Path = Path(".blindspot")) -> Path:
    """Keep the result JSON of a run so that blindspot report can render it again."""
    path = root / "runs" / report.run_id / "result.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_json(report), encoding="utf-8")
    return path


def load_latest_result(root: Path = Path(".blindspot")) -> Report:
    found = sorted((root / "runs").glob("*/result.json")) if (root / "runs").is_dir() else []
    if not found:
        raise ConfigError("no earlier run found in .blindspot/runs, run diff or verify first")
    return Report.model_validate_json(found[-1].read_text(encoding="utf-8"))
