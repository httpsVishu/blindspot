import pytest

from blindspot.compare.text import compare_text
from blindspot.config import ArtifactRules, ConfigError
from blindspot.masks import MASK_NAMES, apply_masks, masks_matching


def test_library_names_match_the_spec() -> None:
    assert MASK_NAMES == (
        "iso_timestamp", "datetime", "epoch_10", "epoch_13", "uuid", "hex_address", "tmp_path", "pid",
    )


@pytest.mark.parametrize(
    ("mask", "text", "expected"),
    [
        ("iso_timestamp", "at 2026-12-20T10:15:02Z ok", "at <iso_timestamp> ok"),
        ("iso_timestamp", "at 2026-12-20T10:15:02.123+05:30 ok", "at <iso_timestamp> ok"),
        ("datetime", "at 2026-12-20 10:15:02 ok", "at <datetime> ok"),
        ("datetime", "at Sun Dec 20 10:15:02 2026 ok", "at <datetime> ok"),
        ("epoch_10", "t=1766225702 x", "t=<epoch_10> x"),
        ("epoch_13", "t=1766225702123 x", "t=<epoch_13> x"),
        ("uuid", "id 123e4567-e89b-12d3-a456-426614174000 x", "id <uuid> x"),
        ("hex_address", "at 0x7f3a9c001a40 x", "at <hex_address> x"),
        ("tmp_path", "wrote /tmp/blindspot-ab12/out.csv now", "wrote <tmp_path> now"),
        ("pid", "started pid 4242 ok", "started pid <pid> ok"),
        ("pid", "PID=4242", "PID=<pid>"),
    ],
)
def test_each_mask(mask: str, text: str, expected: str) -> None:
    assert apply_masks(text, [mask]) == expected


def test_masks_leave_ordinary_numbers_alone() -> None:
    text = "total 12345 fee 1.5 id 1766225702.5 phone 99999"
    assert apply_masks(text, MASK_NAMES) == text


def test_only_named_masks_apply_and_order_of_names_is_irrelevant() -> None:
    text = "2026-12-20T10:15:02Z pid 7"
    assert apply_masks(text, ["pid"]) == "2026-12-20T10:15:02Z pid <pid>"
    assert apply_masks(text, ["pid", "iso_timestamp"]) == apply_masks(text, ["iso_timestamp", "pid"])


def test_unknown_mask_is_a_config_error() -> None:
    with pytest.raises(ConfigError, match="unknown mask 'nope'"):
        apply_masks("x", ["nope"])


def test_masks_matching_lists_library_order() -> None:
    lines = ["pid 5", "run 2026-12-20T10:15:02Z", "nothing here"]
    assert masks_matching(lines) == ["iso_timestamp", "pid"]


def test_masks_are_applied_by_the_comparators() -> None:
    a = b"started 2026-12-20T10:00:00Z\nrows 5\n"
    b = b"started 2026-12-20T10:00:09Z\nrows 5\n"
    assert len(compare_text(a, b, artifact="stdout")) == 1
    assert compare_text(a, b, artifact="stdout", rules=ArtifactRules(masks=["iso_timestamp"])) == []
    changed = b"started 2026-12-20T10:00:09Z\nrows 6\n"
    (f,) = compare_text(a, changed, artifact="stdout", rules=ArtifactRules(masks=["iso_timestamp"]))
    assert f.kind == "text_lines"
    with pytest.raises(ConfigError):
        compare_text(a, b, artifact="stdout", rules=ArtifactRules(masks=["nope"]))