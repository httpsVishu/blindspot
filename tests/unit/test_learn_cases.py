import json
from pathlib import Path

import pytest

from blindspot.config import ArtifactRules, ConfigError, FloatTol, RulesFile, load_manifest
from blindspot.learn import (
    learn_cases,
    merge_rule_files,
    merge_rules,
    render_cases_learn_result,
)


def learn(project: Path, cases: list, *, runs: int = 2, manifest=None, sleep=lambda _: None):
    return learn_cases(
        manifest=manifest or load_manifest(project / "blindspot.yaml"),
        cases=cases, project_dir=project, runs=runs, delay_s=0, sleep=sleep,
    )


def old_script(project: Path, text: str) -> None:
    (project / "legacy" / "report.sh").write_text(text)


def test_a_stable_case_gets_a_golden_and_no_rules(project: Path, make_case) -> None:
    case = make_case()
    result = learn(project, [case])
    assert result.rules.artifacts == {} and result.cases[0].stable
    golden = case.golden_dir
    assert (golden / "stdout").read_text() == "done data/in.txt\n"
    assert (golden / "files" / "out" / "result.txt").read_text() == "HELLO\n"
    assert json.loads((golden / "exit_code.json").read_text()) == {"exit_code": 0, "timed_out": False}
    assert (golden / "stderr").exists() and not case.unstable_path.exists()


def test_noise_between_runs_becomes_a_rule(project: Path, make_case) -> None:
    old_script(project, 'mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho "pid $$"\n')
    case = make_case()
    result = learn(project, [case])
    assert result.rules.artifacts["stdout"].masks == ["pid"]
    assert (case.golden_dir / "stdout").read_text().startswith("pid ")


def test_unexplained_noise_makes_the_case_unstable(project: Path, make_case) -> None:
    old_script(project, 'mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho "run $$"\n')
    case = make_case()
    result = learn(project, [case])
    assert not result.cases[0].stable and not case.golden_dir.exists()
    marker = json.loads(case.unstable_path.read_text())["unstable"][0]
    assert marker["artifact"] == "stdout" and marker["reason"].startswith("differences remain")
    assert result.rules.artifacts == {}


def test_an_exit_code_that_changes_between_runs_is_unstable(project: Path, make_case) -> None:
    old_script(project, "echo hi\nexit $(( $$ % 200 + 1 ))\n")
    result = learn(project, [make_case()])
    problem = result.cases[0].unstable[0]
    assert problem.artifact == "exit_code" and "exit code differs" in problem.reason


def test_an_old_command_that_times_out_is_unstable(project: Path, make_case) -> None:
    case = make_case()
    old_script(project, "sleep 5\n")
    manifest = load_manifest(project / "blindspot.yaml").model_copy(update={"timeout_s": 0.3})
    result = learn(project, [case], manifest=manifest)
    assert result.cases[0].unstable[0].reason == "old command timed out"


def test_relearning_a_fixed_case_clears_the_unstable_marker(project: Path, make_case) -> None:
    old_script(project, 'mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho "run $$"\n')
    case = make_case()
    learn(project, [case])
    assert case.unstable_path.exists()
    old_script(project, 'mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho fixed\n')
    assert learn(project, [case]).cases[0].stable
    assert not case.unstable_path.exists() and (case.golden_dir / "stdout").read_text() == "fixed\n"


def test_stderr_noise_only_matters_when_stderr_is_compared(project: Path, make_case) -> None:
    old_script(project, 'mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho "err $$" >&2\n')
    case = make_case()
    assert learn(project, [case]).cases[0].stable
    manifest = load_manifest(project / "blindspot.yaml")
    strict = manifest.model_copy(update={"compare": manifest.compare.model_copy(update={"stderr": "text"})})
    result = learn(project, [case], manifest=strict)
    assert result.cases[0].unstable[0].artifact == "stderr"


def test_rules_are_merged_across_cases(project: Path, make_case) -> None:
    (project / "data" / "pid.txt").write_text("x\n")
    old_script(
        project,
        'mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\ncase "$1" in *pid*) echo "pid $$";; *) echo calm;; esac\n',
    )
    calm, noisy = make_case("data/in.txt"), make_case("data/pid.txt")
    result = learn(project, [calm, noisy])
    assert result.rules.artifacts["stdout"].masks == ["pid"]
    assert all(c.stable for c in result.cases)


def test_delay_runs_between_runs_only(project: Path, make_case) -> None:
    pauses: list[float] = []
    learn_cases(
        manifest=load_manifest(project / "blindspot.yaml"), cases=[make_case()],
        project_dir=project, runs=3, delay_s=1.1, sleep=pauses.append,
    )
    assert pauses == [1.1, 1.1]


def test_at_least_two_runs_are_needed(project: Path, make_case) -> None:
    with pytest.raises(ConfigError, match="at least two runs"):
        learn(project, [make_case()], runs=1)


def test_merge_rules() -> None:
    a = ArtifactRules(masks=["pid"], volatile_columns=["a"], float_tol=FloatTol(rel=1e-7))
    b = ArtifactRules(masks=["iso_timestamp"], order="insensitive", float_tol=FloatTol(abs_=1e-9, rel=1e-6))
    merged = merge_rules(a, b)
    assert merged.masks == ["iso_timestamp", "pid"] and merged.order == "insensitive"
    assert merged.volatile_columns == ["a"]
    assert merged.float_tol is not None and merged.float_tol.rel == 1e-6 and merged.float_tol.abs_ == 1e-9
    assert merge_rules(ArtifactRules(), a).float_tol == a.float_tol
    files = merge_rule_files(RulesFile(artifacts={"x": a}), RulesFile(artifacts={"x": b, "y": a}))
    assert set(files.artifacts) == {"x", "y"} and files.artifacts["x"] == merged


def test_render(project: Path, make_case) -> None:
    old_script(project, 'mkdir -p out\ntr a-z A-Z < "$1" > out/result.txt\necho "pid $$"\n')
    case = make_case()
    text = render_cases_learn_result(learn(project, [case]), Path("blindspot.rules.yaml"), True, 2)
    assert "Learned noise rules from 1 cases, 2 runs each" in text
    assert "1 rules created, 0 unstable cases, 1 cases have a golden" in text
    assert "replaced the file that was there" in text and "  stdout masks pid" in text
    old_script(project, 'mkdir -p out\necho "run $$"\n')
    text = render_cases_learn_result(learn(project, [make_case("data/in.txt", name="x")]), Path("r.yaml"), False, 2)
    assert "UNSTABLE CASES, left out of every verdict" in text and text.endswith("evidence on these outputs, not proof")