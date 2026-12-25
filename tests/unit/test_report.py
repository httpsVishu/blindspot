import json
import re
from datetime import UTC, datetime
from pathlib import Path

from blindspot.compare.csv import compare_csv
from blindspot.compare.findings import Finding
from blindspot.compare.json import compare_json
from blindspot.compare.text import compare_text
from blindspot.config import ArtifactRules, ExpectedFile, RulesFile
from blindspot.expected import classify
from blindspot.report import (
    FOOTER,
    build_report,
    compute_verdict,
    render_json,
    render_md,
    render_report,
    render_term,
    save_full_diffs,
)

CUR = "contract,month,fee,rounding\nCL,2026-12,1.00,0.01\nNG,2026-12,2.00,0.02\nHO,2026-12,3.00,0.03\nZZ,2026-12,4.00,0.04\n"
NEW = "contract,month,fee,rounding\nCL,2026-12,1.50,0.01\nNG,2026-12,2.50,0.02\nHO,2026-12,3.00,0.09\n"
FEE = {
    "artifact": "out/fees.csv",
    "kind": "changed_cells",
    "columns": ["fee"],
    "where": {"contract": ["CL", "NG"]},
}
TOTAL = {"artifact": "out/summary.json", "kind": "changed_values", "paths": ["$.totals.fee"]}


def exp(*entries: dict) -> ExpectedFile:
    return ExpectedFile.model_validate({"version": 1, "change": "Fee update", "expect": list(entries)})


def demo_findings(cur: str = CUR, new: str = NEW) -> list[Finding]:
    found = compare_csv(cur.encode(), new.encode(), artifact="out/fees.csv")
    found += compare_json(b'{"totals":{"fee":6}}', b'{"totals":{"fee":7}}', artifact="out/summary.json")
    return found


def report_for(findings: list[Finding], expected: ExpectedFile | None, **kw):
    match = classify(findings, expected)
    artifacts = kw.pop("artifacts", ["out/fees.csv", "out/summary.json", "out/other.txt"])
    return build_report(artifacts=artifacts, findings=match.findings, expected=expected, used=match.used, **kw)


def test_identical_is_clean() -> None:
    report = build_report(artifacts=["a", "b"], findings=[])
    assert report.verdict == "CLEAN"
    assert (report.summary.artifacts, report.summary.clean) == (2, 2)


def test_declared_change_only_is_expected_only() -> None:
    new = CUR.replace("1.00", "1.50").replace("2.00", "2.50")
    findings = compare_csv(CUR.encode(), new.encode(), artifact="out/fees.csv")
    report = report_for(findings, exp(FEE), artifacts=["out/fees.csv"])
    assert report.verdict == "EXPECTED_ONLY" and report.summary.expected == 1


def test_undeclared_change_is_attention() -> None:
    report = report_for(demo_findings(), exp(FEE, TOTAL))
    assert report.verdict == "ATTENTION"


def test_demo_two_expected_two_attention_zero_unused() -> None:
    report = report_for(demo_findings(), exp(FEE, TOTAL))
    s = report.summary
    assert (s.expected, s.unexpected, s.unknown, s.unused_expectations) == (2, 2, 0, 0)
    assert (s.artifacts, s.clean) == (3, 1)


def test_declared_change_that_did_not_happen_is_unused() -> None:
    findings = compare_csv(CUR.encode(), NEW.encode(), artifact="out/fees.csv")
    report = report_for(findings, exp(FEE, TOTAL), artifacts=["out/fees.csv", "out/summary.json"])
    s = report.summary
    assert s.unused_expectations == 1 and report.verdict == "ATTENTION"
    unused = [f for f in report.findings if f.status == "UNUSED_EXPECTATION"]
    assert unused[0].artifact == "out/summary.json" and unused[0].paths == ["$.totals.fee"]
    assert "expectation 1" in (unused[0].note or "")


