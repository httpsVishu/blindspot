"""Built-in noise masks. Each one swaps a volatile token for a fixed placeholder."""

from __future__ import annotations

import re
from collections.abc import Iterable

from .config import ConfigError

_MASKS: dict[str, tuple[re.Pattern[str], str]] = {
    # 2026-12-20T10:15:02Z, 2026-12-20T10:15:02.123+05:30
    "iso_timestamp": (
        re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?"),
        "<iso_timestamp>",
    ),
    # 2026-12-20 10:15:02 and the ctime style Sun Dec 20 10:15:02 2026
    "datetime": (
        re.compile(
            r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:[.,]\d+)?"
            r"|[A-Z][a-z]{2} [A-Z][a-z]{2} [ \d]\d \d{2}:\d{2}:\d{2} \d{4}"
        ),
        "<datetime>",
    ),
    # Unix time in seconds (10 digits starting with 1) and milliseconds (13 digits)
    "epoch_10": (re.compile(r"(?<![\d.])1\d{9}(?![\d.])"), "<epoch_10>"),
    "epoch_13": (re.compile(r"(?<![\d.])1\d{12}(?![\d.])"), "<epoch_13>"),
    "uuid": (
        re.compile(
            r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
        ),
        "<uuid>",
    ),
    "hex_address": (re.compile(r"\b0x[0-9a-fA-F]{6,16}\b"), "<hex_address>"),
    # /tmp/..., /var/tmp/..., /var/folders/... (also under /private on macOS)
    "tmp_path": (
        re.compile(r"/(?:private/)?(?:tmp|var/tmp|var/folders)/[^\s'\",;:)\]>]+"),
        "<tmp_path>",
    ),
    # pid 4242, PID=4242, pid: 4242
    "pid": (re.compile(r"(\bpid[ =:]+)\d+", re.IGNORECASE), r"\1<pid>"),
}

MASK_NAMES: tuple[str, ...] = tuple(_MASKS)


def _check(names: Iterable[str]) -> set[str]:
    chosen = set(names)
    unknown = sorted(chosen - set(MASK_NAMES))
    if unknown:
        raise ConfigError(f"unknown mask {unknown[0]!r}, known masks are {', '.join(MASK_NAMES)}")
    return chosen


def apply_masks(text: str, names: Iterable[str]) -> str:
    """Apply the named masks in library order so the result does not depend on list order."""
    chosen = _check(names)
    for name in MASK_NAMES:
        if name in chosen:
            pattern, replacement = _MASKS[name]
            text = pattern.sub(replacement, text)
    return text


def masks_matching(lines: Iterable[str]) -> list[str]:
    """Names of the masks that match anywhere in the given lines, in library order."""
    seen = list(lines)
    return [
        name
        for name in MASK_NAMES
        if any(_MASKS[name][0].search(line) for line in seen)
    ]