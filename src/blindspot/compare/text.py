"""Text comparator."""

from __future__ import annotations

import difflib

from ..config import ArtifactRules
from ..masks import apply_masks
from .findings import Example, Finding

MAX_EXAMPLE_LINES = 20


def prepare_text(data: bytes, rules: ArtifactRules | None = None) -> str:
    """Steps 1 and 2 of the comparison order. Decode, normalize line endings, apply masks."""
    text = data.decode("utf-8", errors="replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if rules is not None and rules.masks:
        text = apply_masks(text, rules.masks)
    return text


def _lines(text: str) -> list[str]:
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def compare_text(
    current: bytes,
    candidate: bytes,
    *,
    artifact: str,
    rules: ArtifactRules | None = None,
) -> list[Finding]:
    cur_text = prepare_text(current, rules)
    new_text = prepare_text(candidate, rules)
    if cur_text == new_text:
        return []

    a, b = _lines(cur_text), _lines(new_text)
    if rules is not None and rules.order == "insensitive":
        if sorted(a) == sorted(b):
            return []
        a, b = sorted(a), sorted(b)
        kind, severity = "text_lines", "semantic"
    elif [x.rstrip() for x in a] == [x.rstrip() for x in b]:
        kind, severity = "whitespace_only", "cosmetic"
    elif sorted(a) == sorted(b):
        kind, severity = "order_only", "semantic"
    else:
        kind, severity = "text_lines", "semantic"

    examples: list[Example] = []
    line_count = 0
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        span = max(i2 - i1, j2 - j1)
        line_count += span
        for offset in range(span):
            if len(examples) >= MAX_EXAMPLE_LINES:
                break
            cur = a[i1 + offset] if i1 + offset < i2 else None
            new = b[j1 + offset] if j1 + offset < j2 else None
            key = f"line {i1 + offset + 1}" if cur is not None else f"candidate line {j1 + offset + 1}"
            examples.append(Example(key=key, current=cur, candidate=new))

    full_diff = "\n".join(difflib.unified_diff(a, b, "current", "candidate", lineterm=""))
    return [
        Finding(
            artifact=artifact,
            kind=kind,
            severity=severity,
            line_count=max(line_count, 1),
            examples=examples,
            full_diff=full_diff,
        )
    ]