def test_no_differences_but_unused_expectation_is_attention() -> None:
    report = report_for([], exp(FEE), artifacts=["out/fees.csv"])
    assert report.verdict == "ATTENTION" and report.summary.unused_expectations == 1


def test_unknown_is_attention() -> None:
    unknown = Finding(artifact="x.bin", kind="binary_diff", status="UNKNOWN")
    assert compute_verdict([unknown]) == "ATTENTION"
    assert build_report(artifacts=["x.bin"], findings=[unknown]).summary.unknown == 1


def test_allow_cosmetic_turns_cosmetic_findings_into_notes() -> None:
    cosmetic = compare_csv(b"id,v\n1,2\n", b"v,id\n2,1\n", artifact="a.csv")
    assert build_report(artifacts=["a.csv"], findings=cosmetic).verdict == "ATTENTION"
    report = build_report(artifacts=["a.csv"], findings=cosmetic, allow_cosmetic=True)
    assert report.verdict == "CLEAN" and report.summary.notes == 1 and report.summary.unexpected == 0


def test_cosmetic_finding_covered_by_expectation_is_expected_not_a_note() -> None:
    cosmetic = compare_csv(b"id,v\n1,2\n", b"v,id\n2,1\n", artifact="a.csv")
    expected = exp({"artifact": "a.csv", "kind": "schema"})
    report = report_for(cosmetic, expected, artifacts=["a.csv"], allow_cosmetic=True)
    assert report.summary.expected == 1 and report.summary.notes == 0
    assert report.verdict == "EXPECTED_ONLY"


def test_findings_are_ordered_attention_expected_notes() -> None:
    cosmetic = compare_csv(b"id,v\n1,2\n", b"v,id\n2,1\n", artifact="a.csv")
    report = report_for(demo_findings() + cosmetic, exp(FEE, TOTAL), allow_cosmetic=True)
    statuses = [f.status for f in report.findings]
    assert statuses == ["UNEXPECTED", "UNEXPECTED", "EXPECTED", "EXPECTED", "UNEXPECTED"]
    assert report.findings[-1].artifact == "a.csv"


