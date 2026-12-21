from blindspot.globs import glob_match


def test_exact_and_star() -> None:
    assert glob_match("stdout", "stdout")
    assert glob_match("out/*.csv", "out/fees.csv")
    assert not glob_match("out/*.csv", "out/sub/fees.csv")
    assert not glob_match("out/*.csv", "out/fees.json")


def test_double_star_and_question_mark() -> None:
    assert glob_match("**/*.csv", "a/b/c.csv")
    assert glob_match("**/*.csv", "c.csv")
    assert glob_match("out/**", "out/a/b.txt")
    assert glob_match("file?.txt", "file1.txt")
    assert not glob_match("file?.txt", "file12.txt")


def test_special_characters_are_literal() -> None:
    assert glob_match("a.b", "a.b")
    assert not glob_match("a.b", "axb")