from pathlib import Path

import pytest

from blindspot.cases import (
    CASE_ID_LENGTH,
    CaseMeta,
    InputEntry,
    compute_case_id,
    find_case,
    list_cases,
    load_case,
    manifest_inputs,
    select_cases,
    write_case,
)
from blindspot.config import ConfigError


def test_case_id_is_ten_hex_chars_and_stable() -> None:
    a = compute_case_id(["x"], None, [("a.txt", "h1"), ("b.txt", "h2")])
    assert len(a) == CASE_ID_LENGTH and int(a, 16) >= 0
    assert a == compute_case_id(["x"], None, [("b.txt", "h2"), ("a.txt", "h1")])


def test_case_id_changes_with_every_part() -> None:
    base = compute_case_id(["x"], b"in", [("a.txt", "h1")])
    assert base != compute_case_id(["y"], b"in", [("a.txt", "h1")])
    assert base != compute_case_id(["x"], b"other", [("a.txt", "h1")])
    assert base != compute_case_id(["x"], b"in", [("a.txt", "h2")])
    assert base != compute_case_id(["x"], b"in", [("c.txt", "h1")])
    assert compute_case_id([], None, []) != compute_case_id([], b"", [])


def test_write_load_find_list_select(tmp_path: Path) -> None:
    source = tmp_path / "src.txt"
    source.write_text("data\n")
    cases = tmp_path / "cases"
    metas = []
    for case_id in ("bbbbbbbbbb", "aaaaaaaaaa"):
        meta = CaseMeta(
            id=case_id, name="n", args=["data/in.txt"], has_stdin=True,
            created_at="2026-12-21T09:00:00Z",
            input_manifest=[InputEntry(path="data/in.txt", sha256="h")],
        )
        metas.append(write_case(cases, meta, stdin=b"abc", inputs={"data/in.txt": source}))
    (cases / "not-a-case").mkdir()
    assert [c.id for c in list_cases(cases)] == ["aaaaaaaaaa", "bbbbbbbbbb"]
    case = load_case(cases / "aaaaaaaaaa")
    assert case.meta.args == ["data/in.txt"] and case.read_stdin() == b"abc"
    assert (case.inputs_dir / "data" / "in.txt").read_text() == "data\n"
    assert find_case(cases, "aaaaaaaaaa") is not None and find_case(cases, "zzzzzzzzzz") is None
    assert [c.id for c in select_cases(cases, ["bbbbbbbbbb"])] == ["bbbbbbbbbb"]
    assert len(select_cases(cases)) == 2
    with pytest.raises(ConfigError, match="no such case zzz"):
        select_cases(cases, ["zzz"])


def test_a_case_without_stdin_has_none(tmp_path: Path) -> None:
    meta = CaseMeta(id="cccccccccc", args=[], has_stdin=False, created_at="2026-12-21T09:00:00Z")
    case = write_case(tmp_path, meta, stdin=None, inputs={})
    assert case.read_stdin() is None and case.inputs_dir.is_dir()


def test_missing_cases_folder_is_an_empty_list(tmp_path: Path) -> None:
    assert list_cases(tmp_path / "nope") == []


def test_broken_case_file_is_a_config_error(tmp_path: Path) -> None:
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "case.json").write_text("{nope")
    with pytest.raises(ConfigError, match="cannot read case x"):
        load_case(tmp_path / "x")


def test_manifest_inputs_globs(tmp_path: Path) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "a.ini").write_text("a")
    (tmp_path / "config" / "b.txt").write_text("b")
    found = manifest_inputs(["config/*.ini"], tmp_path)
    assert list(found) == ["config/a.ini"]
    with pytest.raises(ConfigError, match="inside the project"):
        manifest_inputs(["../*"], tmp_path)
    with pytest.raises(ConfigError, match="inside the project"):
        manifest_inputs(["/etc/*"], tmp_path)