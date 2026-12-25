from pathlib import Path

import pytest

from blindspot.compare.findings import Finding
from blindspot.config import ExpectedFile, load_manifest
from blindspot.learn import learn_cases
from blindspot.report import build_report
from blindspot.verify import verify_cases

NEW = ["sh", "migrated/report.sh"]
BASE = 'mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\n'


def script(project: Path, which: str, text: str) -> None:
    (project / which / "report.sh").write_text(text)


def prepare(project: Path, cases: list, *, manifest=None):
    manifest = manifest or load_manifest(project / "blindspot.yaml")
    learned = learn_cases(
        manifest=manifest, cases=cases, project_dir=project, runs=2, delay_s=0, sleep=lambda _: None
    )
    return manifest, learned.rules


def verify(project: Path, cases: list, manifest, rules, **kw):
    options = {"new_cmd": NEW, "expected": None, "timeout_s": None, "fail_fast": False}
    options.update(kw)
    return verify_cases(
        manifest=manifest, cases=cases, project_dir=project, rules=rules, **options
    )


def only(result) -> list[Finding]:
    return result.findings


def test_identical_new_matches(project: Path, make_case) -> None:
    case = make_case()
    manifest, rules = prepare(project, [case])
    result = verify(project, [case], manifest, rules)
    assert [o.status for o in result.outcomes] == ["MATCH"] and only(result) == []
    assert result.artifacts == [f"{case.id}/stdout", f"{case.id}/exit_code", f"{case.id}/out/result.txt"]


def test_a_changed_stdout_is_a_mismatch_with_the_case_id(project: Path, make_case) -> None:
    case = make_case()
    manifest, rules = prepare(project, [case])
    script(project, "migrated", BASE + 'echo "finished $1"\n')
    result = verify(project, [case], manifest, rules)
    assert result.outcomes[0].status == "MISMATCH"
    (f,) = only(result)
    assert (f.artifact, f.kind, f.case) == ("stdout", "text_lines", case.id)


def test_changed_missing_and_extra_output_files(project: Path, make_case) -> None:
    case = make_case()
    manifest, rules = prepare(project, [case])
    script(project, "migrated", 'mkdir -p out\ntr A-Z a-z < "$1" > out/result.txt\necho "done $1"\n')
    assert {(f.artifact, f.kind) for f in only(verify(project, [case], manifest, rules))} == {("out/result.txt", "text_lines")}
    script(project, "migrated", 'echo "done $1"\n')
    assert {(f.artifact, f.kind) for f in only(verify(project, [case], manifest, rules))} == {("out/result.txt", "missing_file")}
    script(project, "migrated", BASE + 'echo "done $1"\necho x > out/extra.txt\n')
    assert {(f.artifact, f.kind) for f in only(verify(project, [case], manifest, rules))} == {("out/extra.txt", "extra_file")}


def test_a_new_crash(project: Path, make_case) -> None:
    case = make_case()
    manifest, rules = prepare(project, [case])
    script(project, "migrated", BASE + 'echo "done $1"\nexit 3\n')
    (f,) = only(verify(project, [case], manifest, rules))
    assert (f.artifact, f.kind, f.note) == ("exit_code", "new_crash", "exit code was 0, now 3")


def test_exit_code_modes(project: Path, make_case) -> None:
    script(project, "legacy", BASE + 'echo "done $1"\nexit 2\n')
    case = make_case()
    manifest, rules = prepare(project, [case])
    script(project, "migrated", BASE + 'echo "done $1"\nexit 3\n')
    (f,) = only(verify(project, [case], manifest, rules))
    assert (f.kind, f.paths) == ("changed_values", ["$.exit_code"])
    loose = manifest.model_copy(update={"compare": manifest.compare.model_copy(update={"exit_code": "any_nonzero"})})
    assert only(verify(project, [case], loose, rules)) == []
    script(project, "migrated", BASE + 'echo "done $1"\n')
    (g,) = only(verify(project, [case], loose, rules))
    assert g.kind == "changed_values" and g.note == "exit code was 2, now 0"


def test_a_slow_new_command_is_a_timeout(project: Path, make_case) -> None:
    case = make_case()
    manifest, rules = prepare(project, [case])
    script(project, "migrated", "sleep 5\n")
    result = verify(project, [case], manifest, rules, timeout_s=0.3)
    assert result.outcomes[0].status == "NEW_TIMEOUT" and "did not finish in 0.3 seconds" in result.outcomes[0].detail


