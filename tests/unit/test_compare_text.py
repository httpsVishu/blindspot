from blindspot.compare.text import compare_text
from blindspot.config import ArtifactRules


def run(a: str, b: str, rules: ArtifactRules | None = None):
    return compare_text(a.encode(), b.encode(), artifact="stdout", rules=rules)


def test_identical_and_line_endings() -> None:
    assert run("a\nb\n", "a\nb\n") == []
    assert run("a\r\nb\r\n", "a\nb\n") == []


def test_whitespace_only_is_cosmetic() -> None:
    (f,) = run("a  \nb\n", "a\nb\n")
    assert f.kind == "whitespace_only" and f.severity == "cosmetic" and f.line_count == 1


def test_missing_final_newline_is_whitespace_only() -> None:
    (f,) = run("a\nb\n", "a\nb")
    assert f.kind == "whitespace_only" and f.severity == "cosmetic"


def test_order_only_is_semantic() -> None:
    (f,) = run("a\nb\nc\n", "c\nb\na\n")
    assert f.kind == "order_only" and f.severity == "semantic"


def test_text_lines_with_examples() -> None:
    (f,) = run("a\nb\nc\n", "a\nX\nc\nd\n")
    assert f.kind == "text_lines" and f.line_count == 2
    assert f.examples[0].key == "line 2"
    assert (f.examples[0].current, f.examples[0].candidate) == ("b", "X")
    assert f.examples[1].key == "candidate line 4" and f.examples[1].current is None
    assert f.full_diff is not None and "-b" in f.full_diff and "+X" in f.full_diff
    assert "full_diff" not in f.model_dump()


def test_examples_capped_at_20() -> None:
    a = "".join(f"x{i}\n" for i in range(50))
    b = "".join(f"y{i}\n" for i in range(50))
    (f,) = run(a, b)
    assert len(f.examples) == 20 and f.line_count == 50


def test_order_insensitive_rule_hides_reorder() -> None:
    rules = ArtifactRules(order="insensitive")
    assert run("a\nb\n", "b\na\n", rules) == []
    (f,) = run("a\nb\n", "b\nz\n", rules)
    assert f.kind == "text_lines"


def test_invalid_utf8_does_not_crash() -> None:
    f = compare_text(b"a\xff\n", b"a\n", artifact="stdout")
    assert len(f) == 1