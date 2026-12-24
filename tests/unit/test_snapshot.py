import json
from pathlib import Path

import pytest

from blindspot.config import ConfigError, load_manifest
from blindspot.record import record_case
from blindspot.snapshot import take_snapshot


def snap(root: Path, command: list[str], out: Path, case_id: str | None = None, **update: object):
    manifest = load_manifest(root / "blindspot.yaml")
    if update:
        manifest = manifest.model_copy(update=update)
    return take_snapshot(
        manifest=manifest, command=command, out=out, project_dir=root,
        cases_dir=root / "cases", case_id=case_id,
    )


def test_snapshot_without_a_case_uses_the_manifest_inputs(project: Path, tmp_path: Path) -> None:
    script = "cat config/app.ini; mkdir -p out; echo x > out/x.txt; echo err >&2; exit 3"
    out = tmp_path / "snap"
    run = snap(project, ["sh", "-c", script], out)
    assert run.exit_code == 3 and run.files == ["out/x.txt"]
    assert (out / "stdout").read_text() == "mode=fast\n"
    assert (out / "stderr").read_text() == "err\n"
    assert json.loads((out / "exit_code.json").read_text()) == {"exit_code": 3, "timed_out": False}
    assert (out / "out" / "x.txt").read_text() == "x\n"


def test_snapshot_with_a_case_appends_its_args_and_uses_its_inputs(project: Path, tmp_path: Path) -> None:
    recorded = record_case(
        manifest=load_manifest(project / "blindspot.yaml"),
        command=["sh", "legacy/report.sh", "data/in.txt"],
        project_dir=project, cases_dir=project / "cases", stdin=None, name=None, max_cases=None,
    )
    assert recorded.case is not None
    (project / "data" / "in.txt").unlink()  # only the case still has the input
    out = tmp_path / "snap"
    snap(project, ["sh", "migrated/report.sh"], out, recorded.case.id)
    assert (out / "stdout").read_text() == "done data/in.txt\n"
    assert (out / "out" / "result.txt").read_text() == "HELLO\n"


def test_snapshot_refuses_a_folder_with_files(project: Path, tmp_path: Path) -> None:
    out = tmp_path / "snap"
    out.mkdir()
    (out / "old.txt").write_text("x")
    with pytest.raises(ConfigError, match="not empty"):
        snap(project, ["true"], out)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert snap(project, ["true"], empty).exit_code == 0


def test_unknown_case_is_a_config_error(project: Path, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="no such case"):
        snap(project, ["true"], tmp_path / "snap", "zzzzzzzzzz")


def test_a_timeout_is_recorded(project: Path, tmp_path: Path) -> None:
    out = tmp_path / "snap"
    run = snap(project, ["sleep", "5"], out, timeout_s=0.3)
    assert run.timed_out
    assert json.loads((out / "exit_code.json").read_text()) == {"exit_code": None, "timed_out": True}


def test_scripts_resolve_to_absolute_paths(project: Path, tmp_path: Path) -> None:
    (project / "migrated" / "where.sh").write_text('echo "$0"\n')
    out = tmp_path / "snap"
    snap(project, ["sh", "migrated/where.sh"], out)
    assert (out / "stdout").read_text().strip() == str(project.resolve() / "migrated" / "where.sh")