def test_a_command_that_cannot_start_is_an_error_case(project: Path, make_case) -> None:
    case = make_case()
    manifest, rules = prepare(project, [case])
    result = verify(project, [case], manifest, rules, new_cmd=["no-such-command-xyz"])
    assert result.outcomes[0].status == "ERROR" and "cannot start" in result.outcomes[0].detail


def test_unstable_cases_are_skipped(project: Path, make_case) -> None:
    script(project, "legacy", BASE + 'echo "run $$"\n')
    unstable = make_case()
    manifest, rules = prepare(project, [unstable])
    script(project, "legacy", BASE + 'echo "done $1"\n')
    stable = make_case("config/app.ini")
    prepare(project, [stable])
    result = verify(project, [unstable, stable], manifest, rules)
    assert [o.status for o in result.outcomes] == ["OLD_UNSTABLE", "MATCH"]
    assert "stdout differences remain" in result.outcomes[0].detail
    report = build_report(mode="verify", artifacts=result.artifacts, findings=result.findings, cases=result.case_results)
    assert report.verdict == "PASS"


def test_a_case_without_golden_is_a_config_error(project: Path, make_case) -> None:
    from blindspot.config import ConfigError

    case = make_case()
    with pytest.raises(ConfigError, match="has no golden outputs, run blindspot learn first"):
        verify(project, [case], load_manifest(project / "blindspot.yaml"), None)


def test_expected_changes_are_matched_per_case(project: Path, make_case) -> None:
    case = make_case()
    manifest, rules = prepare(project, [case])
    script(project, "migrated", BASE + 'echo "finished $1"\n')
    expected = ExpectedFile.model_validate(
        {"version": 1, "expect": [{"artifact": "stdout", "kind": "text_lines", "max_lines": 1},
                                  {"artifact": "other", "kind": "extra_file"}]}
    )
    result = verify(project, [case], manifest, rules, expected=expected)
    assert result.outcomes[0].status == "MATCH" and result.used == {0}
    assert result.findings[0].status == "EXPECTED"
    report = build_report(mode="verify", artifacts=result.artifacts, findings=result.findings,
                          expected=expected, used=result.used, cases=result.case_results)
    assert report.verdict == "ATTENTION" and report.summary.unused_expectations == 1


def test_learned_rules_decide_what_is_noise(project: Path, make_case) -> None:
    script(project, "legacy", BASE + 'echo "pid $$"\n')
    case = make_case()
    manifest, rules = prepare(project, [case])
    script(project, "migrated", BASE + 'echo "pid $$"\n')
    assert verify(project, [case], manifest, rules).outcomes[0].status == "MATCH"
    assert verify(project, [case], manifest, None).outcomes[0].status == "MISMATCH"


def test_fail_fast_stops_at_the_first_failure(project: Path, make_case) -> None:
    (project / "data" / "two.txt").write_text("two\n")
    one, two = make_case("data/in.txt"), make_case("data/two.txt")
    manifest, rules = prepare(project, [one, two])
    script(project, "migrated", BASE + 'echo "finished $1"\n')
    result = verify(project, [one, two], manifest, rules, fail_fast=True)
    assert len(result.outcomes) == 1 and result.not_run == [two.id]
    assert len(verify(project, [one, two], manifest, rules).outcomes) == 2


def test_stderr_is_ignored_unless_it_is_compared(project: Path, make_case) -> None:
    case = make_case()
    manifest, rules = prepare(project, [case])
    script(project, "migrated", BASE + 'echo "done $1"\necho warning >&2\n')
    assert verify(project, [case], manifest, rules).outcomes[0].status == "MATCH"
    strict = manifest.model_copy(update={"compare": manifest.compare.model_copy(update={"stderr": "text"})})
    prepare(project, [case], manifest=strict)
    (f,) = only(verify(project, [case], strict, rules))
    assert f.artifact == "stderr"


def test_the_case_stdin_reaches_the_new_command(project: Path, make_case) -> None:
    script(project, "legacy", 'cat\n')
    case = make_case(stdin=b"typed\n")
    manifest, rules = prepare(project, [case])
    script(project, "migrated", 'cat\n')
    assert verify(project, [case], manifest, rules).outcomes[0].status == "MATCH"
    script(project, "migrated", 'echo other\n')
    assert verify(project, [case], manifest, rules).outcomes[0].status == "MISMATCH"