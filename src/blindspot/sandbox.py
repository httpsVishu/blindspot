"""Run one command in a clean temporary working directory."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

MAX_STREAM_BYTES = 50 * 1024 * 1024  # per stream
MAX_FILE_BYTES = 100 * 1024 * 1024  # larger output files are not supported


class SandboxError(Exception):
    """The harness could not run the command. The CLI maps this to exit code 2."""


@dataclass
class RunResult:
    stdout: bytes
    stderr: bytes
    exit_code: int | None  # None when the run timed out
    timed_out: bool
    duration_s: float
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    files: list[str] = field(default_factory=list)  # collected output paths, POSIX, sorted
    sandbox_dir: Path | None = None  # set only when keep_sandbox is true


def resolve_script_paths(cmd: Sequence[str], project_dir: Path) -> list[str]:
    """Turn manifest tokens that name files under project_dir into absolute paths.

    Use this on manifest commands only. Case args stay relative to the sandbox.
    """
    base = project_dir.resolve()
    resolved: list[str] = []
    for token in cmd:
        candidate = base / token
        if not os.path.isabs(token) and candidate.is_file():
            resolved.append(str(candidate))
        else:
            resolved.append(token)
    return resolved


def build_env(env_pass: Iterable[str], env_set: Mapping[str, str] | None) -> dict[str, str]:
    """Cleared environment. Only passed variables, set values and BLINDSPOT_SANDBOX=1."""
    env = {name: os.environ[name] for name in env_pass if name in os.environ}
    env.update(env_set or {})
    env["BLINDSPOT_SANDBOX"] = "1"
    return env


class _Capture(threading.Thread):
    """Drain a pipe, keep at most cap bytes, and flag truncation."""

    def __init__(self, stream: IO[bytes], cap: int) -> None:
        super().__init__(daemon=True)
        self._stream = stream
        self._cap = cap
        self.data = bytearray()
        self.truncated = False

    def run(self) -> None:
        try:
            while True:
                chunk = self._stream.read1(65536)  # type: ignore[attr-defined]
                if not chunk:
                    break
                room = self._cap - len(self.data)
                if room > 0:
                    self.data += chunk[:room]
                if len(chunk) > room:
                    self.truncated = True
        except (OSError, ValueError):
            pass


def _feed(stream: IO[bytes], data: bytes) -> None:
    try:
        if data:
            stream.write(data)
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except (OSError, ValueError):
            pass


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _execute(
    cmd: Sequence[str],
    workdir: Path,
    env: dict[str, str],
    stdin: bytes | None,
    timeout_s: float,
) -> RunResult:
    start = time.monotonic()
    try:
        proc = subprocess.Popen(
            list(cmd),
            cwd=workdir,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,  # own process group so a timeout can kill the tree
        )
    except OSError as exc:
        raise SandboxError(f"cannot start {cmd[0]!r}: {exc}") from exc

    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    out_cap = _Capture(proc.stdout, MAX_STREAM_BYTES)
    err_cap = _Capture(proc.stderr, MAX_STREAM_BYTES)
    feeder = threading.Thread(target=_feed, args=(proc.stdin, stdin or b""), daemon=True)
    for thread in (out_cap, err_cap, feeder):
        thread.start()

    timed_out = False
    try:
        proc.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(proc)
        proc.wait()
    else:
        _kill_group(proc)  # clear stragglers so a pipe held open cannot hang the readers

    for thread in (out_cap, err_cap, feeder):
        thread.join(timeout=5)

    return RunResult(
        stdout=bytes(out_cap.data),
        stderr=bytes(err_cap.data),
        exit_code=None if timed_out else proc.returncode,
        timed_out=timed_out,
        duration_s=time.monotonic() - start,
        stdout_truncated=out_cap.truncated,
        stderr_truncated=err_cap.truncated,
    )


def collect_outputs(workdir: Path, globs: Iterable[str], collect_dir: Path | None) -> list[str]:
    root = workdir.resolve()
    found: dict[str, Path] = {}
    for pattern in globs:
        if os.path.isabs(pattern) or ".." in Path(pattern).parts:
            raise SandboxError(f"output glob must stay inside the sandbox: {pattern!r}")
        for path in workdir.glob(pattern):
            if not path.is_file():
                continue
            if root not in path.resolve().parents:
                raise SandboxError(f"output {path} resolves outside the sandbox")
            if path.stat().st_size > MAX_FILE_BYTES:
                raise SandboxError(f"output {path.name} is larger than 100 MB, not supported")
            found[path.relative_to(workdir).as_posix()] = path
    if collect_dir is not None:
        for rel, path in found.items():
            target = collect_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    return sorted(found)


def run_command(
    cmd: Sequence[str],
    *,
    timeout_s: float,
    inputs_dir: Path | None = None,
    stdin: bytes | None = None,
    env_pass: Iterable[str] = (),
    env_set: Mapping[str, str] | None = None,
    output_globs: Iterable[str] = (),
    collect_dir: Path | None = None,
    keep_sandbox: bool = False,
) -> RunResult:
    """Run cmd in a fresh temp directory.

    inputs_dir is copied into the sandbox at its relative paths. Declared outputs are
    found by glob after the run and copied to collect_dir when given.
    """
    if not cmd:
        raise SandboxError("empty command")
    if inputs_dir is not None and not inputs_dir.is_dir():
        raise SandboxError(f"inputs directory not found: {inputs_dir}")

    workdir = Path(tempfile.mkdtemp(prefix="blindspot-"))
    try:
        if inputs_dir is not None:
            shutil.copytree(inputs_dir, workdir, dirs_exist_ok=True, symlinks=True)
        env = build_env(env_pass, env_set)
        result = _execute(cmd, workdir, env, stdin, timeout_s)
        result.files = collect_outputs(workdir, output_globs, collect_dir)
        if keep_sandbox:
            result.sandbox_dir = workdir
        return result
    finally:
        if not keep_sandbox:
            shutil.rmtree(workdir, ignore_errors=True)

def run_in_place(
    cmd: Sequence[str], *, cwd: Path, stdin: bytes | None, timeout_s: float
) -> RunResult:
    """Run cmd for real in cwd with the caller's environment. Only record uses this."""
    if not cmd:
        raise SandboxError("empty command")
    return _execute(cmd, cwd, dict(os.environ), stdin, timeout_s)
