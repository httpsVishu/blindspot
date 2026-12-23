import filecmp
import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from blindspot.config import load_expected, load_manifest
from blindspot.diff import diff_folders
from blindspot.expected import classify
from blindspot.learn import learn_noise
from blindspot.report import Report, build_report

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "fee-table"
FOLDERS = ["current_a", "current_b", "candidate", "candidate_stale_summary"]


def load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("fee_table_generate", EXAMPLE / "generate.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(candidate: str, *, with_rules: bool) -> Report:
    manifest = load_manifest(EXAMPLE / "blindspot.yaml")
    expected = load_expected(EXAMPLE / "expected.yaml")
    rules = learn_noise([EXAMPLE / "current_a", EXAMPLE / "current_b"], manifest).rules
    chosen = rules if with_rules else None
    result = diff_folders(EXAMPLE / "current_a", EXAMPLE / candidate, manifest=manifest, rules=chosen)
    match = classify(result.findings, expected)
    return build_report(
        artifacts=result.artifacts,
        findings=match.findings,
        expected=expected,
        used=match.used,
        rules=chosen,
    )


def test_committed_data_matches_the_generator(tmp_path: Path) -> None:
    load_generator().main(tmp_path)
    for folder in FOLDERS:
        for name in ("fees.csv", "summary.json"):
            assert filecmp.cmp(tmp_path / folder / name, EXAMPLE / folder / name, shallow=False)


def test_table_has_about_200_rows() -> None:
    assert len((EXAMPLE / "current_a" / "fees.csv").read_text().splitlines()) == 201
    assert len((EXAMPLE / "candidate" / "fees.csv").read_text().splitlines()) == 200


def test_noise_is_learned_without_unstable_items() -> None:
    manifest = load_manifest(EXAMPLE / "blindspot.yaml")
    result = learn_noise([EXAMPLE / "current_a", EXAMPLE / "current_b"], manifest)
    assert result.unstable == []
    assert result.rules.artifacts["fees.csv"].volatile_columns == ["run_id"]
    assert result.rules.artifacts["summary.json"].masks == ["iso_timestamp"]


def test_without_noise_rules_the_report_drowns() -> None:
    s = run("candidate", with_rules=False).summary
    assert (s.expected, s.unexpected, s.unused_expectations) == (2, 4, 0)


def test_first_run_two_expected_two_attention_zero_unused() -> None:
    report = run("candidate", with_rules=True)
    s = report.summary
    assert (s.expected, s.unexpected, s.unknown, s.unused_expectations) == (2, 2, 0, 0)
    assert report.verdict == "ATTENTION"
    attention = {(f.kind, tuple(f.columns)) for f in report.findings if f.status == "UNEXPECTED"}
    assert attention == {("changed_cells", ("billed",)), ("missing_rows", ())}
    declared = next(f for f in report.findings if f.status == "EXPECTED" and f.columns == ["fee"])
    assert declared.row_count == 20
    dropped = next(f for f in report.findings if f.kind == "missing_rows")
    assert dropped.row_keys == ["HG|2026-07"]


def test_second_run_shows_the_unused_expectation() -> None:
    report = run("candidate_stale_summary", with_rules=True)
    s = report.summary
    assert (s.expected, s.unexpected, s.unused_expectations) == (1, 2, 1)
    unused = [f for f in report.findings if f.status == "UNUSED_EXPECTATION"]
    assert unused[0].artifact == "summary.json" and unused[0].paths == ["$.totals.fee"]


def test_a_second_current_run_is_clean_with_the_learned_rules() -> None:
    manifest = load_manifest(EXAMPLE / "blindspot.yaml")
    rules = learn_noise([EXAMPLE / "current_a", EXAMPLE / "current_b"], manifest).rules
    result = diff_folders(EXAMPLE / "current_a", EXAMPLE / "current_b", manifest=manifest, rules=rules)
    assert result.findings == []


@pytest.mark.parametrize("folder", FOLDERS)
def test_every_folder_has_both_files(folder: str) -> None:
    assert (EXAMPLE / folder / "fees.csv").is_file() and (EXAMPLE / folder / "summary.json").is_file()