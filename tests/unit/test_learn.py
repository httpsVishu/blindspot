from pathlib import Path

import pytest

from blindspot.config import ConfigError, load_rules
from blindspot.diff import diff_folders
from blindspot.learn import learn_noise, render_learn_result, rules_to_yaml


def snap(root: Path, **files: str | bytes) -> Path:
    for name, data in files.items():
        path = root / name.replace("__", "/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode() if isinstance(data, str) else data)
    root.mkdir(parents=True, exist_ok=True)
    return root


def learn(tmp_path: Path, a: dict, b: dict):
    return learn_noise([snap(tmp_path / "a", **a), snap(tmp_path / "b", **b)])


def test_matching_snapshots_need_no_rules(tmp_path: Path) -> None:
    result = learn(tmp_path, {"a.txt": "x\n"}, {"a.txt": "x\n"})
    assert result.rules.artifacts == {} and result.unstable == [] and result.no_noise == 1


def test_timestamp_noise_becomes_a_mask(tmp_path: Path) -> None:
    a = {"stdout.txt": "run at 2026-12-20T10:00:00Z\nrows 5\n"}
    b = {"stdout.txt": "run at 2026-12-20T10:00:07Z\nrows 5\n"}
    rule = learn(tmp_path, a, b).rules.artifacts["stdout.txt"]
    assert rule.masks == ["iso_timestamp"] and rule.order == "sensitive"


def test_row_order_noise_becomes_order_insensitive(tmp_path: Path) -> None:
    result = learn(tmp_path, {"l.txt": "a\nb\nc\n"}, {"l.txt": "c\na\nb\n"})
    rule = result.rules.artifacts["l.txt"]
    assert rule.order == "insensitive" and rule.masks == []


def test_timestamp_and_order_noise_together(tmp_path: Path) -> None:
    a = {"o.txt": "run 2026-12-20T10:00:00Z\nb\na\n"}
    b = {"o.txt": "run 2026-12-20T10:00:05Z\na\nb\n"}
    rule = learn(tmp_path, a, b).rules.artifacts["o.txt"]
    assert rule.masks == ["iso_timestamp"] and rule.order == "insensitive"


def test_only_masks_found_in_differing_lines_are_kept(tmp_path: Path) -> None:
    a = {"o.txt": "run 2026-12-20T10:00:00Z\nuuid 123e4567-e89b-12d3-a456-426614174000\n"}
    b = {"o.txt": "run 2026-12-20T10:00:05Z\nuuid 123e4567-e89b-12d3-a456-426614174000\n"}
    rule = learn(tmp_path, a, b).rules.artifacts["o.txt"]
    assert rule.masks == ["iso_timestamp"]


def test_volatile_column(tmp_path: Path) -> None:
    a = {"f.csv": "id,run_id,fee\n1,aaa,5\n2,bbb,6\n"}
    b = {"f.csv": "id,run_id,fee\n1,ccc,5\n2,ddd,6\n"}
    rule = learn(tmp_path, a, b).rules.artifacts["f.csv"]
    assert rule.volatile_columns == ["run_id"] and rule.float_tol is None


def test_numeric_jitter_sets_tolerance(tmp_path: Path) -> None:
    a = {"f.csv": "id,fee\n1,100.0\n2,200.0\n"}
    b = {"f.csv": "id,fee\n1,100.000001\n2,200.0\n"}
    rule = learn(tmp_path, a, b).rules.artifacts["f.csv"]
    assert rule.volatile_columns == []
    assert rule.float_tol is not None and rule.float_tol.rel == pytest.approx(1e-7, rel=1e-3)


def test_volatile_and_jitter_together(tmp_path: Path) -> None:
    a = {"f.csv": "id,run_id,fee\n1,aaa,100.0\n"}
    b = {"f.csv": "id,run_id,fee\n1,bbb,100.000001\n"}
    rule = learn(tmp_path, a, b).rules.artifacts["f.csv"]
    assert rule.volatile_columns == ["run_id"] and rule.float_tol is not None


def test_large_numeric_difference_is_unstable_not_jitter(tmp_path: Path) -> None:
    result = learn(tmp_path, {"f.csv": "id,fee\n1,1.0\n"}, {"f.csv": "id,fee\n1,1.5\n"})
    assert result.rules.artifacts == {}
    (item,) = result.unstable
    assert "jitter limit" in item.reason and item.region and "fee" in item.region[0]


def test_changing_key_is_unstable_with_a_hint(tmp_path: Path) -> None:
    result = learn(tmp_path, {"f.csv": "id,v\n1,a\n"}, {"f.csv": "id,v\n2,a\n"})
    (item,) = result.unstable
    assert "set the key in blindspot.yaml" in item.reason


def test_binary_and_missing_files_are_unstable(tmp_path: Path) -> None:
    result = learn(tmp_path, {"x.bin": b"\x00\x01", "only_a.txt": "x\n"}, {"x.bin": b"\x00\x02"})
    reasons = {u.artifact: u.reason for u in result.unstable}
    assert reasons["x.bin"] == "binary content differs"
    assert reasons["only_a.txt"] == "file missing in snapshot 2"


def test_unparseable_is_unstable(tmp_path: Path) -> None:
    result = learn(tmp_path, {"s.json": "{bad"}, {"s.json": "{}"})
    assert result.unstable[0].reason == "file cannot be parsed"


def test_text_with_other_differences_is_unstable_with_region(tmp_path: Path) -> None:
    result = learn(tmp_path, {"t.txt": "a\nb\n"}, {"t.txt": "a\nc\n"})
    (item,) = result.unstable
    assert item.reason.startswith("differences remain") and any("b -> c" in r for r in item.region)


def test_json_jitter_and_unordered_arrays(tmp_path: Path) -> None:
    jitter = learn(tmp_path, {"s.json": '{"t": 100.0}'}, {"s.json": '{"t": 100.000001}'})
    assert jitter.rules.artifacts["s.json"].float_tol is not None
    order = learn(tmp_path / "o", {"s.json": '{"t": [1, 2, 3]}'}, {"s.json": '{"t": [3, 1, 2]}'})
    assert order.rules.artifacts["s.json"].order == "insensitive"
    other = learn(tmp_path / "p", {"s.json": '{"t": "a"}'}, {"s.json": '{"t": "b"}'})
    assert other.unstable[0].artifact == "s.json"


def test_three_snapshots(tmp_path: Path) -> None:
    snaps = [
        snap(tmp_path / "a", **{"s.txt": "t 2026-12-20T10:00:00Z\n"}),
        snap(tmp_path / "b", **{"s.txt": "t 2026-12-20T10:00:01Z\n"}),
        snap(tmp_path / "c", **{"s.txt": "t 2026-12-20T10:00:02Z\n"}),
    ]
    assert learn_noise(snaps).rules.artifacts["s.txt"].masks == ["iso_timestamp"]


def test_needs_two_existing_snapshots(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="at least two"):
        learn_noise([tmp_path])
    with pytest.raises(ConfigError, match="not found"):
        learn_noise([tmp_path, tmp_path / "nope"])


def test_rules_file_round_trip(tmp_path: Path) -> None:
    a = {"s.txt": "t 2026-12-20T10:00:00Z\n", "f.csv": "id,run_id,fee\n1,aaa,100.0\n"}
    b = {"s.txt": "t 2026-12-20T10:00:09Z\n", "f.csv": "id,run_id,fee\n1,bbb,100.000001\n"}
    result = learn(tmp_path, a, b)
    path = tmp_path / "blindspot.rules.yaml"
    path.write_text(rules_to_yaml(result.rules))
    assert path.read_text().startswith("# Learned by blindspot learn-noise")
    assert load_rules(path) == result.rules


def test_learned_rules_hide_noise_but_not_planted_differences(tmp_path: Path) -> None:
    """AC6. Timestamp and row-order noise learned from two snapshots hides no planted difference."""
    cur1 = snap(
        tmp_path / "cur1",
        **{
            "stdout.txt": "run at 2026-12-20T10:00:00Z\nalpha 1\nbeta 2\ngamma 3\n",
            "out__fees.csv": "id,run_id,fee\n1,aaa,100.0\n2,bbb,200.0\n3,ccc,300.0\n",
        },
    )
    cur2 = snap(
        tmp_path / "cur2",
        **{
            "stdout.txt": "run at 2026-12-20T10:00:09Z\ngamma 3\nalpha 1\nbeta 2\n",
            "out__fees.csv": "id,run_id,fee\n1,xxx,100.000001\n2,yyy,200.0\n3,zzz,300.0\n",
        },
    )
    result = learn_noise([cur1, cur2])
    assert result.unstable == [] and set(result.rules.artifacts) == {"stdout.txt", "out/fees.csv"}

    assert diff_folders(cur1, cur2, rules=result.rules).findings == []

    planted = snap(
        tmp_path / "planted",
        **{
            "stdout.txt": "run at 2026-12-20T10:00:30Z\nbeta 2\nalpha 1\ngamma 99\n",
            "out__fees.csv": "id,run_id,fee\n1,qqq,100.0\n2,rrr,250.0\n3,sss,300.0\n",
        },
    )
    found = {(f.artifact, f.kind) for f in diff_folders(cur1, planted, rules=result.rules).findings}
    assert found == {("stdout.txt", "text_lines"), ("out/fees.csv", "changed_cells")}


def test_render_lists_rules_unstable_regions_and_the_advice(tmp_path: Path) -> None:
    a = {"s.txt": "t 2026-12-20T10:00:00Z\n", "t.txt": "a\nb\n"}
    b = {"s.txt": "t 2026-12-20T10:00:09Z\n", "t.txt": "a\nc\n"}
    text = render_learn_result(learn(tmp_path, a, b), Path("r.yaml"), replaced=True, snapshots=2)
    assert "1 rules created, 1 unstable" in text
    assert "Wrote r.yaml and replaced the file that was there" in text
    assert "  s.txt masks iso_timestamp" in text
    assert "UNSTABLE, not covered by any rule" in text and "b -> c" in text
    assert "run learn-noise again on another day".lower() in text.lower()
    assert text.endswith("evidence on these outputs, not proof")