import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from blindspot.cli import app

runner = CliRunner()


def put(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture(autouse=True)
def in_empty_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)


def args(tmp_path: Path, *extra: str) -> list[str]:
    return ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "new"), *extra]


def test_clean_run_exits_zero_and_warns(tmp_path: Path) -> None:
    for name in ("cur", "new"):
        put(tmp_path / name, "a.csv", "id,v\n1,2\n")
    result = runner.invoke(app, args(tmp_path))
    assert result.exit_code == 0
    assert "Verdict CLEAN" in result.output
    assert "warning noise not learned" in result.output
    assert "1 of 1 artifacts clean" in result.output
    assert "evidence on these outputs, not proof" in result.output


def test_difference_exits_one(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.csv", "id,v\n1,2\n")
    put(tmp_path / "new", "a.csv", "id,v\n1,3\n")
    result = runner.invoke(app, args(tmp_path))
    assert result.exit_code == 1
    assert "Verdict ATTENTION" in result.output
    assert "UNEXPECTED a.csv changed_cells [v]" in result.output
    assert "1 rows, max abs diff 1" in result.output


def test_rules_file_silences_warning(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.txt", "x\n")
    put(tmp_path / "new", "a.txt", "x\n")
    rules = tmp_path / "r.yaml"
    rules.write_text("version: 1\nartifacts: {}\n")
    result = runner.invoke(app, args(tmp_path, "--rules", str(rules)))
    assert result.exit_code == 0 and "noise not learned" not in result.output


def test_harness_errors_exit_two(tmp_path: Path) -> None:
    result = runner.invoke(app, ["diff", "--current", str(tmp_path / "nope"), "--candidate", str(tmp_path)])
    assert result.exit_code == 2 and "current folder not found" in result.output
    put(tmp_path / "cur", "a.txt", "x\n")
    result = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "cur"), "--rules", str(tmp_path / "missing.yaml")])
    assert result.exit_code == 2


def test_project_file_is_used(tmp_path: Path) -> None:
    Path("blindspot.yaml").write_text(
        "compare:\n  files:\n    'a.csv': {format: csv, float_tol: {rel: 1.0e-6}}\n"
    )
    put(tmp_path / "cur", "a.csv", "id,v\n1,1.0\n")
    put(tmp_path / "new", "a.csv", "id,v\n1,1.0000001\n")
    assert runner.invoke(app, args(tmp_path)).exit_code == 0


def test_help_lists_diff() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0 and "diff" in result.output


def test_expected_file_marks_declared_change(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.csv", "id,v\n1,2\n")
    put(tmp_path / "new", "a.csv", "id,v\n1,3\n")
    declared = tmp_path / "expected.yaml"
    declared.write_text("version: 1\nexpect:\n  - artifact: a.csv\n    kind: changed_cells\n    columns: [v]\n")
    result = runner.invoke(app, args(tmp_path, "--expected", str(declared)))
    assert result.exit_code == 0
    assert "Verdict EXPECTED_ONLY" in result.output
    assert "a.csv changed_cells [v] 1 rows covered by entry 0" in result.output
    assert "UNEXPECTED" not in result.output
    declared.write_text("version: 1\nexpect:\n  - artifact: a.csv\n    kind: changed_cells\n    columns: [w]\n")
    result = runner.invoke(app, args(tmp_path, "--expected", str(declared)))
    assert result.exit_code == 1
    assert "nearest expectation 0 column not listed (v)" in result.output


def test_declared_change_that_did_not_happen_exits_one(tmp_path: Path) -> None:
    for name in ("cur", "new"):
        put(tmp_path / name, "a.csv", "id,v\n1,2\n")
    declared = tmp_path / "expected.yaml"
    declared.write_text("version: 1\nexpect:\n  - artifact: a.csv\n    kind: changed_cells\n")
    result = runner.invoke(app, args(tmp_path, "--expected", str(declared)))
    assert result.exit_code == 1
    assert "UNUSED_EXPECTATION a.csv changed_cells" in result.output
    assert "expectation 0 matched nothing" in result.output


def test_bad_expected_file_exits_two(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.txt", "x\n")
    bad = tmp_path / "bad.yaml"
    bad.write_text("expect:\n  - {artifact: a.txt, kind: made_up}\n")
    result = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "cur"), "--expected", str(bad)])
    assert result.exit_code == 2


