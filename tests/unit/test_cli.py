import json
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


def args(tmp_path: Path, *extra: str) -> list[str]:
    return ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "new"), *extra]


def test_clean_run_exits_zero_and_warns(tmp_path: Path) -> None:
    for name in ("cur", "new"):
        put(tmp_path / name, "a.csv", "id,v\n1,2\n")
    result = runner.invoke(app, args(tmp_path))
    assert result.exit_code == 0
    assert "Verdict CLEAN" in result.output
    assert "warning noise not learned" in result.output
    assert "1 of 1 artifacts clean" in result.output
    assert "evidence on these outputs, not proof" in result.output


def test_difference_exits_one(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.csv", "id,v\n1,2\n")
    put(tmp_path / "new", "a.csv", "id,v\n1,3\n")
    result = runner.invoke(app, args(tmp_path))
    assert result.exit_code == 1
    assert "Verdict ATTENTION" in result.output
    assert "UNEXPECTED a.csv changed_cells [v]" in result.output
    assert "1 rows, max abs diff 1" in result.output


def test_rules_file_silences_warning(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.txt", "x\n")
    put(tmp_path / "new", "a.txt", "x\n")
    rules = tmp_path / "r.yaml"
    rules.write_text("version: 1\nartifacts: {}\n")
    result = runner.invoke(app, args(tmp_path, "--rules", str(rules)))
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
    assert runner.invoke(app, args(tmp_path)).exit_code == 0


def test_help_lists_diff() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0 and "diff" in result.output


def test_expected_file_marks_declared_change(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.csv", "id,v\n1,2\n")
    put(tmp_path / "new", "a.csv", "id,v\n1,3\n")
    declared = tmp_path / "expected.yaml"
    declared.write_text("version: 1\nexpect:\n  - artifact: a.csv\n    kind: changed_cells\n    columns: [v]\n")
    result = runner.invoke(app, args(tmp_path, "--expected", str(declared)))
    assert result.exit_code == 0
    assert "Verdict EXPECTED_ONLY" in result.output
    assert "a.csv changed_cells [v] 1 rows covered by entry 0" in result.output
    assert "UNEXPECTED" not in result.output
    declared.write_text("version: 1\nexpect:\n  - artifact: a.csv\n    kind: changed_cells\n    columns: [w]\n")
    result = runner.invoke(app, args(tmp_path, "--expected", str(declared)))
    assert result.exit_code == 1
    assert "nearest expectation 0 column not listed (v)" in result.output


def test_declared_change_that_did_not_happen_exits_one(tmp_path: Path) -> None:
    for name in ("cur", "new"):
        put(tmp_path / name, "a.csv", "id,v\n1,2\n")
    declared = tmp_path / "expected.yaml"
    declared.write_text("version: 1\nexpect:\n  - artifact: a.csv\n    kind: changed_cells\n")
    result = runner.invoke(app, args(tmp_path, "--expected", str(declared)))
    assert result.exit_code == 1
    assert "UNUSED_EXPECTATION a.csv changed_cells" in result.output
    assert "expectation 0 matched nothing" in result.output


def test_bad_expected_file_exits_two(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.txt", "x\n")
    bad = tmp_path / "bad.yaml"
    bad.write_text("expect:\n  - {artifact: a.txt, kind: made_up}\n")
    result = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "cur"), "--expected", str(bad)])
    assert result.exit_code == 2


def test_markdown_json_and_out_file(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.csv", "id,v\n1,2\n")
    put(tmp_path / "new", "a.csv", "id,v\n1,3\n")
    md = runner.invoke(app, args(tmp_path, "--format", "md"))
    assert md.exit_code == 1 and "# Blindspot report" in md.output
    js = runner.invoke(app, args(tmp_path, "--format", "json", "--out", str(tmp_path / "r.json")))
    assert js.exit_code == 1
    data = json.loads((tmp_path / "r.json").read_text())
    assert data["verdict"] == "ATTENTION" and data["summary"]["unexpected"] == 1
    assert "# Blindspot" not in js.output


def test_allow_cosmetic(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.csv", "id,v\n1,2\n")
    put(tmp_path / "new", "a.csv", "v,id\n2,1\n")
    assert runner.invoke(app, args(tmp_path)).exit_code == 1
    result = runner.invoke(app, args(tmp_path, "--allow-cosmetic"))
    assert result.exit_code == 0
    assert "Verdict CLEAN" in result.output and "NOTES" in result.output


def test_text_diff_is_saved_under_blindspot_runs(tmp_path: Path) -> None:
    put(tmp_path / "cur", "log.txt", "a\nb\n")
    put(tmp_path / "new", "log.txt", "a\nc\n")
    result = runner.invoke(app, args(tmp_path))
    assert result.exit_code == 1 and "full diff in .blindspot/runs/" in result.output
    saved = list(Path(".blindspot/runs").glob("*/log.txt.diff"))
    assert len(saved) == 1 and "+c" in saved[0].read_text()

def test_learn_noise_writes_rules_and_diff_uses_them(tmp_path: Path) -> None:
    put(tmp_path / "cur", "s.txt", "t 2026-12-20T10:00:00Z\nrows 5\n")
    put(tmp_path / "cur2", "s.txt", "t 2026-12-20T10:00:09Z\nrows 5\n")
    rules = tmp_path / "rules.yaml"
    result = runner.invoke(
        app,
        ["learn-noise", "--current", str(tmp_path / "cur"), "--current2", str(tmp_path / "cur2"), "--out", str(rules)],
    )
    assert result.exit_code == 0
    assert "s.txt masks iso_timestamp" in result.output and rules.exists()
    quiet = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "cur2"), "--rules", str(rules)])
    assert quiet.exit_code == 0 and "Verdict CLEAN" in quiet.output
    noisy = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "cur2")])
    assert noisy.exit_code == 1


def test_learn_noise_exits_one_when_unstable_and_two_on_errors(tmp_path: Path) -> None:
    put(tmp_path / "cur", "t.txt", "a\nb\n")
    put(tmp_path / "cur2", "t.txt", "a\nc\n")
    rules = tmp_path / "rules.yaml"
    result = runner.invoke(
        app,
        ["learn-noise", "--current", str(tmp_path / "cur"), "--current2", str(tmp_path / "cur2"), "--out", str(rules)],
    )
    assert result.exit_code == 1 and "UNSTABLE" in result.output
    bad = runner.invoke(app, ["learn-noise", "--current", str(tmp_path / "nope"), "--current2", str(tmp_path / "cur")])
    assert bad.exit_code == 2
