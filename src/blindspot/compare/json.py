"""JSON and JSONL comparator."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from typing import Any

from ..config import ArtifactRules, FloatTol
from .findings import Example, Finding
from .text import prepare_text

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$")
_ABSENT = object()
_SHOW_LIMIT = 200


class _Unparseable(Exception):
    pass


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _numbers_equal(a: Any, b: Any, tol: FloatTol) -> bool:
    if a == b:
        return True
    try:
        fa, fb = float(a), float(b)
    except OverflowError:
        return False
    if math.isnan(fa) and math.isnan(fb):
        return True
    return math.isclose(fa, fb, rel_tol=tol.rel, abs_tol=tol.abs_)


def _abs_diff(a: Any, b: Any) -> float | None:
    if not (_is_number(a) and _is_number(b)):
        return None
    try:
        diff = abs(float(a) - float(b))
    except OverflowError:
        return None
    return diff if math.isfinite(diff) else None


def _child(path: str, key: str) -> str:
    if _IDENT.match(key):
        return f"{path}.{key}"
    return path + "['" + key.replace("'", "\\'") + "']"


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _show(value: Any) -> str:
    text = "<absent>" if value is _ABSENT else _canon(value)
    return text if len(text) <= _SHOW_LIMIT else text[:_SHOW_LIMIT] + "..."


class _Walker:
    def __init__(self, artifact: str, tol: FloatTol, unordered: bool) -> None:
        self.artifact = artifact
        self.tol = tol
        self.unordered = unordered
        self.findings: list[Finding] = []

    def _add(self, path: str, cur: str, new: str, max_abs: float | None = None) -> None:
        self.findings.append(
            Finding(
                artifact=self.artifact,
                kind="changed_values",
                paths=[path],
                max_abs_diff=max_abs,
                examples=[Example(key=path, current=cur, candidate=new)],
            )
        )

    def walk(self, cur: Any, new: Any, path: str) -> None:
        if cur is _ABSENT or new is _ABSENT:
            self._add(path, _show(cur), _show(new))
        elif isinstance(cur, dict) and isinstance(new, dict):
            for key in sorted(set(cur) | set(new)):
                self.walk(cur.get(key, _ABSENT), new.get(key, _ABSENT), _child(path, key))
        elif isinstance(cur, list) and isinstance(new, list):
            if self.unordered:
                self._unordered(cur, new, path)
                return
            for i in range(max(len(cur), len(new))):
                self.walk(
                    cur[i] if i < len(cur) else _ABSENT,
                    new[i] if i < len(new) else _ABSENT,
                    f"{path}[{i}]",
                )
        elif _is_number(cur) and _is_number(new):
            if not _numbers_equal(cur, new, self.tol):
                self._add(path, _show(cur), _show(new), _abs_diff(cur, new))
        elif not (type(cur) is type(new) and cur == new):
            self._add(path, _show(cur), _show(new))

    def _unordered(self, cur: list[Any], new: list[Any], path: str) -> None:
        cur_count = Counter(_canon(x) for x in cur)
        new_count = Counter(_canon(x) for x in new)
        removed = sorted((cur_count - new_count).elements())
        added = sorted((new_count - cur_count).elements())
        if removed or added:
            self._add(path, _clip("[" + ", ".join(removed) + "]"), _clip("[" + ", ".join(added) + "]"))


def _clip(text: str) -> str:
    return text if len(text) <= _SHOW_LIMIT else text[:_SHOW_LIMIT] + "..."


def _load(text: str, jsonl: bool) -> Any:
    try:
        if not jsonl:
            return json.loads(text)
        values = []
        for number, line in enumerate((x for x in text.split("\n") if x.strip()), start=1):
            try:
                values.append(json.loads(line))
            except ValueError as exc:
                raise _Unparseable(f"record {number} {exc}") from exc
        return values
    except (ValueError, RecursionError) as exc:
        raise _Unparseable(str(exc)) from exc


def _unparseable(artifact: str, side: str, exc: Exception) -> Finding:
    return Finding(
        artifact=artifact,
        kind="unparseable",
        status="UNKNOWN",
        note=f"{side} file cannot be parsed as JSON ({exc})",
    )


def compare_json(
    current: bytes,
    candidate: bytes,
    *,
    artifact: str,
    jsonl: bool = False,
    float_tol: FloatTol | None = None,
    rules: ArtifactRules | None = None,
) -> list[Finding]:
    cur_text = prepare_text(current, rules)
    new_text = prepare_text(candidate, rules)
    if cur_text == new_text:
        return []
    try:
        cur = _load(cur_text, jsonl)
    except _Unparseable as exc:
        return [_unparseable(artifact, "current", exc)]
    try:
        new = _load(new_text, jsonl)
    except _Unparseable as exc:
        return [_unparseable(artifact, "candidate", exc)]

    if rules is not None and rules.float_tol is not None:
        tol = rules.float_tol
    else:
        tol = float_tol or FloatTol()
    walker = _Walker(artifact, tol, unordered=rules is not None and rules.order == "insensitive")
    walker.walk(cur, new, "$")
    return walker.findings