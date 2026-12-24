"""Cases for Mode B. A case is one recorded invocation of the old script (section 9.4)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import ConfigError

CASE_ID_LENGTH = 10


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InputEntry(_Model):
    path: str
    sha256: str


class CaseMeta(_Model):
    id: str
    name: str | None = None
    args: list[str]
    has_stdin: bool
    created_at: str
    input_manifest: list[InputEntry] = Field(default_factory=list)


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compute_case_id(
    args: Sequence[str], stdin: bytes | None, inputs: Iterable[tuple[str, str]]
) -> str:
    """First 10 hex chars of sha256 over args, stdin and the sorted (path, content hash) list."""
    payload = {
        "args": list(args),
        "stdin": None if stdin is None else hashlib.sha256(stdin).hexdigest(),
        "inputs": sorted([path, digest] for path, digest in inputs),
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()[:CASE_ID_LENGTH]


@dataclass
class Case:
    path: Path
    meta: CaseMeta

    @property
    def id(self) -> str:
        return self.meta.id

    @property
    def inputs_dir(self) -> Path:
        return self.path / "inputs"

    @property
    def stdin_path(self) -> Path:
        return self.path / "stdin"

    @property
    def golden_dir(self) -> Path:
        return self.path / "golden"

    @property
    def recorded_dir(self) -> Path:
        return self.path / "recorded"

    @property
    def unstable_path(self) -> Path:
        return self.path / "unstable.json"

    def read_stdin(self) -> bytes | None:
        return self.stdin_path.read_bytes() if self.stdin_path.is_file() else None


def manifest_inputs(patterns: Iterable[str], project_dir: Path) -> dict[str, Path]:
    """Files matching the manifest inputs globs, keyed by their path under the project."""
    root = project_dir.resolve()
    found: dict[str, Path] = {}
    for pattern in patterns:
        if os.path.isabs(pattern) or ".." in Path(pattern).parts:
            raise ConfigError(f"inputs glob must stay inside the project folder: {pattern!r}")
        for path in sorted(root.glob(pattern)):
            if path.is_file():
                found[path.relative_to(root).as_posix()] = path
    return found


def load_case(folder: Path) -> Case:
    try:
        meta = CaseMeta.model_validate_json((folder / "case.json").read_text(encoding="utf-8"))
    except (OSError, ValidationError) as exc:
        raise ConfigError(f"cannot read case {folder.name}: {exc}") from exc
    return Case(path=folder, meta=meta)


def find_case(cases_dir: Path, case_id: str) -> Case | None:
    folder = cases_dir / case_id
    return load_case(folder) if (folder / "case.json").is_file() else None


def list_cases(cases_dir: Path) -> list[Case]:
    if not cases_dir.is_dir():
        return []
    return [
        load_case(child)
        for child in sorted(cases_dir.iterdir())
        if (child / "case.json").is_file()
    ]


def select_cases(cases_dir: Path, ids: Sequence[str] | None = None) -> list[Case]:
    cases = list_cases(cases_dir)
    if ids is None:
        return cases
    by_id = {case.id: case for case in cases}
    unknown = [i for i in ids if i not in by_id]
    if unknown:
        raise ConfigError(f"no such case {unknown[0]}, known cases {', '.join(by_id) or 'none'}")
    return [by_id[i] for i in ids]


def write_case(
    cases_dir: Path, meta: CaseMeta, *, stdin: bytes | None, inputs: Mapping[str, Path]
) -> Case:
    folder = cases_dir / meta.id
    (folder / "inputs").mkdir(parents=True, exist_ok=True)
    (folder / "case.json").write_text(meta.model_dump_json(indent=2) + "\n", encoding="utf-8")
    if stdin is not None:
        (folder / "stdin").write_bytes(stdin)
    for rel, source in inputs.items():
        target = folder / "inputs" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    return Case(path=folder, meta=meta)