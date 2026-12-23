from pathlib import Path

from blindspot.compare.findings import Finding
from blindspot.config import ExpectedFile, load_expected
from blindspot.diff import diff_folders
from blindspot.draft import (
    CHANGE_PLACEHOLDER,
    MAX_WHERE_VALUES,
    draft_expected,
    render_expected_yaml,
)
from blindspot.expected import classify
from blindspot.report import build_report


def put(root: Path, rel: str, data: str | bytes) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)


def findings_for(tmp_path: Path, cur: dict, new: dict) -> tuple[list[Finding], list[str]]:
    for name, files in (("cur", cur), ("new", new)):
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
        for rel, data in files.items():
            put(tmp_path / name, rel, data)
    result = diff_folders(tmp_path / "cur", tmp_path / "new")
    return result.findings, result.artifacts


CUR = {
    "fees.csv": "id,fee,tax\n1,1.0,0.1\n2,2.0,0.2\n3,3.0,0.3\n",
    "s.json": '{"a": 1, "b": 2}',
    "log.txt": "a\nb\n",
    "ws.txt": "a \n",
    "ord.txt": "a\nb\n",
    "gone.txt": "x\n",
    "cols.csv": "id,v\n1,2\n",
    "cols2.csv": "id,v,w\n1,2,3\n",
}
NEW = {
    "fees.csv": "id,fee,tax\n1,1.5,0.1\n2,2.5,0.9\n4,4.0,0.4\n",
    "s.json": '{"a": 9, "b": 2, "c": 3}',
    "log.txt": "a\nc\n",
    "ws.txt": "a\n",
    "ord.txt": "b\na\n",
    "new.txt": "y\n",
    "cols.csv": "v,id\n2,1\n",
    "cols2.csv": "id,v\n1,2\n",
}


def test_every_kind_is_drafted_and_the_draft_covers_the_diff(tmp_path: Path) -> None:
    findings, artifacts = findings_for(tmp_path, CUR, NEW)
    draft = draft_expected(findings)
    assert draft.skipped == []
    assert len(draft.expected.expect) == len(findings)
    match = classify(findings, draft.expected)
    assert [f.status for f in match.findings] == ["EXPECTED"] * len(findings)
    assert match.used == set(range(len(findings)))
    report = build_report(artifacts=artifacts, findings=match.findings, expected=draft.expected, used=match.used)
    assert report.verdict == "EXPECTED_ONLY" and report.summary.unused_expectations == 0


def test_entries_use_the_tightest_bounds(tmp_path: Path) -> None:
    findings, _ = findings_for(tmp_path, CUR, NEW)
    entries = {(e.artifact, e.kind, tuple(e.columns or ())): e for e in draft_expected(findings).expected.expect}
    fee = entries[("fees.csv", "changed_cells", ("fee",))]
    assert fee.where == {"id": ["1", "2"]} and fee.max_rows == 2
    tax = entries[("fees.csv", "changed_cells", ("tax",))]
    assert tax.where == {"id": ["2"]} and tax.max_rows == 1
    assert entries[("fees.csv", "missing_rows", ())].where == {"id": ["3"]}
    extra = entries[("fees.csv", "extra_rows", ())]
    assert extra.where == {"id": ["4"]} and extra.max_rows == 1
    paths = sorted(e.paths[0] for e in draft_expected(findings).expected.expect if e.paths)
    assert paths == ["$.a", "$.c"]
    text = entries[("log.txt", "text_lines", ())]
    assert text.max_lines == 1
    schema = entries[("cols2.csv", "schema", ("w",))]
    assert schema.kind == "schema"
    cosmetic = entries[("cols.csv", "schema", ())]
    assert cosmetic.columns is None
    kinds = {e.kind for e in draft_expected(findings).expected.expect if e.artifact in ("gone.txt", "new.txt")}
    assert kinds == {"missing_file", "extra_file"}


def test_whitespace_and_order_findings_are_drafted_as_text_lines(tmp_path: Path) -> None:
    findings, _ = findings_for(tmp_path, {"ws.txt": "a \n", "ord.txt": "a\nb\n"}, {"ws.txt": "a\n", "ord.txt": "b\na\n"})
    assert {f.kind for f in findings} == {"whitespace_only", "order_only"}
    expect = draft_expected(findings).expected.expect
    assert {e.kind for e in expect} == {"text_lines"}
    assert all(f.status == "EXPECTED" for f in classify(findings, draft_expected(findings).expected).findings)