def test_markdown_json_and_out_file(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.csv", "id,v\n1,2\n")
    put(tmp_path / "new", "a.csv", "id,v\n1,3\n")
    md = runner.invoke(app, args(tmp_path, "--format", "md"))
    assert md.exit_code == 1 and "# Blindspot report" in md.output
    js = runner.invoke(app, args(tmp_path, "--format", "json", "--out", str(tmp_path / "r.json")))
    assert js.exit_code == 1
    data = json.loads((tmp_path / "r.json").read_text())
    assert data["verdict"] == "ATTENTION" and data["summary"]["unexpected"] == 1
    assert "# Blindspot" not in js.output


def test_allow_cosmetic(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.csv", "id,v\n1,2\n")
    put(tmp_path / "new", "a.csv", "v,id\n2,1\n")
    assert runner.invoke(app, args(tmp_path)).exit_code == 1
    result = runner.invoke(app, args(tmp_path, "--allow-cosmetic"))
    assert result.exit_code == 0
    assert "Verdict CLEAN" in result.output and "NOTES" in result.output


def test_text_diff_is_saved_under_blindspot_runs(tmp_path: Path) -> None:
    put(tmp_path / "cur", "log.txt", "a\nb\n")
    put(tmp_path / "new", "log.txt", "a\nc\n")
    result = runner.invoke(app, args(tmp_path))
    assert result.exit_code == 1 and "full diff in .blindspot/runs/" in result.output
    saved = list(Path(".blindspot/runs").glob("*/log.txt.diff"))
    assert len(saved) == 1 and "+c" in saved[0].read_text()

def test_learn_noise_writes_rules_and_diff_uses_them(tmp_path: Path) -> None:
    put(tmp_path / "cur", "s.txt", "t 2026-12-20T10:00:00Z\nrows 5\n")
    put(tmp_path / "cur2", "s.txt", "t 2026-12-20T10:00:09Z\nrows 5\n")
    rules = tmp_path / "rules.yaml"
    result = runner.invoke(
        app,
        ["learn-noise", "--current", str(tmp_path / "cur"), "--current2", str(tmp_path / "cur2"), "--out", str(rules)],
    )
    assert result.exit_code == 0
    assert "s.txt masks iso_timestamp" in result.output and rules.exists()
    quiet = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "cur2"), "--rules", str(rules)])
    assert quiet.exit_code == 0 and "Verdict CLEAN" in quiet.output
    noisy = runner.invoke(app, ["diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "cur2")])
    assert noisy.exit_code == 1


def test_learn_noise_exits_one_when_unstable_and_two_on_errors(tmp_path: Path) -> None:
    put(tmp_path / "cur", "t.txt", "a\nb\n")
    put(tmp_path / "cur2", "t.txt", "a\nc\n")
    rules = tmp_path / "rules.yaml"
    result = runner.invoke(
        app,
        ["learn-noise", "--current", str(tmp_path / "cur"), "--current2", str(tmp_path / "cur2"), "--out", str(rules)],
    )
    assert result.exit_code == 1 and "UNSTABLE" in result.output
    bad = runner.invoke(app, ["learn-noise", "--current", str(tmp_path / "nope"), "--current2", str(tmp_path / "cur")])
    assert bad.exit_code == 2


def test_html_report_to_a_file(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.csv", "id,v\n1,2\n")
    put(tmp_path / "new", "a.csv", "id,v\n1,3\n")
    page = tmp_path / "report.html"
    result = runner.invoke(app, args(tmp_path, "--format", "html", "--out", str(page)))
    assert result.exit_code == 1
    text = page.read_text()
    assert text.startswith("<!doctype html>") and "<h1>ATTENTION</h1>" in text


def test_expect_from_diff_drafts_a_file_that_covers_the_diff(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.csv", "id,v\n1,2\n2,5\n")
    put(tmp_path / "new", "a.csv", "id,v\n1,3\n2,5\n")
    drafted = tmp_path / "expected.yaml"
    result = runner.invoke(
        app,
        ["expect", "--from-diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "new"), "--out", str(drafted)],
    )
    assert result.exit_code == 0
    assert "Drafted 1 entries for 1 findings" in result.output and "noise not learned" in result.output
    assert '"id": ["1"]' in drafted.read_text()
    check = runner.invoke(app, args(tmp_path, "--expected", str(drafted)))
    assert check.exit_code == 0 and "Verdict EXPECTED_ONLY" in check.output
    again = runner.invoke(
        app,
        ["expect", "--from-diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "new"), "--out", str(drafted)],
    )
    assert "replaced the file that was there" in again.output


def test_expect_needs_from_diff_and_reports_errors(tmp_path: Path) -> None:
    put(tmp_path / "cur", "a.txt", "x\n")
    base = ["expect", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "cur"), "--out", str(tmp_path / "e.yaml")]
    assert runner.invoke(app, base).exit_code == 2
    missing = ["expect", "--from-diff", "--current", str(tmp_path / "nope"), "--candidate", str(tmp_path / "cur"), "--out", str(tmp_path / "e.yaml")]
    assert runner.invoke(app, missing).exit_code == 2


def test_expect_lists_what_it_could_not_draft(tmp_path: Path) -> None:
    (tmp_path / "cur").mkdir()
    (tmp_path / "new").mkdir()
    (tmp_path / "cur" / "x.bin").write_bytes(b"\x00\x01")
    (tmp_path / "new" / "x.bin").write_bytes(b"\x00\x02")
    result = runner.invoke(
        app,
        ["expect", "--from-diff", "--current", str(tmp_path / "cur"), "--candidate", str(tmp_path / "new"), "--out", str(tmp_path / "e.yaml")],
    )
    assert result.exit_code == 0
    assert "Skipped 1 that cannot be declared" in result.output and "x.bin binary_diff UNKNOWN" in result.output


def test_init_writes_a_loadable_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from blindspot.config import load_manifest

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    monkeypatch.chdir(fresh)
    result = runner.invoke(app, ["init"])
    assert result.exit_code == 0 and "Wrote blindspot.yaml" in result.output
    manifest = load_manifest(fresh / "blindspot.yaml")
    assert manifest.old is not None and manifest.timeout_s == 60
    assert (fresh / "cases").is_dir() and (fresh / ".blindspot").is_dir()
    assert "# Blindspot project file" in (fresh / "blindspot.yaml").read_text()
    again = runner.invoke(app, ["init"])
    assert again.exit_code == 2 and "already exists" in again.output


def test_record_and_snapshot_commands(project: Path, tmp_path: Path) -> None:
    first = runner.invoke(app, ["record", "--name", "first", "--", "sh", "legacy/report.sh", "data/in.txt"])
    assert first.exit_code == 0 and "Recorded case " in first.output and "(first)" in first.output
    assert "old command exit code 0, 1 output files, 2 input files copied" in first.output
    case_id = first.output.split("Recorded case ")[1].split()[0]
    again = runner.invoke(app, ["record", "--", "sh", "legacy/report.sh", "data/in.txt"])
    assert again.exit_code == 0 and f"Already recorded as case {case_id}" in again.output
    out = tmp_path / "snap"
    snap = runner.invoke(app, ["snapshot", "--cmd", "sh migrated/report.sh", "--case", case_id, "--out", str(out)])
    assert snap.exit_code == 0 and "1 output files" in snap.output
    assert (out / "out" / "result.txt").read_text() == "HELLO\n"


def test_record_reads_stdin_and_honours_max_cases(project: Path) -> None:
    piped = runner.invoke(app, ["record", "--", "sh", "legacy/report.sh", "data/in.txt"], input="abc")
    assert piped.exit_code == 0 and "Recorded case" in piped.output
    limited = runner.invoke(app, ["record", "--max-cases", "1", "--", "sh", "legacy/report.sh", "config/app.ini"])
    assert limited.exit_code == 0 and "Not recorded, 1 cases already exist" in limited.output


def test_record_and_snapshot_errors_exit_two(tmp_path: Path, project: Path) -> None:
    assert runner.invoke(app, ["record"]).exit_code == 2
    assert runner.invoke(app, ["record", "--", "sh", "other.sh"]).exit_code == 2
    assert runner.invoke(app, ["record", "--", "sh", "legacy/report.sh", "/etc/hostname"]).exit_code == 2
    assert runner.invoke(app, ["snapshot", "--cmd", "sh -c 'unclosed", "--out", str(tmp_path / "s")]).exit_code == 2
    assert runner.invoke(app, ["snapshot", "--cmd", "true", "--case", "zzzzzzzzzz", "--out", str(tmp_path / "s")]).exit_code == 2


def test_record_needs_a_project_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bare = tmp_path / "bare"
    bare.mkdir()
    monkeypatch.chdir(bare)
    result = runner.invoke(app, ["record", "--", "sh", "x.sh"])
    assert result.exit_code == 2 and "run blindspot init first" in result.output


# ------------------------------------------------------------------ Mode B commands


def learn_it(*extra: str):
    return runner.invoke(app, ["learn", "--runs", "2", "--delay", "0", *extra])


def test_learn_verify_and_self_check(project: Path, make_case, tmp_path: Path) -> None:
    case = make_case()
    learned = learn_it()
    assert learned.exit_code == 0
    assert "Learned noise rules from 1 cases, 2 runs each" in learned.output
    assert "1 cases have a golden" in learned.output and Path("blindspot.rules.yaml").exists()

    passed = runner.invoke(app, ["verify"])
    assert passed.exit_code == 0 and "Verdict PASS" in passed.output
    assert "CASES 1 cases, 1 MATCH" in passed.output and "evidence on these outputs, not proof" in passed.output

    assert runner.invoke(app, ["self-check"]).exit_code == 0
    assert "self-check passed" in runner.invoke(app, ["self-check"]).output

    (project / "migrated" / "report.sh").write_text('mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho "finished $1"\n')
    failed = runner.invoke(app, ["verify", "--json", str(tmp_path / "r.json")])
    assert failed.exit_code == 1 and "Verdict FAIL" in failed.output and f"(case {case.id})" in failed.output
    import json
    data = json.loads((tmp_path / "r.json").read_text())
    assert data["mode"] == "verify" and data["verdict"] == "FAIL" and data["cases"][0]["status"] == "MISMATCH"
    assert data["findings"][0]["case"] == case.id


def test_verify_options(project: Path, make_case) -> None:
    one = make_case("data/in.txt")
    (project / "data" / "two.txt").write_text("two\n")
    two = make_case("data/two.txt")
    assert learn_it().exit_code == 0
    (project / "migrated" / "other.sh").write_text('mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho changed\n')
    swapped = runner.invoke(app, ["verify", "--new", "sh migrated/other.sh", "--fail-fast"])
    assert swapped.exit_code == 1 and "fail-fast stopped the run, 1 cases were not run" in swapped.output
    only_two = runner.invoke(app, ["verify", "--cases", two.id])
    assert only_two.exit_code == 0 and "CASES 1 cases, 1 MATCH" in only_two.output
    slow = (project / "migrated" / "slow.sh")
    slow.write_text("sleep 5\n")
    timed = runner.invoke(app, ["verify", "--new", "sh migrated/slow.sh", "--timeout", "0.3", "--cases", one.id])
    assert timed.exit_code == 1 and "NEW_TIMEOUT" in timed.output


def test_verify_with_an_expected_file(project: Path, make_case) -> None:
    make_case()
    assert learn_it().exit_code == 0
    (project / "migrated" / "report.sh").write_text('mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho "finished $1"\n')
    declared = project / "expected.yaml"
    declared.write_text("version: 1\nexpect:\n  - artifact: stdout\n    kind: text_lines\n    max_lines: 1\n")
    result = runner.invoke(app, ["verify", "--expected", str(declared)])
    assert result.exit_code == 0 and "Verdict EXPECTED_ONLY" in result.output


def test_learn_and_verify_errors(project: Path, make_case, tmp_path: Path) -> None:
    assert runner.invoke(app, ["verify"]).exit_code == 2  # no cases yet
    make_case()
    assert runner.invoke(app, ["verify"]).exit_code == 2  # no golden yet
    assert "run blindspot learn first" in runner.invoke(app, ["verify"]).output
    assert learn_it("--cases", "zzzzzzzzzz").exit_code == 2
    assert runner.invoke(app, ["learn", "--runs", "1"]).exit_code == 2  # below the minimum


def test_learn_exit_code_for_unstable_cases_and_subset_merge(project: Path, make_case) -> None:
    (project / "legacy" / "report.sh").write_text('mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho "pid $$"\n')
    noisy = make_case()
    assert learn_it().exit_code == 0
    assert "stdout:\n  masks:\n  - pid" in Path("blindspot.rules.yaml").read_text() or "masks:" in Path("blindspot.rules.yaml").read_text()
    (project / "legacy" / "report.sh").write_text('mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho "run $$"\n')
    (project / "data" / "bad.txt").write_text("x\n")
    unstable = make_case("data/bad.txt")
    result = learn_it("--cases", unstable.id)
    assert result.exit_code == 1 and "UNSTABLE CASES" in result.output
    assert "pid" in Path("blindspot.rules.yaml").read_text()  # the earlier rule survives a subset run
    assert noisy.golden_dir.exists()
    verify = runner.invoke(app, ["verify"])
    assert "OLD_UNSTABLE" in verify.output


def test_report_command_renders_the_latest_run(project: Path, make_case, tmp_path: Path) -> None:
    make_case()
    assert runner.invoke(app, ["report"]).exit_code == 2  # nothing yet
    learn_it()
    runner.invoke(app, ["verify"])
    md = runner.invoke(app, ["report", "--format", "md"])
    assert md.exit_code == 0 and "# Blindspot report" in md.output and "**Verdict PASS**" in md.output
    page = tmp_path / "r.html"
    assert runner.invoke(app, ["report", "--format", "html", "--out", str(page)]).exit_code == 0
    assert "<h2>Cases</h2>" in page.read_text()


def test_verify_saves_the_full_diff_per_case(project: Path, make_case) -> None:
    case = make_case()
    assert learn_it().exit_code == 0
    (project / "migrated" / "report.sh").write_text('mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho "finished $1"\n')
    result = runner.invoke(app, ["verify"])
    assert result.exit_code == 1 and "full diff in .blindspot/runs/" in result.output
    saved = list(Path(".blindspot/runs").glob(f"*/{case.id}/stdout.diff"))
    assert len(saved) == 1 and "+finished data/in.txt" in saved[0].read_text()
