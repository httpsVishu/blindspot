from blindspot.compare.csv import compare_csv
from blindspot.compare.findings import Finding
from blindspot.compare.json import compare_json
from blindspot.compare.text import compare_text
from blindspot.config import ExpectedFile
from blindspot.expected import classify

CUR = "contract,month,fee,rounding\nCL,2026-12,1.00,0.01\nNG,2026-12,2.00,0.02\nHO,2026-12,3.00,0.03\n"


def exp(*entries: dict) -> ExpectedFile:
    return ExpectedFile.model_validate({"version": 1, "expect": list(entries)})


def csv(cur: str, new: str, artifact: str = "out/fees.csv") -> list[Finding]:
    return compare_csv(cur.encode(), new.encode(), artifact=artifact)


FEE = {
    "artifact": "out/fees.csv",
    "kind": "changed_cells",
    "columns": ["fee"],
    "where": {"contract": ["CL", "NG"]},
    "max_rows": 40,
}


def test_declared_change_inside_bounds_is_expected() -> None:
    new = CUR.replace("1.00", "1.50").replace("2.00", "2.50")
    result = classify(csv(CUR, new), exp(FEE))
    (f,) = result.findings
    assert f.status == "EXPECTED" and result.used == {0}
    assert f.nearest_expectation is not None
    assert (f.nearest_expectation.index, f.nearest_expectation.reason) == (0, "covered")


def test_change_outside_where_filter_is_unexpected() -> None:
    new = CUR.replace("1.00", "1.50").replace("3.00", "3.50")
    (f,) = classify(csv(CUR, new), exp(FEE)).findings
    assert f.status == "UNEXPECTED"
    assert f.nearest_expectation is not None
    assert f.nearest_expectation.reason == "1 row(s) outside where filter on contract"


def test_change_above_cap_is_unexpected() -> None:
    new = CUR.replace("1.00", "1.50").replace("2.00", "2.50")
    (f,) = classify(csv(CUR, new), exp({**FEE, "max_rows": 1})).findings
    assert f.status == "UNEXPECTED"
    assert f.nearest_expectation is not None
    assert f.nearest_expectation.reason == "2 rows is above the cap of 1"


def test_undeclared_change_is_unexpected() -> None:
    new = CUR.replace("0.01", "0.09")
    (f,) = classify(csv(CUR, new), exp(FEE)).findings
    assert f.status == "UNEXPECTED"
    assert f.nearest_expectation is not None
    assert f.nearest_expectation.reason == "column not listed (rounding)"


def test_no_entry_for_artifact_gives_no_nearest() -> None:
    new = CUR.replace("1.00", "1.50")
    (f,) = classify(csv(CUR, new, "other.csv"), exp(FEE)).findings
    assert f.status == "UNEXPECTED" and f.nearest_expectation is None


def test_demo_two_expected_two_attention() -> None:
    cur = CUR + "ZZ,2026-12,4.00,0.04\n"
    new = (
        CUR.replace("1.00", "1.50").replace("2.00", "2.50").replace("0.03", "0.04")
    )
    findings = csv(cur, new)
    findings += compare_json(b'{"totals": {"fee": 6}}', b'{"totals": {"fee": 7}}', artifact="out/summary.json")
    entries = [
        FEE,
        {"artifact": "out/summary.json", "kind": "changed_values", "paths": ["$.totals.fee"]},
    ]
    result = classify(findings, exp(*entries))
    statuses = sorted(f.status for f in result.findings)
    assert statuses == ["EXPECTED", "EXPECTED", "UNEXPECTED", "UNEXPECTED"]
    assert result.used == {0, 1}


def test_unused_expectations_are_reported_through_used() -> None:
    new = CUR.replace("1.00", "1.50")
    result = classify(csv(CUR, new), exp(FEE, {"artifact": "out/fees.csv", "kind": "extra_rows"}))
    assert result.used == {0}


def test_unknown_is_left_alone() -> None:
    f = Finding(artifact="out/fees.csv", kind="binary_diff", status="UNKNOWN")
    (out,) = classify([f], exp(FEE)).findings
    assert out.status == "UNKNOWN" and out.nearest_expectation is None


def test_artifact_glob_and_kind_mismatch_reason() -> None:
    new = CUR.replace("1.00", "1.50")
    entry = {"artifact": "out/*.csv", "kind": "extra_rows"}
    (f,) = classify(csv(CUR, new), exp(entry)).findings
    assert f.status == "UNEXPECTED" and f.nearest_expectation is not None
    assert f.nearest_expectation.reason == "kind changed_cells not allowed, entry expects extra_rows"
    entry2 = {"artifact": "out/*.csv", "kind": "changed_cells"}
    (g,) = classify(csv(CUR, new), exp(entry2)).findings
    assert g.status == "EXPECTED"


