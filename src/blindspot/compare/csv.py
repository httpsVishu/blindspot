"""CSV and TSV comparator."""

from __future__ import annotations

import csv
import io
import math
from collections import Counter
from collections.abc import Sequence

from ..config import ArtifactRules, ConfigError, FloatTol
from .findings import Example, Finding
from .text import prepare_text

MAX_EXAMPLES = 5
Row = dict[str, str]
Key = tuple[str, ...]


class _Unparseable(Exception):
    pass


def _parse(text: str, delimiter: str, header: bool) -> tuple[list[str], list[list[str]]]:
    try:
        rows = [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter) if r]
    except csv.Error as exc:
        raise _Unparseable(str(exc)) from exc
    if header:
        if not rows:
            raise _Unparseable("no header row")
        names = [c.strip(" ") for c in rows[0]]
        body = rows[1:]
    else:
        names = [f"col{i + 1}" for i in range(len(rows[0]) if rows else 0)]
        body = rows
    if len(set(names)) != len(names):
        raise _Unparseable("duplicate column names")
    for number, row in enumerate(body, start=1):
        if len(row) != len(names):
            raise _Unparseable(f"data row {number} has {len(row)} cells, expected {len(names)}")
    return names, [[c.strip(" ") for c in row] for row in body]


def _as_float(cell: str) -> float | None:
    if not cell or "_" in cell:
        return None
    try:
        return float(cell)
    except ValueError:
        return None


def _cells_equal(a: str, b: str, tol: FloatTol) -> bool:
    if a == b:
        return True
    fa, fb = _as_float(a), _as_float(b)
    if fa is None or fb is None:
        return False
    if math.isnan(fa) and math.isnan(fb):
        return True
    return math.isclose(fa, fb, rel_tol=tol.rel, abs_tol=tol.abs_)


def _abs_diff(a: str, b: str) -> float | None:
    fa, fb = _as_float(a), _as_float(b)
    if fa is None or fb is None:
        return None
    diff = abs(fa - fb)
    return diff if math.isfinite(diff) else None


def detect_key(rows: Sequence[Sequence[str]], n_columns: int) -> list[int] | None:
    """Smallest group of leading columns (1 to 3) that is unique in current."""
    for size in (1, 2, 3):
        if size > n_columns:
            break
        seen = {tuple(row[:size]) for row in rows}
        if len(seen) == len(rows):
            return list(range(size))
    return None


def _resolve_key(
    key: str | list[str], names: list[str], raw: list[list[str]], artifact: str
) -> list[str] | None:
    if isinstance(key, str):
        idx = detect_key(raw, len(names))
        return None if idx is None else [names[i] for i in idx]
    absent = [c for c in key if c not in names]
    if absent:
        raise ConfigError(f"{artifact} declared key column(s) not in current header {absent}")
    positions = [names.index(c) for c in key]
    if len({tuple(r[p] for p in positions) for r in raw}) != len(raw):
        raise ConfigError(f"{artifact} declared key {key} is not unique in current")
    return list(key)


def _tolerance(config_tol: FloatTol | None, rules: ArtifactRules | None) -> FloatTol:
    if rules is not None and rules.float_tol is not None:
        return rules.float_tol
    return config_tol or FloatTol()


def _row_text(row: Row) -> str:
    return ", ".join(f"{k}={v}" for k, v in row.items())


def _rows_finding(artifact: str, kind: str, items: list[tuple[Key, Row]]) -> Finding:
    is_missing = kind == "missing_rows"
    examples = [
        Example(
            key="|".join(k),
            current=_row_text(r) if is_missing else None,
            candidate=None if is_missing else _row_text(r),
        )
        for k, r in items[:MAX_EXAMPLES]
    ]
    rows = [r for _, r in items]
    return Finding(
        artifact=artifact,
        kind=kind,
        row_count=len(items),
        row_keys=["|".join(k) for k, _ in items],
        examples=examples,
        current_rows=rows if is_missing else [],
        candidate_rows=[] if is_missing else rows,
    )


