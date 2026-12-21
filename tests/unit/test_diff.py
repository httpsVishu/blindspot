from pathlib import Path

import pytest

from blindspot.config import ConfigError, FileCompare, FloatTol, Manifest, RulesFile
from blindspot.config import ArtifactRules, CompareSpec
from blindspot.diff import diff_folders


def put(root: Path, rel: str, data: bytes | str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    cur, new = tmp_path / "cur", tmp_path / "new"
    for root in (cur, new):
        put(root, "out/fees.csv", "id,fee\n1,5\n2,6\n")
        put(root, "out/summary.json", '{"total": 11}')
        put(root, "notes.txt", "hello\n")
        put(root, "blob.bin", b"\x00\xff\x10")
    return cur, new


def test_identical_folders_are_clean(folders: tuple[Path, Path]) -> None:
    result = diff_folders(*folders)
    assert result.findings == []
    assert result.artifacts == ["blob.bin", "notes.txt", "out/fees.csv", "out/summary.json"]


def test_missing_and_extra_files(folders: tuple[Path, Path]) -> None:
    cur, new = folders
    (cur / "notes.txt").unlink()
    put(new, "extra/new.txt", "x\n")
    (new / "blob.bin").unlink()
    got = {(f.artifact, f.kind) for f in diff_folders(cur, new).findings}
    assert got == {
        ("notes.txt", "extra_file"),
        ("extra/new.txt", "extra_file"),
        ("blob.bin", "missing_file"),
    }


def test_formats_are_picked_by_extension_or_content(folders: tuple[Path, Path]) -> None:
    cur, new = folders
    put(new, "out/fees.csv", "id,fee\n1,5\n2,7\n")
    put(new, "out/summary.json", '{"total": 12}')
    put(new, "notes.txt", "hello there\n")
    put(new, "blob.bin", b"\x00\xff\x11")
    got = {(f.artifact, f.kind) for f in diff_folders(cur, new).findings}
    assert got == {
        ("out/fees.csv", "changed_cells"),
        ("out/summary.json", "changed_values"),
        ("notes.txt", "text_lines"),
        ("blob.bin", "binary_diff"),
    }


def test_config_format_overrides_extension(folders: tuple[Path, Path]) -> None:
    cur, new = folders
    put(cur, "data.dat", "id\tv\n1\t5\n")
    put(new, "data.dat", "id\tv\n1\t6\n")
    manifest = Manifest(
        compare=CompareSpec(files={"*.dat": FileCompare(format="tsv")})
    )
    (f,) = diff_folders(cur, new, manifest=manifest).findings
    assert f.kind == "changed_cells" and f.columns == ["v"]
    (g,) = diff_folders(cur, new).findings
    assert g.kind == "text_lines"


def test_config_tolerance_and_rules_lookup(folders: tuple[Path, Path]) -> None:
    cur, new = folders
    put(cur, "out/fees.csv", "id,fee\n1,5.0\n")
    put(new, "out/fees.csv", "id,fee\n1,5.0000001\n")
    assert len(diff_folders(cur, new).findings) == 1
    manifest = Manifest(
        compare=CompareSpec(
            files={"out/*.csv": FileCompare(format="csv", float_tol=FloatTol(rel=1e-6))}
        )
    )
    assert diff_folders(cur, new, manifest=manifest).findings == []
    rules = RulesFile(artifacts={"out/*.csv": ArtifactRules(float_tol=FloatTol(rel=1e-6))})
    assert diff_folders(cur, new, rules=rules).findings == []


def test_missing_folder_is_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="current folder not found"):
        diff_folders(tmp_path / "nope", tmp_path)
    with pytest.raises(ConfigError, match="candidate folder not found"):
        diff_folders(tmp_path, tmp_path / "nope")