def test_json_paths_are_a_subset_check() -> None:
    findings = compare_json(b'{"a":1,"b":2}', b'{"a":9,"b":8}', artifact="s.json")
    entry = {"artifact": "s.json", "kind": "changed_values", "paths": ["$.a"]}
    a, b = classify(findings, exp(entry)).findings
    assert a.status == "EXPECTED" and b.status == "UNEXPECTED"
    assert b.nearest_expectation is not None and b.nearest_expectation.reason == "path not listed ($.b)"


def test_extra_rows_where_uses_candidate_rows() -> None:
    new = CUR + "ZZ,2026-12,9,9\n"
    entry = {"artifact": "out/fees.csv", "kind": "extra_rows", "where": {"contract": ["ZZ"]}}
    (f,) = classify(csv(CUR, new), exp(entry)).findings
    assert f.status == "EXPECTED"
    other = {"artifact": "out/fees.csv", "kind": "extra_rows", "where": {"contract": ["QQ"]}}
    (g,) = classify(csv(CUR, new), exp(other)).findings
    assert g.status == "UNEXPECTED"


def test_cap_counts_distinct_rows_across_columns() -> None:
    new = CUR.replace("1.00", "1.5").replace("2.00", "2.5").replace("3.00", "3.5")
    new = new.replace("0.01", "0.5").replace("0.02", "0.6").replace("0.03", "0.7")
    entry = {"artifact": "out/fees.csv", "kind": "changed_cells", "columns": ["fee", "rounding"]}
    ok = classify(csv(CUR, new), exp({**entry, "max_rows": 3})).findings
    assert [f.status for f in ok] == ["EXPECTED", "EXPECTED"]
    over = classify(csv(CUR, new), exp({**entry, "max_rows": 2})).findings
    assert [f.status for f in over] == ["UNEXPECTED", "UNEXPECTED"]


def test_cap_applies_per_artifact() -> None:
    findings = csv("id,v\n1,1\n", "id,v\n1,2\n", "out/a.csv") + csv("id,v\n1,1\n", "id,v\n1,2\n", "out/b.csv")
    entry = {"artifact": "out/*.csv", "kind": "changed_cells", "max_rows": 1}
    assert [f.status for f in classify(findings, exp(entry)).findings] == ["EXPECTED", "EXPECTED"]


def test_max_lines() -> None:
    findings = compare_text(b"a\nb\nc\n", b"x\ny\nz\n", artifact="log.txt")
    entry = {"artifact": "log.txt", "kind": "text_lines"}
    assert classify(findings, exp({**entry, "max_lines": 3})).findings[0].status == "EXPECTED"
    (f,) = classify(findings, exp({**entry, "max_lines": 2})).findings
    assert f.status == "UNEXPECTED" and f.nearest_expectation is not None
    assert f.nearest_expectation.reason == "3 lines is above the cap of 2"


def test_where_needs_row_data() -> None:
    findings = compare_json(b'{"a":1}', b'{"a":2}', artifact="s.json")
    entry = {"artifact": "s.json", "kind": "changed_values", "where": {"x": ["1"]}}
    (f,) = classify(findings, exp(entry)).findings
    assert f.status == "UNEXPECTED" and f.nearest_expectation is not None
    assert f.nearest_expectation.reason == "where filter needs row data"


def test_nearest_is_the_entry_that_got_furthest() -> None:
    new = CUR.replace("0.01", "0.09")
    wrong_kind = {"artifact": "out/fees.csv", "kind": "extra_rows"}
    wrong_column = {"artifact": "out/fees.csv", "kind": "changed_cells", "columns": ["fee"]}
    (f,) = classify(csv(CUR, new), exp(wrong_kind, wrong_column)).findings
    assert f.nearest_expectation is not None and f.nearest_expectation.index == 1


def test_first_matching_entry_claims_the_finding() -> None:
    new = CUR.replace("1.00", "1.50")
    first = {"artifact": "out/fees.csv", "kind": "changed_cells"}
    second = {"artifact": "out/fees.csv", "kind": "changed_cells", "columns": ["fee"]}
    result = classify(csv(CUR, new), exp(first, second))
    assert result.used == {0}


def test_no_expected_file_leaves_findings_unchanged() -> None:
    findings = csv(CUR, CUR.replace("1.00", "1.50"))
    result = classify(findings, None)
    assert result.findings == findings and result.used == set()
    assert classify(findings, exp()).findings == findings


def test_input_findings_are_not_mutated() -> None:
    findings = csv(CUR, CUR.replace("1.00", "1.50"))
    classify(findings, exp({"artifact": "out/fees.csv", "kind": "changed_cells"}))
    assert findings[0].status == "UNEXPECTED" and findings[0].nearest_expectation is None