def _keyed(
    artifact: str,
    key_cols: list[str],
    cols: list[str],
    tol: FloatTol,
    cur_rows: list[Row],
    new_rows: list[Row],
) -> list[Finding]:
    cur_by = {tuple(r[c] for c in key_cols): r for r in cur_rows}
    new_by: dict[Key, Row] = {}
    repeated: list[tuple[Key, Row]] = []
    for row in new_rows:
        k = tuple(row[c] for c in key_cols)
        if k in new_by:
            repeated.append((k, row))
        else:
            new_by[k] = row
    missing = [(k, r) for k, r in cur_by.items() if k not in new_by]
    extra = [(k, r) for k, r in new_by.items() if k not in cur_by] + repeated

    changes: dict[str, list[tuple[Key, Row, Row]]] = {c: [] for c in cols}
    for k, cur in cur_by.items():
        new = new_by.get(k)
        if new is None:
            continue
        for c in cols:
            if not _cells_equal(cur[c], new[c], tol):
                changes[c].append((k, cur, new))

    findings: list[Finding] = []
    for c, items in changes.items():
        if not items:
            continue
        diffs = [d for _, cur, new in items if (d := _abs_diff(cur[c], new[c])) is not None]
        findings.append(
            Finding(
                artifact=artifact,
                kind="changed_cells",
                columns=[c],
                row_count=len(items),
                row_keys=["|".join(k) for k, _, _ in items],
                max_abs_diff=max(diffs) if diffs else None,
                examples=[
                    Example(key="|".join(k), column=c, current=cur[c], candidate=new[c])
                    for k, cur, new in items[:MAX_EXAMPLES]
                ],
                current_rows=[cur for _, cur, _ in items],
                candidate_rows=[new for _, _, new in items],
            )
        )
    if missing:
        findings.append(_rows_finding(artifact, "missing_rows", missing))
    if extra:
        findings.append(_rows_finding(artifact, "extra_rows", extra))
    return findings


def _multiset(
    artifact: str, cols: list[str], cur_rows: list[Row], new_rows: list[Row]
) -> list[Finding]:
    def sig(row: Row) -> Key:
        return tuple(row[c] for c in cols)

    cur_by: dict[Key, list[Row]] = {}
    for row in cur_rows:
        cur_by.setdefault(sig(row), []).append(row)
    new_by: dict[Key, list[Row]] = {}
    for row in new_rows:
        new_by.setdefault(sig(row), []).append(row)
    gone = Counter({k: len(v) for k, v in cur_by.items()}) - Counter(
        {k: len(v) for k, v in new_by.items()}
    )
    added = Counter({k: len(v) for k, v in new_by.items()}) - Counter(
        {k: len(v) for k, v in cur_by.items()}
    )
    missing = [(k, r) for k, n in gone.items() for r in cur_by[k][:n]]
    extra = [(k, r) for k, n in added.items() for r in new_by[k][:n]]
    findings: list[Finding] = []
    if missing:
        findings.append(_rows_finding(artifact, "missing_rows", missing))
    if extra:
        findings.append(_rows_finding(artifact, "extra_rows", extra))
    return findings


def compare_csv(
    current: bytes,
    candidate: bytes,
    *,
    artifact: str,
    delimiter: str = ",",
    header: bool = True,
    key: str | list[str] = "auto",
    float_tol: FloatTol | None = None,
    rules: ArtifactRules | None = None,
) -> list[Finding]:
    cur_text = prepare_text(current, rules)
    new_text = prepare_text(candidate, rules)
    if cur_text == new_text:
        return []

    try:
        cur_names, cur_raw = _parse(cur_text, delimiter, header)
    except _Unparseable as exc:
        return [_unparseable(artifact, "current", exc)]
    try:
        new_names, new_raw = _parse(new_text, delimiter, header)
    except _Unparseable as exc:
        return [_unparseable(artifact, "candidate", exc)]

    tol = _tolerance(float_tol, rules)
    volatile = set(rules.volatile_columns) if rules is not None else set()
    cur_set, new_set = set(cur_names), set(new_names)
    missing_cols = [n for n in cur_names if n not in new_set]
    extra_cols = [n for n in new_names if n not in cur_set]

    findings: list[Finding] = []
    schema: Finding | None = None
    if missing_cols or extra_cols:
        schema = Finding(
            artifact=artifact,
            kind="schema",
            columns=missing_cols + extra_cols,
            note=f"missing in candidate {missing_cols}, extra in candidate {extra_cols}",
        )
        findings.append(schema)
    elif cur_names != new_names:
        findings.append(
            Finding(
                artifact=artifact,
                kind="schema",
                severity="cosmetic",
                note="same columns, different order",
            )
        )

    key_cols = _resolve_key(key, cur_names, cur_raw, artifact)
    if key_cols is not None and any(c not in new_set for c in key_cols):
        if schema is not None:
            schema.note = (schema.note or "") + "; rows not compared, a key column is missing"
        return findings

    cols = [c for c in cur_names if c in new_set and c not in volatile]
    cur_rows = [dict(zip(cur_names, r, strict=True)) for r in cur_raw]
    new_rows = [dict(zip(new_names, r, strict=True)) for r in new_raw]
    if key_cols is None:
        return findings + _multiset(artifact, cols, cur_rows, new_rows)
    return findings + _keyed(artifact, key_cols, cols, tol, cur_rows, new_rows)


def _unparseable(artifact: str, side: str, exc: Exception) -> Finding:
    return Finding(
        artifact=artifact,
        kind="unparseable",
        status="UNKNOWN",
        note=f"{side} file cannot be parsed as a table ({exc})",
    )