def test_unknown_findings_are_skipped_and_listed(tmp_path: Path) -> None:
    findings, _ = findings_for(
        tmp_path, {"x.bin": b"\x00\x01", "a.txt": "a\n"}, {"x.bin": b"\x00\x02", "a.txt": "b\n"}
    )
    draft = draft_expected(findings)
    assert [f.artifact for f in draft.skipped] == ["x.bin"]
    assert [e.artifact for e in draft.expected.expect] == ["a.txt"]


def test_no_key_means_no_where_filter(tmp_path: Path) -> None:
    findings, _ = findings_for(tmp_path, {"d.csv": "a,b\n1,x\n1,x\n"}, {"d.csv": "a,b\n1,x\n"})
    (entry,) = draft_expected(findings).expected.expect
    assert entry.kind == "missing_rows" and entry.where is None and entry.max_rows == 1


def test_a_key_column_with_too_many_values_is_left_out(tmp_path: Path) -> None:
    rows = MAX_WHERE_VALUES + 5
    cur = "id,grp,v\n" + "".join(f"{i},{'a' if i % 2 else 'b'},1\n" for i in range(rows))
    new = cur.replace(",1\n", ",2\n")
    findings, _ = findings_for(tmp_path, {"t.csv": cur}, {"t.csv": new})
    (entry,) = draft_expected(findings).expected.expect
    assert entry.where is None and entry.max_rows == rows
    classify_result = classify(findings, draft_expected(findings).expected)
    assert classify_result.findings[0].status == "EXPECTED"


def test_yaml_is_short_readable_and_round_trips(tmp_path: Path) -> None:
    cur = {"d.csv": "day,v\n2026-12-21,1\n2026-12-22,2\n"}
    new = {"d.csv": "day,v\n2026-12-21,5\n2026-12-22,2\n"}
    findings, _ = findings_for(tmp_path, cur, new)
    draft = draft_expected(findings)
    text = render_expected_yaml(draft.expected)
    assert text.startswith("# Drafted by blindspot expect --from-diff.")
    assert f'change: "{CHANGE_PLACEHOLDER}"' in text
    assert '    where: {"day": ["2026-12-21"]}' in text
    path = tmp_path / "expected.yaml"
    path.write_text(text)
    assert load_expected(path) == draft.expected


def test_empty_draft_is_valid_yaml(tmp_path: Path) -> None:
    text = render_expected_yaml(draft_expected([]).expected)
    path = tmp_path / "expected.yaml"
    path.write_text(text)
    assert load_expected(path) == ExpectedFile(change=CHANGE_PLACEHOLDER, expect=[])
    assert "expect: []" in text


def test_a_change_beyond_the_draft_is_still_flagged(tmp_path: Path) -> None:
    findings, _ = findings_for(tmp_path / "one", {"t.csv": "id,v\n1,1\n2,2\n"}, {"t.csv": "id,v\n1,9\n2,2\n"})
    drafted = draft_expected(findings).expected
    later, _ = findings_for(
        tmp_path / "two", {"t.csv": "id,v\n1,1\n2,2\n"}, {"t.csv": "id,v\n1,9\n2,7\n"}
    )
    (finding,) = classify(later, drafted).findings
    assert finding.status == "UNEXPECTED"
    assert finding.nearest_expectation is not None
    assert "outside where filter" in finding.nearest_expectation.reason or "above the cap" in finding.nearest_expectation.reason


def test_text_lines_entry_covers_whitespace_and_order_kinds() -> None:
    expected = ExpectedFile.model_validate(
        {"version": 1, "expect": [{"artifact": "a.txt", "kind": "text_lines", "max_lines": 5}]}
    )
    for kind in ("whitespace_only", "order_only", "text_lines"):
        finding = Finding(artifact="a.txt", kind=kind, line_count=2)  # type: ignore[arg-type]
        assert classify([finding], expected).findings[0].status == "EXPECTED"
    other = Finding(artifact="a.txt", kind="changed_values", paths=["$.a"])
    assert classify([other], expected).findings[0].status == "UNEXPECTED"