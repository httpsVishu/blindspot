import shutil
from pathlib import Path

import pytest

from blindspot import sandbox
from blindspot.sandbox import SandboxError, resolve_script_paths, run_command


def test_stdout_stderr_and_exit_code() -> None:
    r = run_command(["sh", "-c", "echo hi; echo oops >&2; exit 3"], timeout_s=10)
    assert r.stdout == b"hi\n" and r.stderr == b"oops\n"
    assert r.exit_code == 3 and not r.timed_out


def test_environment_is_cleared(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", "/should/not/leak")
    monkeypatch.setenv("MY_VAR", "passed")
    r = run_command(
        ["sh", "-c", "env"],
        timeout_s=10,
        env_pass=["MY_VAR", "NOT_SET_ANYWHERE"],
        env_set={"TZ": "UTC"},
    )
    lines = r.stdout.decode().splitlines()
    assert "BLINDSPOT_SANDBOX=1" in lines
    assert "MY_VAR=passed" in lines and "TZ=UTC" in lines
    assert not any(line.startswith("HOME=") for line in lines)


def test_inputs_copied_and_cwd_is_sandbox(tmp_path: Path) -> None:
    inputs = tmp_path / "inputs"
    (inputs / "data").mkdir(parents=True)
    (inputs / "data" / "a.txt").write_text("from case\n")
    r = run_command(["cat", "data/a.txt"], timeout_s=10, inputs_dir=inputs)
    assert r.stdout == b"from case\n"
    # the case folder itself is untouched
    assert (inputs / "data" / "a.txt").read_text() == "from case\n"


def test_stdin() -> None:
    assert run_command(["cat"], timeout_s=10, stdin=b"abc").stdout == b"abc"
    assert run_command(["cat"], timeout_s=10).stdout == b""


def test_timeout_kills_process_group() -> None:
    r = run_command(["sh", "-c", "sleep 30 & wait"], timeout_s=0.5)
    assert r.timed_out and r.exit_code is None
    assert r.duration_s < 10


def test_collects_declared_outputs(tmp_path: Path) -> None:
    dest = tmp_path / "collected"
    r = run_command(
        ["sh", "-c", "mkdir -p out; echo a > out/x.csv; echo b > out/y.json; echo c > other.txt"],
        timeout_s=10,
        output_globs=["out/*.csv", "out/*.json"],
        collect_dir=dest,
    )
    assert r.files == ["out/x.csv", "out/y.json"]
    assert (dest / "out" / "x.csv").read_text() == "a\n"
    assert not (dest / "other.txt").exists()


def test_missing_declared_output_is_not_an_error() -> None:
    r = run_command(["true"], timeout_s=10, output_globs=["out/*.csv"])
    assert r.files == []


def test_output_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sandbox, "MAX_STREAM_BYTES", 10)
    r = run_command(["sh", "-c", "yes | head -c 1000"], timeout_s=10)
    assert len(r.stdout) == 10 and r.stdout_truncated and not r.stderr_truncated


def test_keep_sandbox_and_cleanup() -> None:
    r = run_command(["pwd"], timeout_s=10, keep_sandbox=True)
    assert r.sandbox_dir is not None and r.sandbox_dir.is_dir()
    assert Path(r.stdout.decode().strip()).name == r.sandbox_dir.name
    shutil.rmtree(r.sandbox_dir)


def test_sandbox_removed_by_default() -> None:
    r = run_command(["true"], timeout_s=10)
    assert r.sandbox_dir is None


def test_errors() -> None:
    with pytest.raises(SandboxError, match="cannot start"):
        run_command(["no-such-command-xyz"], timeout_s=10)
    with pytest.raises(SandboxError, match="empty"):
        run_command([], timeout_s=10)
    with pytest.raises(SandboxError, match="inside the sandbox"):
        run_command(["true"], timeout_s=10, output_globs=["/etc/*"])
    with pytest.raises(SandboxError, match="inside the sandbox"):
        run_command(["true"], timeout_s=10, output_globs=["../*"])


def test_resolve_script_paths(tmp_path: Path) -> None:
    (tmp_path / "legacy").mkdir()
    (tmp_path / "legacy" / "report.pl").write_text("print 1;\n")
    out = resolve_script_paths(["perl", "legacy/report.pl", "--flag"], tmp_path)
    assert out[0] == "perl" and out[2] == "--flag"
    assert out[1] == str(tmp_path.resolve() / "legacy" / "report.pl")