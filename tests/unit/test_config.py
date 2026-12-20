from pathlib import Path

import pytest

from blindspot.config import ConfigError, load_expected, load_manifest, load_rules

MANIFEST = """\
version: 1
name: fee-pipeline
old:
  cmd: ["perl", "legacy/report.pl"]
new:
  cmd: ["python3", "migrated/report.py"]
  editable: ["migrated/report.py"]
inputs:
  - "config/*.ini"
outputs:
  - "out/*.csv"
  - "out/*.json"
env:
  pass: ["PATH"]
  set:
    TZ: "UTC"
    LC_ALL: "C.UTF-8"
timeout_s: 60
learn:
  runs: 3
  delay_s: 1.1
compare:
  stdout: text
  stderr: ignore
  exit_code: exact
  files:
    "out/*.csv":
      format: csv
      key: auto
      float_tol: { abs: 1.0e-9, rel: 1.0e-6 }
    "out/*.json":
      format: json
"""

EXPECTED = """\
version: 1
change: "Fee table update for contract group X"
expect:
  - artifact: "out/fees.csv"
    kind: changed_cells
    columns: ["fee"]
    where: { contract: ["CL", "NG"] }
    max_rows: 40
  - artifact: "out/fees.csv"
    kind: extra_rows
    max_rows: 5
  - artifact: "out/summary.json"
    kind: changed_values
    paths: ["$.totals.fee"]
"""

RULES = """\
version: 1
artifacts:
  stdout:
    masks: ["iso_timestamp", "tmp_path"]
    order: sensitive
  "out/*.csv":
    volatile_columns: ["run_id"]
    order: insensitive
    float_tol: { abs: 1.0e-9, rel: 1.0e-6 }
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "f.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_manifest_spec_example(tmp_path: Path) -> None:
    m = load_manifest(write(tmp_path, MANIFEST))
    assert m.name == "fee-pipeline"
    assert m.old is not None and m.old.cmd == ["perl", "legacy/report.pl"]
    assert m.new is not None and m.new.editable == ["migrated/report.py"]
    assert m.env.pass_ == ["PATH"]
    assert m.env.set_ == {"TZ": "UTC", "LC_ALL": "C.UTF-8"}
    assert m.learn.runs == 3 and m.learn.delay_s == 1.1
    csv_rule = m.compare.files["out/*.csv"]
    assert csv_rule.format == "csv" and csv_rule.key == "auto"
    assert csv_rule.float_tol is not None
    assert csv_rule.float_tol.abs_ == 1.0e-9 and csv_rule.float_tol.rel == 1.0e-6


def test_manifest_mode_a_only_needs_compare(tmp_path: Path) -> None:
    m = load_manifest(write(tmp_path, "compare:\n  files:\n    'a.json': {format: json}\n"))
    assert m.old is None and m.new is None
    assert m.compare.stderr == "ignore" and m.compare.exit_code == "exact"
    with pytest.raises(ConfigError):
        m.require_old()
    with pytest.raises(ConfigError):
        m.require_new()


def test_manifest_declared_key_list(tmp_path: Path) -> None:
    text = "compare:\n  files:\n    'a.csv': {format: csv, key: [id, day], header: false}\n"
    rule = load_manifest(write(tmp_path, text)).compare.files["a.csv"]
    assert rule.key == ["id", "day"] and rule.header is False


def test_unknown_key_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="bogus"):
        load_manifest(write(tmp_path, "bogus: 1\n"))


def test_learn_runs_minimum_is_two(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_manifest(write(tmp_path, "learn: {runs: 1}\n"))


def test_missing_and_empty_and_bad_yaml(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_manifest(tmp_path / "nope.yaml")
    with pytest.raises(ConfigError, match="empty"):
        load_manifest(write(tmp_path, ""))
    with pytest.raises(ConfigError, match="invalid YAML"):
        load_manifest(write(tmp_path, "a: [unclosed\n"))
    with pytest.raises(ConfigError, match="mapping"):
        load_manifest(write(tmp_path, "- a\n- b\n"))


def test_expected_spec_example(tmp_path: Path) -> None:
    e = load_expected(write(tmp_path, EXPECTED))
    assert e.change == "Fee table update for contract group X"
    assert len(e.expect) == 3
    first = e.expect[0]
    assert first.kind == "changed_cells" and first.columns == ["fee"]
    assert first.where == {"contract": ["CL", "NG"]} and first.max_rows == 40
    assert e.expect[2].paths == ["$.totals.fee"]


def test_expected_rejects_unknown_kind(tmp_path: Path) -> None:
    text = "expect:\n  - {artifact: a.csv, kind: made_up}\n"
    with pytest.raises(ConfigError, match="kind"):
        load_expected(write(tmp_path, text))


def test_rules_spec_example(tmp_path: Path) -> None:
    r = load_rules(write(tmp_path, RULES))
    assert r.artifacts["stdout"].masks == ["iso_timestamp", "tmp_path"]
    csv_rules = r.artifacts["out/*.csv"]
    assert csv_rules.order == "insensitive" and csv_rules.volatile_columns == ["run_id"]
    assert csv_rules.float_tol is not None and csv_rules.float_tol.rel == 1.0e-6