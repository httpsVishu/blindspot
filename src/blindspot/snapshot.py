"""Run a command in a clean sandbox and write its outputs to a folder."""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path

from .cases import manifest_inputs, select_cases
from .config import ConfigError, Manifest
from .sandbox import RunResult, resolve_script_paths, run_command


def write_streams(run: RunResult, dest: Path) -> None:
    """stdout, stderr and exit_code.json, the three artifacts every run has."""
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "stdout").write_bytes(run.stdout)
    (dest / "stderr").write_bytes(run.stderr)
    code = {"exit_code": run.exit_code, "timed_out": run.timed_out}
    (dest / "exit_code.json").write_text(json.dumps(code) + "\n", encoding="utf-8")


def run_to_folder(
    cmd: Sequence[str],
    manifest: Manifest,
    dest: Path,
    *,
    inputs_dir: Path | None,
    stdin: bytes | None,
    timeout_s: float,
    nested: bool,
) -> RunResult:
    """Run in a fresh sandbox. Declared outputs go to dest/files when nested, else into dest."""
    run = run_command(
        cmd,
        timeout_s=timeout_s,
        inputs_dir=inputs_dir,
        stdin=stdin,
        env_pass=manifest.env.pass_,
        env_set=manifest.env.set_,
        output_globs=manifest.outputs,
        collect_dir=dest / "files" if nested else dest,
    )
    write_streams(run, dest)
    return run


def take_snapshot(
    *,
    manifest: Manifest,
    command: Sequence[str],
    out: Path,
    project_dir: Path,
    cases_dir: Path,
    case_id: str | None,
) -> RunResult:
    """Flat layout. stdout, stderr and exit_code.json next to the declared output files.

    With a case the command gets the case args appended and runs on the case inputs and stdin.
    Without one it runs on the files matching the manifest inputs globs.
    """
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ConfigError(f"output folder is not empty: {out}")
    cmd = resolve_script_paths(command, project_dir)
    if case_id is not None:
        (case,) = select_cases(cases_dir, [case_id])
        return run_to_folder(
            [*cmd, *case.meta.args],
            manifest,
            out,
            inputs_dir=case.inputs_dir,
            stdin=case.read_stdin(),
            timeout_s=manifest.timeout_s,
            nested=False,
        )
    with tempfile.TemporaryDirectory(prefix="blindspot-inputs-") as stage:
        stage_path = Path(stage)
        for rel, source in manifest_inputs(manifest.inputs, project_dir).items():
            target = stage_path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        return run_to_folder(
            cmd,
            manifest,
            out,
            inputs_dir=stage_path,
            stdin=None,
            timeout_s=manifest.timeout_s,
            nested=False,
        )