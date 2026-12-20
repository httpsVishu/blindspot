import pytest

from blindspot.compare.csv import compare_csv, detect_key
from blindspot.config import ArtifactRules, ConfigError, FloatTol

CUR = "contract,month,fee,rounding\nCL,2026-12,1.00,0.01\nNG,2026-12,2.00,0.02\nHO,2026-12,3.00,0.03\n"


def run(cur: str, new: str, **kw):
    return compare_csv(cur.encode(), new.encode(), artifact="out/fees.csv", **kw)


def test_identical() -> None:
    assert run(CUR, CUR) == []


def test_changed_cells_are_split_per_column() -> None:
    new = CUR.replace("CL,2026-12,1.00,0.01", "CL,2026-12,1.50,0.01").replace(
        "NG,2026-12,2.00,0.02", "NG,2026-12,2.50,0.05"
    )
    fee, rounding = run(CUR, new)
    assert (fee.kind, fee.columns, fee.row_count) == ("changed_cells", ["fee"], 2)
    assert fee.row_keys == ["CL", "NG"]
    assert fee.max_abs_diff == pytest.approx(0.5)
    assert rounding.columns == ["rounding"] and rounding.row_count == 1
    assert rounding.max_abs_diff == pytest.approx(0.03)
    assert fee.current_rows[0]["contract"] == "CL" and fee.candidate_rows[0]["fee"] == "1.50"
    assert fee.examples[0].current == "1.00" and fee.examples[0].candidate == "1.50"


def test_missing_and_extra_rows() -> None:
    new = "contract,month,fee,rounding\nCL,2026-12,1.00,0.01\nNG,2026-12,2.00,0.02\nZZ,2026-12,9,9\n"
    missing, extra = run(CUR, new)
    assert (missing.kind, missing.row_count, missing.row_keys) == ("missing_rows", 1, ["HO"])
    assert missing.current_rows[0]["fee"] == "3.00" and missing.candidate_rows == []
    assert (extra.kind, extra.row_keys) == ("extra_rows", ["ZZ"])
    assert extra.candidate_rows[0]["fee"] == "9"


def test_row_order_alone_is_not_a_finding() -> None:
    lines = CUR.splitlines()
    shuffled = "\n".join([lines[0], lines[3], lines[1], lines[2]]) + "\n"
    assert run(CUR, shuffled) == []


def test_tolerance_either_abs_or_rel() -> None:
    new = CUR.replace("1.00", "1.0000001")
    assert run(CUR, new, float_tol=FloatTol(rel=1e-6)) == []
    assert run(CUR, new, float_tol=FloatTol(abs_=1e-6)) == []
    assert len(run(CUR, new, float_tol=FloatTol(rel=1e-9))) == 1
    assert len(run(CUR, new)) == 1


def test_rules_tolerance_overrides_config() -> None:
    new = CUR.replace("1.00", "1.0000001")
    rules = ArtifactRules(float_tol=FloatTol(rel=1e-6))
    assert run(CUR, new, float_tol=FloatTol(), rules=rules) == []


def test_nan_equals_nan_and_spaces_stripped() -> None:
    assert run("id,v\n1,nan\n", "id,v\n1,NaN\n") == []
    assert run("id,v\n1,a\n", "id,v\n1, a \n") == []
    assert len(run("id,v\n1,nan\n", "id,v\n1,2\n")) == 1


def test_column_order_only_is_cosmetic_schema() -> None:
    new = "month,contract,fee,rounding\n2026-12,CL,1.00,0.01\n2026-12,NG,2.00,0.02\n2026-12,HO,3.00,0.03\n"
    (f,) = run(CUR, new)
    assert f.kind == "schema" and f.severity == "cosmetic"


def test_missing_and_extra_columns_are_semantic_schema() -> None:
    new = "contract,month,fee,extra\nCL,2026-12,1.00,x\nNG,2026-12,2.00,x\nHO,2026-12,3.00,x\n"
    (f,) = run(CUR, new)
    assert f.kind == "schema" and f.severity == "semantic"
    assert f.columns == ["rounding", "extra"]


def test_other_changes_still_found_when_columns_differ() -> None:
    new = "contract,month,fee\nCL,2026-12,9.00\nNG,2026-12,2.00\nHO,2026-12,3.00\n"
    kinds = [f.kind for f in run(CUR, new)]
    assert kinds == ["schema", "changed_cells"]


def test_detect_key() -> None:
    assert detect_key([["a", "1"], ["b", "1"]], 2) == [0]
    assert detect_key([["a", "1"], ["a", "2"]], 2) == [0, 1]
    assert detect_key([["a", "1", "x"], ["a", "1", "y"]], 3) == [0, 1, 2]
    assert detect_key([["a", "1", "x", "p"], ["a", "1", "x", "p"]], 4) is None


def test_auto_key_uses_two_leading_columns() -> None:
    cur = "c,m,fee\nCL,1,1\nCL,2,2\n"
    new = "c,m,fee\nCL,1,1\nCL,2,5\n"
    (f,) = run(cur, new)
    assert f.row_keys == ["CL|2"]


def test_no_key_falls_back_to_multiset() -> None:
    cur = "a,b\n1,x\n1,x\n2,y\n"
    assert run(cur, "a,b\n2,y\n1,x\n1,x\n") == []
    missing, extra = run(cur, "a,b\n1,x\n2,y\n2,z\n")
    assert missing.kind == "missing_rows" and missing.row_count == 1
    assert extra.kind == "extra_rows" and extra.row_count == 1


def test_volatile_columns_ignored() -> None:
    cur = "id,run_id,v\n1,aaa,5\n2,bbb,6\n"
    new = "id,run_id,v\n1,ccc,5\n2,ddd,6\n"
    assert run(cur, new, rules=ArtifactRules(volatile_columns=["run_id"])) == []
    assert len(run(cur, new)) == 1


def test_header_false_uses_col_names() -> None:
    (f,) = run("1,a\n2,b\n", "1,a\n2,c\n", header=False)
    assert f.columns == ["col2"] and f.row_keys == ["2"]


def test_tsv() -> None:
    (f,) = run("id\tv\n1\t5\n", "id\tv\n1\t6\n", delimiter="\t")
    assert f.columns == ["v"]


def test_declared_key() -> None:
    cur = "a,b,v\n1,x,1\n2,x,2\n"
    (f,) = run(cur, "a,b,v\n1,x,1\n2,x,9\n", key=["b", "a"])
    assert f.row_keys == ["x|2"]
    with pytest.raises(ConfigError, match="not unique"):
        run(cur, cur + "3,x,3\n", key=["b"])
    with pytest.raises(ConfigError, match="not in current header"):
        run(cur, cur + "3,x,3\n", key=["nope"])


def test_unparseable_is_unknown() -> None:
    (f,) = run("a,b\n1,2\n", "a,b\n1,2,3\n")
    assert f.kind == "unparseable" and f.status == "UNKNOWN"
    (g,) = run("a,a\n1,2\n", "a,b\n1,2\n")
    assert g.status == "UNKNOWN"


def test_declared_key_missing_in_candidate_skips_rows() -> None:
    new = "x,fee\n1,2\n"
    (f,) = run("id,fee\n1,2\n", new, key=["id"])
    assert f.kind == "schema" and "rows not compared" in (f.note or "")


def test_result_json_hides_row_dicts() -> None:
    (f,) = run("id,v\n1,5\n", "id,v\n1,6\n")
    dumped = f.model_dump()
    assert "current_rows" not in dumped and "candidate_rows" not in dumped
    assert dumped["status"] == "UNEXPECTED" and dumped["severity"] == "semantic"