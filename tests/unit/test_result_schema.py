import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

from blindspot.cli import app
from blindspot.report import Report

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_FILE = ROOT / "docs" / "result.schema.json"
runner = CliRunner()


def schema() -> dict:
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


def test_the_schema_file_matches_the_report_model() -> None:
    generated = Report.model_json_schema(mode="serialization")
    stored = schema()
    for key in ("properties", "required", "$defs", "title", "type"):
        assert stored[key] == generated[key]


def test_the_schema_is_a_valid_schema_and_hides_internal_fields() -> None:
    Draft202012Validator.check_schema(schema())
    finding = schema()["$defs"]["Finding"]["properties"]
    assert {"artifact", "kind", "status", "severity", "case", "row_keys", "examples"} <= set(finding)
    assert not {"current_rows", "candidate_rows", "full_diff", "key_columns"} & set(finding)


def test_a_mode_a_result_validates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    for name, text in (("cur", "id,v\n1,2\n2,3\n"), ("new", "id,v\n1,9\n")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "a.csv").write_text(text)
        (tmp_path / name / "n.txt").write_text(name + "\n")
    declared = tmp_path / "expected.yaml"
    declared.write_text("version: 1\nexpect:\n  - artifact: a.csv\n    kind: changed_cells\n  - artifact: gone.csv\n    kind: extra_file\n")
    out = tmp_path / "r.json"
    result = runner.invoke(
        app,
        ["diff", "--current", "cur", "--candidate", "new", "--expected", str(declared), "--format", "json", "--out", str(out)],
    )
    assert result.exit_code == 1
    data = json.loads(out.read_text())
    Draft202012Validator(schema()).validate(data)
    assert data["verdict"] == "ATTENTION" and {f["status"] for f in data["findings"]} >= {"EXPECTED", "UNEXPECTED", "UNUSED_EXPECTATION"}


def test_a_mode_b_result_validates(project: Path, make_case, tmp_path: Path) -> None:
    make_case()
    assert runner.invoke(app, ["learn", "--runs", "2", "--delay", "0"]).exit_code == 0
    (project / "migrated" / "report.sh").write_text('mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho changed\nexit 2\n')
    out = tmp_path / "r.json"
    assert runner.invoke(app, ["verify", "--json", str(out)]).exit_code == 1
    data = json.loads(out.read_text())
    Draft202012Validator(schema()).validate(data)
    assert data["mode"] == "verify" and data["cases"][0]["status"] == "MISMATCH"


def test_a_broken_result_does_not_validate() -> None:
    bad = {"blindspot_version": "0.1.0", "run_id": "x", "mode": "diff", "verdict": "MAYBE"}
    errors = list(Draft202012Validator(schema()).iter_errors(bad))
    assert errors