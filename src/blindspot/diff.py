"""Folder diff (Mode A)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from .compare.binary import compare_binary
from .compare.csv import compare_csv
from .compare.findings import Finding
from .compare.json import compare_json
from .compare.text import compare_text
from .config import ArtifactRules, ConfigError, FileCompare, Manifest, RulesFile
from .globs import glob_match

T = TypeVar("T")

_BY_EXTENSION = {".csv": "csv", ".tsv": "tsv", ".json": "json", ".jsonl": "jsonl"}


@dataclass
class DiffResult:
    findings: list[Finding] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)  # every relative path in either folder


def _list_files(root: Path) -> dict[str, Path]:
    return {p.relative_to(root).as_posix(): p for p in sorted(root.rglob("*")) if p.is_file()}


def _lookup(table: Mapping[str, T], artifact: str) -> T | None:
    """An exact name wins, otherwise the first matching glob in file order."""
    if artifact in table:
        return table[artifact]
    for pattern, value in table.items():
        if glob_match(pattern, artifact):
            return value
    return None


def _is_text(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _compare_pair(
    rel: str,
    cur_path: Path,
    new_path: Path,
    file_cfg: FileCompare | None,
    rules: ArtifactRules | None,
) -> list[Finding]:
    fmt = file_cfg.format if file_cfg is not None else _BY_EXTENSION.get(Path(rel).suffix.lower())
    if fmt == "binary":
        return compare_binary(cur_path, new_path, artifact=rel)
    cur, new = cur_path.read_bytes(), new_path.read_bytes()
    if fmt is None:
        if not (_is_text(cur) and _is_text(new)):
            return compare_binary(cur_path, new_path, artifact=rel)
        fmt = "text"

    tol = file_cfg.float_tol if file_cfg is not None else None
    if fmt in ("csv", "tsv"):
        return compare_csv(
            cur,
            new,
            artifact=rel,
            delimiter="," if fmt == "csv" else "\t",
            header=file_cfg.header if file_cfg is not None else True,
            key=file_cfg.key if file_cfg is not None else "auto",
            float_tol=tol,
            rules=rules,
        )
    if fmt in ("json", "jsonl"):
        return compare_json(
            cur, new, artifact=rel, jsonl=fmt == "jsonl", float_tol=tol, rules=rules
        )
    return compare_text(cur, new, artifact=rel, rules=rules)


def diff_folders(
    current: Path,
    candidate: Path,
    *,
    manifest: Manifest | None = None,
    rules: RulesFile | None = None,
) -> DiffResult:
    for label, folder in (("current", current), ("candidate", candidate)):
        if not folder.is_dir():
            raise ConfigError(f"{label} folder not found: {folder}")

    cur_files, new_files = _list_files(current), _list_files(candidate)
    file_table = manifest.compare.files if manifest is not None else {}
    rule_table = rules.artifacts if rules is not None else {}

    result = DiffResult(artifacts=sorted(set(cur_files) | set(new_files)))
    for rel in result.artifacts:
        if rel not in new_files:
            result.findings.append(
                Finding(artifact=rel, kind="missing_file", note="in current, not in candidate")
            )
        elif rel not in cur_files:
            result.findings.append(
                Finding(artifact=rel, kind="extra_file", note="in candidate, not in current")
            )
        else:
            result.findings.extend(
                _compare_pair(
                    rel,
                    cur_files[rel],
                    new_files[rel],
                    _lookup(file_table, rel),
                    _lookup(rule_table, rel),
                )
            )
    return result