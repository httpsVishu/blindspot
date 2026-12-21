"""Binary comparator. Hash equality only."""

from __future__ import annotations

import hashlib
from pathlib import Path

from .findings import Finding


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compare_binary(current: Path, candidate: Path, *, artifact: str) -> list[Finding]:
    cur_hash, new_hash = sha256_file(current), sha256_file(candidate)
    if cur_hash == new_hash:
        return []
    return [
        Finding(
            artifact=artifact,
            kind="binary_diff",
            status="UNKNOWN",
            note=f"sha256 current {cur_hash}, candidate {new_hash}",
        )
    ]