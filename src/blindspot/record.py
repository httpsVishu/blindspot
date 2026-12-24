"""blindspot record. Run the old command for real and keep the run as a case."""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .cases import (
    Case,
    CaseMeta,
    InputEntry,
    compute_case_id,
    find_case,
    hash_file,
    list_cases,
    manifest_inputs,
    write_case,
)
from .config import ConfigError, Manifest
from .sandbox import RunResult, collect_outputs, run_in_place
from .snapshot import write_streams


@dataclass
class RecordResult:
    case: Case | None
    created: bool
    run: RunResult | None = None
    note: str = ""


def collect_inputs(args: Sequence[str], manifest: Manifest, project_dir: Path) -> dict[str, Path]:
    """Argv tokens that are files or folders under the project, plus the manifest inputs globs."""
    root = project_dir.resolve()
    inputs: dict[str, Path] = {}
    for token in args:
        if os.path.isabs(token):
            raise ConfigError(
                f"absolute paths are not recorded, use a path under the current folder ({token})"
            )
        candidate = root / token
        if not candidate.exists():
            continue
        resolved = candidate.resolve()
        if resolved == root:
            raise ConfigError("pass a file or a sub folder, not the project folder itself")
        if root not in resolved.parents:
            raise ConfigError(f"paths outside the current folder are not recorded ({token})")
        files = [resolved] if resolved.is_file() else sorted(p for p in resolved.rglob("*") if p.is_file())
        for path in files:
            inputs[path.relative_to(root).as_posix()] = path
    inputs.update(manifest_inputs(manifest.inputs, project_dir))
    return inputs


def record_case(
    *,
    manifest: Manifest,
    command: Sequence[str],
    project_dir: Path,
    cases_dir: Path,
    stdin: bytes | None,
    name: str | None,
    max_cases: int | None,
) -> RecordResult:
    old = manifest.require_old().cmd
    if list(command[: len(old)]) != old:
        raise ConfigError(f"the command must start with old.cmd from blindspot.yaml ({' '.join(old)})")
    args = list(command[len(old) :])

    inputs = collect_inputs(args, manifest, project_dir)
    entries = [InputEntry(path=rel, sha256=hash_file(path)) for rel, path in sorted(inputs.items())]
    case_id = compute_case_id(args, stdin, [(e.path, e.sha256) for e in entries])

    existing = find_case(cases_dir, case_id)
    if existing is not None:
        return RecordResult(existing, created=False)
    count = len(list_cases(cases_dir))
    if max_cases is not None and count >= max_cases:
        return RecordResult(
            None,
            created=False,
            note=f"Not recorded, {count} cases already exist and --max-cases is {max_cases}",
        )

    run = run_in_place(list(command), cwd=project_dir, stdin=stdin, timeout_s=manifest.timeout_s)
    meta = CaseMeta(
        id=case_id,
        name=name,
        args=args,
        has_stdin=stdin is not None,
        created_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        input_manifest=entries,
    )
    case = write_case(cases_dir, meta, stdin=stdin, inputs=inputs)
    write_streams(run, case.recorded_dir)
    run.files = collect_outputs(project_dir, manifest.outputs, case.recorded_dir / "files")
    return RecordResult(case, created=True, run=run)