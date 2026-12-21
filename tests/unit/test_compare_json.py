import json

import pytest

from blindspot.compare.json import compare_json
from blindspot.config import ArtifactRules, FloatTol


def run(cur: object, new: object, **kw):
    return compare_json(json.dumps(cur).encode(), json.dumps(new).encode(), artifact="s.json", **kw)


def test_identical_and_key_order_ignored() -> None:
    assert run({"a": 1, "b": 2}, {"b": 2, "a": 1}) == []
    cur = b'{"a": 1, "b": 2}'
    assert compare_json(cur, b'{"b":2,"a":1}', artifact="s.json") == []


def test_changed_value_has_path() -> None:
    (f,) = run({"totals": {"fee": 10.0, "n": 1}}, {"totals": {"fee": 12.5, "n": 1}})
    assert f.kind == "changed_values" and f.paths == ["$.totals.fee"]
    assert f.max_abs_diff == pytest.approx(2.5)
    assert (f.examples[0].current, f.examples[0].candidate) == ("10.0", "12.5")


def test_array_index_paths_and_length_change() -> None:
    cur = {"items": [{"price": 1}, {"price": 2}, {"price": 3}]}
    new = {"items": [{"price": 1}, {"price": 2}, {"price": 9}, {"price": 4}]}
    paths = [f.paths[0] for f in run(cur, new)]
    assert paths == ["$.items[2].price", "$.items[3]"]


def test_added_and_removed_keys() -> None:
    fs = run({"a": 1, "b": 2}, {"a": 1, "c": 3})
    assert [f.paths[0] for f in fs] == ["$.b", "$.c"]
    assert fs[0].examples[0].candidate == "<absent>"
    assert fs[1].examples[0].current == "<absent>"


def test_null_is_not_absent() -> None:
    (f,) = run({"a": None}, {})
    assert f.examples[0].current == "null" and f.examples[0].candidate == "<absent>"


def test_numbers_tolerance_and_int_float() -> None:
    assert run({"a": 1}, {"a": 1.0}) == []
    assert run({"a": 1.0}, {"a": 1.0000001}, float_tol=FloatTol(rel=1e-6)) == []
    assert len(run({"a": 1.0}, {"a": 1.0000001})) == 1


def test_bool_is_not_a_number_and_types_differ() -> None:
    assert len(run({"a": True}, {"a": 1})) == 1
    assert len(run({"a": "1"}, {"a": 1})) == 1
    assert len(run({"a": [1]}, {"a": {"x": 1}})) == 1


def test_unusual_key_path() -> None:
    (f,) = run({"a b": 1}, {"a b": 2})
    assert f.paths == ["$['a b']"]


def test_unordered_arrays_with_rule() -> None:
    rules = ArtifactRules(order="insensitive")
    assert run({"t": [1, 2, 3]}, {"t": [3, 1, 2]}, rules=rules) == []
    (f,) = run({"t": [1, 2, 3]}, {"t": [3, 1, 4]}, rules=rules)
    assert f.paths == ["$.t"] and f.examples[0].current == "[2]" and f.examples[0].candidate == "[4]"
    assert len(run({"t": [1, 2]}, {"t": [2, 1]})) == 2


def test_jsonl_compared_per_record() -> None:
    cur = b'{"a":1}\n{"a":2}\n\n{"a":3}\n'
    new = b'{"a":1}\n{"a":9}\n{"a":3}\n{"a":4}\n'
    fs = compare_json(cur, new, artifact="e.jsonl", jsonl=True)
    assert [f.paths[0] for f in fs] == ["$[1].a", "$[3]"]


def test_unparseable_is_unknown() -> None:
    (f,) = compare_json(b"{bad", b"{}", artifact="s.json")
    assert f.kind == "unparseable" and f.status == "UNKNOWN" and "current" in (f.note or "")
    (g,) = compare_json(b"{}", b"", artifact="s.json")
    assert g.status == "UNKNOWN" and "candidate" in (g.note or "")
    (h,) = compare_json(b'{"a":1}\nnope\n', b"{}", artifact="e.jsonl", jsonl=True)
    assert h.status == "UNKNOWN"