from pathlib import Path

import pytest
from typer.testing import CliRunner

from blindspot.cli import app

runner = CliRunner()


def put(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture(autouse=True)
def in_empty_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)


def test_clean_run_exits_zero_and_warns(tmp_path: Path) -> None:
    for name in ("cur", "new"):
        put(tmp_path / name, "a.csv", "id,v\n1,2\n")
    result = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "new")])
    assert result.exit_code == 0
    assert "noise not learned" in result.output
    assert "0 findings across 1 artifacts" in result.output
    assert "evidence on these outputs, not proof" in result.output


def test_difference_exits_one(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.csv", "id,v\n1,2\n")
    put(tmp_path / "new", "a.csv", "id,v\n1,3\n")
    result = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "new")])
    assert result.exit_code == 1
    assert "UNEXPECTED a.csv changed_cells [v] rows=1" in result.output


def test_rules_file_silences_warning(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.txt", "x\n")
    put(tmp_path / "new", "a.txt", "x\n")
    rules = tmp_path / "r.yaml"
    rules.write_text("version: 1\nartifacts: {}\n")
    result = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "new"), "--rules", str(rules)])
    assert result.exit_code == 0 and "noise not learned" not in result.output


def test_harness_errors_exit_two(tmp_path: Path) -> None:
    result = runner.invoke(app, ["diff", "--current", str(tmp_path / "nope"), "--candidate", str(tmp_path)])
    assert result.exit_code == 2 and "current folder not found" in result.output
    put(tmp_path / "cur", "a.txt", "x\n")
    result = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "cur"), "--rules", str(tmp_path / "missing.yaml")])
    assert result.exit_code == 2


def test_project_file_is_used(tmp_path: Path) -> None:
    Path("blindspot.yaml").write_text(
        "compare:\n  files:\n    'a.csv': {format: csv, float_tol: {rel: 1.0e-6}}\n"
    )
    put(tmp_path / "cur", "a.csv", "id,v\n1,1.0\n")
    put(tmp_path / "new", "a.csv", "id,v\n1,1.0000001\n")
    result = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "new")])
    assert result.exit_code == 0


def test_help_lists_diff() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0 and "diff" in result.output

def test_expected_file_marks_declared_change(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.csv", "id,v\n1,2\n")
    put(tmp_path / "new", "a.csv", "id,v\n1,3\n")
    declared = tmp_path / "expected.yaml"
    declared.write_text("version: 1\nexpect:\n  - artifact: a.csv\n    kind: changed_cells\n    columns: [v]\n")
    args = ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "new")]
    result = runner.invoke(app, [*args, "--expected", str(declared)])
    assert result.exit_code == 0
    assert "EXPECTED a.csv changed_cells [v] rows=1 (entry 0 covered)" in result.output
    assert "UNEXPECTED" not in result.output
    declared.write_text("version: 1\nexpect:\n  - artifact: a.csv\n    kind: changed_cells\n    columns: [w]\n")
    result = runner.invoke(app, [*args, "--expected", str(declared)])
    assert result.exit_code == 1
    assert "UNEXPECTED a.csv changed_cells [v] rows=1 (entry 0 column not listed (v))" in result.output


def test_bad_expected_file_exits_two(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.txt", "x\n")
    bad = tmp_path / "bad.yaml"
    bad.write_text("expect:\n  - {artifact: a.txt, kind: made_up}\n")
    result = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "cur"), "--expected", str(bad)])
    assert result.exit_code == 2
