import json
import shutil
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

from blindspot.cli import app

ROOT = Path(__file__).resolve().parents[2]
TOY = ROOT / "examples" / "toy-script"
SCHEMA = json.loads((ROOT / "docs" / "result.schema.json").read_text(encoding="utf-8"))
NAMES = ["clean", "constant", "dropped", "rounding", "crash", "reordered", "missing"]
runner = CliRunner()

pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("bash", "awk", "python3")),
    reason="the toy script needs bash, awk and python3",
)


@pytest.fixture(scope="module")
def toy(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of the example with every case recorded and learned once."""
    root = tmp_path_factory.mktemp("toy") / "toy-script"
    shutil.copytree(TOY, root, ignore=shutil.ignore_patterns("cases", "out", ".blindspot", "blindspot.rules.yaml"))
    (root / "cases").mkdir()
    cwd = Path.cwd()
    import os

    os.chdir(root)
    try:
        for name in NAMES:
            shutil.rmtree("out", ignore_errors=True)
            result = runner.invoke(app, ["record", "--name", name, "--", "bash", "legacy/report.sh", f"data/{name}.csv"])
            assert result.exit_code == 0, result.output
        shutil.rmtree("out", ignore_errors=True)
        learned = runner.invoke(app, ["learn", "--runs", "2", "--delay", "0"])
        assert learned.exit_code == 0, learned.output
        yield root
    finally:
        os.chdir(cwd)


def test_learning_finds_the_pid_noise_and_no_unstable_case(toy: Path) -> None:
    rules = (toy / "blindspot.rules.yaml").read_text()
    assert "stdout:" in rules and "- pid" in rules
    assert len(list((toy / "cases").glob("*/golden"))) == 7


def test_self_check_passes_on_every_toy_case(toy: Path) -> None:
    """AC7."""
    result = runner.invoke(app, ["self-check"])
    assert result.exit_code == 0 and "CASES 7 cases, 7 MATCH" in result.output


def test_the_six_planted_differences_are_caught_with_the_right_kind(toy: Path, tmp_path: Path) -> None:
    """AC8."""
    out = tmp_path / "r.json"
    result = runner.invoke(app, ["verify", "--json", str(out)])
    assert result.exit_code == 1
    data = json.loads(out.read_text())
    Draft202012Validator(SCHEMA).validate(data)  # AC9
    status = {c["name"]: c["status"] for c in data["cases"]}
    assert status == {n: ("MATCH" if n == "clean" else "MISMATCH") for n in NAMES}
    by_name = {c["id"]: c["name"] for c in data["cases"]}
    seen: dict[str, set[tuple[str, str, tuple[str, ...], str]]] = {n: set() for n in NAMES}
    for f in data["findings"]:
        seen[by_name[f["case"]]].add((f["artifact"], f["kind"], tuple(f["columns"]), f["severity"]))
    assert ("out/orders.csv", "changed_cells", ("tax",), "semantic") in seen["constant"]
    assert ("out/orders.csv", "missing_rows", (), "semantic") in seen["dropped"]
    assert ("out/orders.csv", "changed_cells", ("tax",), "semantic") in seen["rounding"]
    assert ("exit_code", "new_crash", (), "semantic") in seen["crash"]
    assert ("out/orders.csv", "schema", (), "cosmetic") in seen["reordered"]
    assert seen["missing"] == {("out/summary.csv", "missing_file", (), "semantic")}
    assert seen["clean"] == set()


def test_the_pid_noise_does_not_break_a_matching_case(toy: Path) -> None:
    clean = next(
        p.name for p in (toy / "cases").iterdir()
        if json.loads((p / "case.json").read_text())["name"] == "clean"
    )
    result = runner.invoke(app, ["verify", "--cases", clean])
    assert result.exit_code == 0 and "Verdict PASS" in result.output and "1 MATCH" in result.output