import json
from pathlib import Path

import pytest

from blindspot.cases import list_cases
from blindspot.config import ConfigError, load_manifest
from blindspot.record import collect_inputs, record_case

OLD = ["sh", "legacy/report.sh"]


def record(root: Path, *extra: str, stdin: bytes | None = None, name: str | None = None, max_cases: int | None = None):
    return record_case(
        manifest=load_manifest(root / "blindspot.yaml"),
        command=[*OLD, *extra],
        project_dir=root,
        cases_dir=root / "cases",
        stdin=stdin,
        name=name,
        max_cases=max_cases,
    )


def test_record_makes_a_complete_case(project: Path) -> None:
    result = record(project, "data/in.txt", name="first")
    assert result.created and result.case is not None and result.run is not None
    case = result.case
    assert case.meta.args == ["data/in.txt"] and case.meta.name == "first"
    assert case.meta.has_stdin is False
    assert [e.path for e in case.meta.input_manifest] == ["config/app.ini", "data/in.txt"]
    assert (case.inputs_dir / "data" / "in.txt").read_text() == "hello\n"
    assert (case.inputs_dir / "config" / "app.ini").read_text() == "mode=fast\n"
    assert (case.recorded_dir / "stdout").read_text() == "done data/in.txt\n"
    assert (case.recorded_dir / "files" / "out" / "result.txt").read_text() == "HELLO\n"
    assert json.loads((case.recorded_dir / "exit_code.json").read_text()) == {
        "exit_code": 0, "timed_out": False,
    }
    assert result.run.files == ["out/result.txt"]


def test_identical_cases_are_deduplicated(project: Path) -> None:
    first = record(project, "data/in.txt")
    again = record(project, "data/in.txt")
    assert again.created is False and again.case is not None and first.case is not None
    assert again.case.id == first.case.id and len(list_cases(project / "cases")) == 1


def test_a_changed_input_file_is_a_new_case(project: Path) -> None:
    first = record(project, "data/in.txt")
    (project / "data" / "in.txt").write_text("changed\n")
    second = record(project, "data/in.txt")
    assert second.created and second.case is not None and first.case is not None
    assert second.case.id != first.case.id


def test_stdin_is_kept_with_the_case(project: Path) -> None:
    plain = record(project, "data/in.txt")
    piped = record(project, "data/in.txt", stdin=b"abc")
    assert piped.case is not None and plain.case is not None
    assert piped.case.meta.has_stdin and piped.case.read_stdin() == b"abc"
    assert piped.case.id != plain.case.id


def test_max_cases_stops_recording(project: Path) -> None:
    assert record(project, "data/in.txt", max_cases=1).created
    (project / "data" / "two.txt").write_text("two\n")
    result = record(project, "data/two.txt", max_cases=1)
    assert result.case is None and "--max-cases is 1" in result.note
    assert len(list_cases(project / "cases")) == 1


def test_paths_that_cannot_be_reproduced_are_rejected(project: Path) -> None:
    with pytest.raises(ConfigError, match="absolute paths"):
        record(project, "/etc/hostname")
    (project.parent / "outside.txt").write_text("x")
    with pytest.raises(ConfigError, match="outside the current folder"):
        record(project, "../outside.txt")
    with pytest.raises(ConfigError, match="not the project folder"):
        record(project, ".")
    assert list_cases(project / "cases") == []


def test_the_command_must_start_with_old_cmd(project: Path) -> None:
    with pytest.raises(ConfigError, match="must start with old.cmd"):
        record_case(
            manifest=load_manifest(project / "blindspot.yaml"),
            command=["sh", "other.sh"],
            project_dir=project,
            cases_dir=project / "cases",
            stdin=None,
            name=None,
            max_cases=None,
        )


def test_collect_inputs_copies_folders_and_skips_plain_words(project: Path) -> None:
    manifest = load_manifest(project / "blindspot.yaml")
    (project / "data" / "sub").mkdir()
    (project / "data" / "sub" / "x.txt").write_text("x")
    found = collect_inputs(["--flag", "plainword", "data"], manifest, project)
    assert sorted(found) == ["config/app.ini", "data/in.txt", "data/sub/x.txt"]


def test_a_failing_old_command_is_recorded_as_it_ran(project: Path) -> None:
    (project / "legacy" / "report.sh").write_text("echo oops >&2\nexit 4\n")
    result = record(project, "data/in.txt")
    assert result.created and result.run is not None and result.run.exit_code == 4
    assert result.case is not None
    assert (result.case.recorded_dir / "stderr").read_text() == "oops\n"