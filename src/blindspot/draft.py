"""Draft helper behind blindspot expect --from-diff (section 14).

Writes one entry per finding with the tightest bounds that cover it. The author deletes the
entries that should not be expected.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field

from .compare.findings import Finding
from .config import Expectation, ExpectedFile

MAX_WHERE_VALUES = 8  # a longer list stops being readable, so that column is left out
CHANGE_PLACEHOLDER = "Drafted from a diff, describe the change here"
HEADER = (
    "# Drafted by blindspot expect --from-diff.\n"
    "# Every difference found is listed as an expected change. Delete the entries you do not expect.\n"
    "# Each entry uses the tightest bounds that cover what was seen. Loosen them if the change is wider.\n"
)
_TEXT_KINDS = ("text_lines", "whitespace_only", "order_only")


@dataclass
class Draft:
    expected: ExpectedFile
    skipped: list[Finding] = field(default_factory=list)  # findings that cannot be declared


def _where(finding: Finding) -> dict[str, list[str]] | None:
    """Observed values of the key columns. Extra rows have no current row, so use the candidate."""
    rows = finding.candidate_rows if finding.kind == "extra_rows" else finding.current_rows
    if not finding.key_columns or not rows:
        return None
    where: dict[str, list[str]] = {}
    for column in finding.key_columns:
        values = sorted({row[column] for row in rows})
        if len(values) <= MAX_WHERE_VALUES:
            where[column] = values
    return where or None


def _entry(f: Finding) -> Expectation | None:
    if f.status == "UNKNOWN":
        return None
    if f.kind in _TEXT_KINDS:
        return Expectation(artifact=f.artifact, kind="text_lines", max_lines=f.line_count)
    if f.kind == "changed_cells":
        return Expectation(
            artifact=f.artifact,
            kind="changed_cells",
            columns=list(f.columns),
            where=_where(f),
            max_rows=f.row_count,
        )
    if f.kind == "missing_rows":
        return Expectation(
            artifact=f.artifact, kind="missing_rows", where=_where(f), max_rows=f.row_count
        )
    if f.kind == "extra_rows":
        return Expectation(
            artifact=f.artifact, kind="extra_rows", where=_where(f), max_rows=f.row_count
        )
    if f.kind == "changed_values":
        return Expectation(artifact=f.artifact, kind="changed_values", paths=list(f.paths))
    if f.kind == "missing_file":
        return Expectation(artifact=f.artifact, kind="missing_file")
    if f.kind == "extra_file":
        return Expectation(artifact=f.artifact, kind="extra_file")
    if f.kind == "schema":
        return Expectation(artifact=f.artifact, kind="schema", columns=list(f.columns) or None)
    return None


def draft_expected(findings: Sequence[Finding]) -> Draft:
    entries: list[Expectation] = []
    skipped: list[Finding] = []
    for finding in findings:
        entry = _entry(finding)
        if entry is None:
            skipped.append(finding)
        else:
            entries.append(entry)
    return Draft(ExpectedFile(change=CHANGE_PLACEHOLDER, expect=entries), skipped)


def _flow(value: object) -> str:
    """JSON is valid YAML flow syntax and keeps every string quoted, so dates stay strings."""
    return json.dumps(value, ensure_ascii=False)


def render_expected_yaml(expected: ExpectedFile) -> str:
    lines = [HEADER.rstrip("\n"), "version: 1", f"change: {_flow(expected.change)}"]
    if not expected.expect:
        return "\n".join([*lines, "expect: []", ""])
    lines.append("expect:")
    for index, entry in enumerate(expected.expect):
        if index:
            lines.append("")
        lines.append(f"  - artifact: {_flow(entry.artifact)}")
        lines.append(f"    kind: {entry.kind}")
        if entry.columns:
            lines.append(f"    columns: {_flow(entry.columns)}")
        if entry.paths:
            lines.append(f"    paths: {_flow(entry.paths)}")
        if entry.where:
            lines.append(f"    where: {_flow(entry.where)}")
        if entry.max_rows is not None:
            lines.append(f"    max_rows: {entry.max_rows}")
        if entry.max_lines is not None:
            lines.append(f"    max_lines: {entry.max_lines}")
    return "\n".join([*lines, ""])