"""Matcher for expected.yaml. Marks each finding EXPECTED or UNEXPECTED.

The models and the loader (load_expected) live in config.py.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from .compare.findings import Finding, NearestExpectation
from .config import Expectation, ExpectedFile
from .globs import glob_match

_MATCHED = 5  # artifact, kind, columns, paths and where all pass


@dataclass
class MatchResult:
    findings: list[Finding]
    used: set[int] = field(default_factory=set)  # indexes of expectations that matched a finding


def _rows_of(finding: Finding) -> list[dict[str, str]]:
    # where is matched on the CURRENT row. Extra rows have none, so the candidate row is used.
    return finding.current_rows or finding.candidate_rows


_TEXT_KINDS = ('text_lines', 'whitespace_only', 'order_only')


def _kind_matches(entry_kind: str, finding_kind: str) -> bool:
    return entry_kind == finding_kind or (
        entry_kind == 'text_lines' and finding_kind in _TEXT_KINDS
    )


def _check(entry: Expectation, finding: Finding) -> tuple[int, str | None]:
    """Return how many stages passed and the reason for the first failure."""
    if not glob_match(entry.artifact, finding.artifact):
        return 0, "artifact not covered"
    if not _kind_matches(entry.kind, finding.kind):
        return 1, f"kind {finding.kind} not allowed, entry expects {entry.kind}"
    if entry.columns is not None:
        unlisted = [c for c in finding.columns if c not in entry.columns]
        if unlisted:
            return 2, f"column not listed ({', '.join(unlisted)})"
    if entry.paths is not None:
        unlisted = [p for p in finding.paths if p not in entry.paths]
        if unlisted:
            return 3, f"path not listed ({', '.join(unlisted)})"
    if entry.where is not None:
        rows = _rows_of(finding)
        if not rows:
            return 4, "where filter needs row data"
        for column, allowed in entry.where.items():
            outside = sum(1 for row in rows if row.get(column) not in allowed)
            if outside:
                return 4, f"{outside} row(s) outside where filter on {column}"
    return _MATCHED, None


def _cap_failure(entry: Expectation, group: Sequence[Finding]) -> str | None:
    """Check the caps over every finding one entry claims for one artifact."""
    if entry.max_rows is not None:
        merged: Counter[str] = Counter()
        unkeyed = 0
        for finding in group:
            if finding.row_keys:
                for key, count in Counter(finding.row_keys).items():
                    merged[key] = max(merged[key], count)
            else:
                unkeyed += finding.row_count
        rows = sum(merged.values()) + unkeyed
        if rows > entry.max_rows:
            return f"{rows} rows is above the cap of {entry.max_rows}"
    if entry.max_lines is not None:
        lines = sum(finding.line_count for finding in group)
        if lines > entry.max_lines:
            return f"{lines} lines is above the cap of {entry.max_lines}"
    return None


def classify(findings: Sequence[Finding], expected: ExpectedFile | None) -> MatchResult:
    """Set status and nearest_expectation on copies of the findings.

    UNKNOWN findings are left alone. A finding is claimed by the first entry that passes
    every check, and caps are then applied to all findings an entry claims per artifact.
    """
    result = MatchResult(findings=list(findings))
    entries = expected.expect if expected is not None else []
    if not entries:
        return result

    claims: dict[tuple[int, str], list[int]] = {}
    for i, finding in enumerate(findings):
        if finding.status == "UNKNOWN":
            continue
        result.findings[i] = finding.model_copy(
            update={"status": "UNEXPECTED", "nearest_expectation": None}
        )
        claimed: int | None = None
        best: tuple[int, int, str] | None = None
        for j, entry in enumerate(entries):
            passed, reason = _check(entry, finding)
            if passed == _MATCHED:
                claimed = j
                break
            if passed >= 1 and (best is None or passed > best[0]):
                best = (passed, j, reason or "")
        if claimed is not None:
            claims.setdefault((claimed, finding.artifact), []).append(i)
            result.used.add(claimed)
        elif best is not None:
            result.findings[i] = result.findings[i].model_copy(
                update={"nearest_expectation": NearestExpectation(index=best[1], reason=best[2])}
            )

    for (j, _artifact), indexes in claims.items():
        failure = _cap_failure(entries[j], [findings[i] for i in indexes])
        for i in indexes:
            update: dict[str, object]
            if failure is None:
                update = {
                    "status": "EXPECTED",
                    "nearest_expectation": NearestExpectation(index=j, reason="covered"),
                }
            else:
                update = {"nearest_expectation": NearestExpectation(index=j, reason=failure)}
            result.findings[i] = result.findings[i].model_copy(update=update)
    return result