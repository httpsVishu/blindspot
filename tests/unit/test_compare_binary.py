from pathlib import Path

from blindspot.compare.binary import compare_binary, sha256_file


def test_identical_and_different(tmp_path: Path) -> None:
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    a.write_bytes(b"\x00\x01\x02")
    b.write_bytes(b"\x00\x01\x02")
    c.write_bytes(b"\x00\x01\x03")
    assert compare_binary(a, b, artifact="x.bin") == []
    (f,) = compare_binary(a, c, artifact="x.bin")
    assert f.kind == "binary_diff" and f.status == "UNKNOWN"
    assert sha256_file(a) in (f.note or "") and sha256_file(c) in (f.note or "")