def test_run_id_format_and_warning() -> None:
    now = datetime(2026, 12, 20, 10, 15, 2, tzinfo=UTC)
    report = build_report(artifacts=[], findings=[], now=now)
    assert report.run_id == "2026-12-20T10-15-02Z"
    assert report.warnings == ["noise not learned"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d-\d\d-\d\dZ", build_report(artifacts=[], findings=[]).run_id)
    with_rules = build_report(artifacts=[], findings=[], rules=RulesFile())
    assert with_rules.warnings == []


def test_applied_rules_only_those_that_matched() -> None:
    rules = RulesFile(
        artifacts={
            "out/*.csv": ArtifactRules(volatile_columns=["run_id"]),
            "unused.txt": ArtifactRules(order="insensitive"),
        }
    )
    report = build_report(artifacts=["out/a.csv"], findings=[], rules=rules)
    assert list(report.noise_rules) == ["out/*.csv"]


def test_term_report_layout() -> None:
    report = report_for(demo_findings(), exp(FEE, TOTAL))
    text = render_term(report)
    assert text.splitlines()[0] == "Verdict ATTENTION"
    assert "2 expected, 2 unexpected, 0 unknown, 0 unused expectations, 1 of 3 artifacts clean" in text
    assert "Change declared Fee update" in text
    assert text.index("ATTENTION\n") < text.index("EXPECTED 2 collapsed")
    assert "UNEXPECTED out/fees.csv changed_cells [rounding]" in text
    assert "nearest expectation 0 column not listed (rounding)" in text
    assert "UNEXPECTED out/fees.csv missing_rows" in text
    assert "out/fees.csv changed_cells [fee] 2 rows covered by entry 0" in text
    assert "warning noise not learned" in text
    assert text.rstrip().endswith(FOOTER)
    assert "\x1b[" not in text


def test_term_report_keeps_brackets_in_paths_and_color_is_optional() -> None:
    findings = compare_json(b'{"a b":1}', b'{"a b":2}', artifact="s.json")
    report = build_report(artifacts=["s.json"], findings=findings)
    assert "[$['a b']]" in render_term(report)
    assert "\x1b[" in render_term(report, color=True)


def test_markdown_report() -> None:
    report = report_for(demo_findings(), exp(FEE, TOTAL))
    md = render_md(report)
    assert md.startswith("# Blindspot report")
    assert "**Verdict ATTENTION**" in md
    assert md.index("## Attention") < md.index("## Expected") < md.index("## Noise")
    assert "### UNEXPECTED `out/fees.csv` changed_cells [rounding]" in md
    assert "- nearest expectation 0 column not listed (rounding)" in md
    assert "<details><summary>2 expected findings</summary>" in md
    assert "- `out/fees.csv` changed_cells [fee] 2 rows covered by entry 0" in md
    assert "- warning noise not learned" in md
    assert md.rstrip().endswith(f"*{FOOTER}*")


def test_unused_expectation_in_term_and_md() -> None:
    findings = compare_csv(CUR.encode(), NEW.encode(), artifact="out/fees.csv")
    report = report_for(findings, exp(FEE, TOTAL), artifacts=["out/fees.csv", "out/summary.json"])
    assert "UNUSED_EXPECTATION out/summary.json changed_values [$.totals.fee]" in render_term(report)
    assert "### UNUSED_EXPECTATION `out/summary.json` changed_values [$.totals.fee]" in render_md(report)


def test_json_report_is_valid_and_hides_internal_fields() -> None:
    report = report_for(demo_findings(), exp(FEE, TOTAL))
    data = json.loads(render_json(report))
    assert data["verdict"] == "ATTENTION" and data["mode"] == "diff"
    assert data["summary"]["unexpected"] == 2
    first = data["findings"][0]
    assert {"artifact", "kind", "status", "severity", "row_count", "examples"} <= set(first)
    assert "current_rows" not in first and "full_diff" not in first
    assert render_report(report, "json") == render_json(report)


def test_full_diff_is_saved_and_mentioned(tmp_path: Path) -> None:
    findings = compare_text(b"a\nb\n", b"a\nc\n", artifact="logs/run.txt")
    report = build_report(artifacts=["logs/run.txt"], findings=findings)
    written = save_full_diffs(report, tmp_path / ".blindspot")
    assert written == [tmp_path / ".blindspot" / "runs" / report.run_id / "logs/run.txt.diff"]
    assert "-b" in written[0].read_text() and "+c" in written[0].read_text()
    assert f"full diff in .blindspot/runs/{report.run_id}/logs/run.txt.diff" in render_term(report)
    assert save_full_diffs(build_report(artifacts=[], findings=[]), tmp_path / "x") == []

# ------------------------------------------------------------------------ Mode B

from blindspot.report import (  # noqa: E402
    CaseResult,
    Report,
    load_latest_result,
    render_html,
    save_result,
)


def cases(*statuses: str) -> list[CaseResult]:
    return [CaseResult(id=f"case{i:06d}", name=f"n{i}", status=s) for i, s in enumerate(statuses)]  # type: ignore[arg-type]


def test_mode_b_verdicts_without_an_expected_file() -> None:
    ok = build_report(mode="verify", artifacts=["a/stdout"], findings=[], cases=cases("MATCH", "OLD_UNSTABLE"))
    assert ok.verdict == "PASS"
    bad = Finding(artifact="stdout", kind="text_lines", case="case000000")
    assert build_report(mode="verify", artifacts=["case000000/stdout"], findings=[bad], cases=cases("MISMATCH")).verdict == "FAIL"
    assert build_report(mode="verify", artifacts=[], findings=[], cases=cases("MATCH", "NEW_TIMEOUT")).verdict == "FAIL"
    assert build_report(mode="verify", artifacts=[], findings=[], cases=cases("ERROR")).verdict == "FAIL"


def test_mode_b_verdicts_with_an_expected_file() -> None:
    expected = ExpectedFile.model_validate({"version": 1, "expect": [{"artifact": "stdout", "kind": "text_lines"}]})
    finding = Finding(artifact="stdout", kind="text_lines", case="case000000")
    covered = classify([finding], expected)
    report = build_report(mode="verify", artifacts=["case000000/stdout"], findings=covered.findings,
                          expected=expected, used=covered.used, cases=cases("MATCH"))
    assert report.verdict == "EXPECTED_ONLY"
    timed = build_report(mode="verify", artifacts=[], findings=[], expected=None, cases=cases("NEW_TIMEOUT"))
    assert timed.verdict == "FAIL"
    both = build_report(mode="verify", artifacts=["case000000/stdout"], findings=covered.findings,
                        expected=expected, used=covered.used, cases=cases("NEW_TIMEOUT"))
    assert both.verdict == "ATTENTION"


def test_artifacts_are_counted_per_case() -> None:
    finding = Finding(artifact="stdout", kind="text_lines", case="c1")
    report = build_report(mode="verify", artifacts=["c1/stdout", "c2/stdout"], findings=[finding], cases=cases("MISMATCH", "MATCH"))
    assert (report.summary.artifacts, report.summary.clean) == (2, 1)


def test_cases_show_in_every_format() -> None:
    finding = Finding(artifact="stdout", kind="text_lines", case="case000000")
    report = build_report(mode="verify", artifacts=["case000000/stdout"], findings=[finding],
                          cases=cases("MISMATCH", "OLD_UNSTABLE"))
    term = render_term(report)
    assert "CASES 2 cases, 1 MISMATCH, 1 OLD_UNSTABLE" in term
    assert "  MISMATCH case000000 n0" in term and "case case000000" in term
    assert "UNEXPECTED stdout text_lines (case case000000)" in term
    md = render_md(report)
    assert "## Cases" in md and "- MISMATCH `case000000` n0" in md and "(case case000000)" in md
    html = render_html(report)
    assert "<h2>Cases</h2>" in html and "2 cases, 1 MISMATCH, 1 OLD_UNSTABLE" in html
    assert "<code>case000000</code>" in html


def test_save_and_load_the_latest_result(tmp_path: Path) -> None:
    older = build_report(artifacts=[], findings=[], now=datetime(2026, 1, 1, tzinfo=UTC))
    newer = build_report(mode="verify", artifacts=[], findings=[], cases=cases("MATCH"), now=datetime(2026, 2, 1, tzinfo=UTC))
    save_result(older, tmp_path)
    path = save_result(newer, tmp_path)
    assert path == tmp_path / "runs" / "2026-02-01T00-00-00Z" / "result.json"
    loaded = load_latest_result(tmp_path)
    assert isinstance(loaded, Report) and loaded.mode == "verify" and loaded.cases[0].status == "MATCH"
    from blindspot.config import ConfigError
    import pytest
    with pytest.raises(ConfigError, match="no earlier run"):
        load_latest_result(tmp_path / "empty")


def test_full_diffs_of_different_cases_do_not_overwrite_each_other(tmp_path: Path) -> None:
    from blindspot.report import diff_path

    findings = [
        compare_text(b"a\nb\n", b"a\nX\n", artifact="stdout")[0].model_copy(update={"case": "c1"}),
        compare_text(b"a\nb\n", b"a\nY\n", artifact="stdout")[0].model_copy(update={"case": "c2"}),
    ]
    report = build_report(mode="verify", artifacts=["c1/stdout", "c2/stdout"], findings=findings)
    written = save_full_diffs(report, tmp_path)
    assert [p.parent.name for p in written] == ["c1", "c2"]
    assert "+X" in written[0].read_text() and "+Y" in written[1].read_text()
    assert diff_path("run", "stdout", "c1") == ".blindspot/runs/run/c1/stdout.diff"
    assert diff_path("run", "stdout") == ".blindspot/runs/run/stdout.diff"
