"""Mode B. Run new once per case in a fresh sandbox and diff against golden."""

from __future__ import annotations

import json
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .cases import Case
from .compare.findings import Example, Finding
from .compare.text import compare_text
from .config import ConfigError, ExpectedFile, Manifest, RulesFile
from .diff import compare_pair, list_files, lookup
from .expected import classify
from .learn import STREAM_FILES
from .report import CaseResult, CaseStatus
from .sandbox import SandboxError, resolve_script_paths
from .snapshot import run_to_folder


@dataclass
class CaseOutcome:
    case: Case
    status: CaseStatus
    findings: list[Finding] = field(default_factory=list)
    detail: str = ""
    names: list[str] = field(default_factory=list)  # artifacts that were compared


@dataclass
class VerifyResult:
    outcomes: list[CaseOutcome] = field(default_factory=list)
    used: set[int] = field(default_factory=set)
    not_run: list[str] = field(default_factory=list)

    @property
    def findings(self) -> list[Finding]:
        return [f for outcome in self.outcomes for f in outcome.findings]

    @property
    def artifacts(self) -> list[str]:
        return [f"{o.case.id}/{name}" for o in self.outcomes for name in o.names]

    @property
    def names(self) -> list[str]:
        return sorted({name for o in self.outcomes for name in o.names})

    @property
    def case_results(self) -> list[CaseResult]:
        return [
            CaseResult(id=o.case.id, name=o.case.meta.name, status=o.status, detail=o.detail or None)
            for o in self.outcomes
        ]


def _exit_code(folder: Path) -> int | None:
    value = json.loads((folder / "exit_code.json").read_text(encoding="utf-8"))["exit_code"]
    return value if isinstance(value, int) else None


def _compare_exit_code(golden: int | None, new: int | None, mode: str) -> list[Finding]:
    if golden == new or (mode == "any_nonzero" and golden != 0 and new != 0):
        return []
    note = f"exit code was {golden}, now {new}"
    if golden == 0 and new != 0:
        return [Finding(artifact="exit_code", kind="new_crash", note=note)]
    return [
        Finding(
            artifact="exit_code",
            kind="changed_values",
            paths=["$.exit_code"],
            note=note,
            examples=[Example(key="$.exit_code", current=str(golden), candidate=str(new))],
        )
    ]


def compare_case(
    case: Case, run_dir: Path, manifest: Manifest, rules: RulesFile | None
) -> tuple[list[Finding], list[str]]:
    """Diff one run of new against the golden outputs of a case. Returns findings and names."""
    rule_table = rules.artifacts if rules is not None else {}
    file_table = manifest.compare.files
    golden = case.golden_dir
    findings: list[Finding] = []
    names = ["stdout"]

    findings += compare_text(
        (golden / "stdout").read_bytes(), (run_dir / "stdout").read_bytes(),
        artifact="stdout", rules=lookup(rule_table, "stdout"),
    )
    if manifest.compare.stderr == "text":
        names.append("stderr")
        findings += compare_text(
            (golden / "stderr").read_bytes(), (run_dir / "stderr").read_bytes(),
            artifact="stderr", rules=lookup(rule_table, "stderr"),
        )
    names.append("exit_code")
    findings += _compare_exit_code(
        _exit_code(golden), _exit_code(run_dir), manifest.compare.exit_code
    )

    golden_files = list_files(golden / "files") if (golden / "files").is_dir() else {}
    new_files = {rel: p for rel, p in list_files(run_dir).items() if rel not in STREAM_FILES}
    for rel in sorted(set(golden_files) | set(new_files)):
        names.append(rel)
        if rel not in new_files:
            findings.append(Finding(artifact=rel, kind="missing_file", note="in golden, not in the new run"))
        elif rel not in golden_files:
            findings.append(Finding(artifact=rel, kind="extra_file", note="in the new run, not in golden"))
        else:
            findings += compare_pair(
                rel, golden_files[rel], new_files[rel], lookup(file_table, rel), lookup(rule_table, rel)
            )
    return findings, names


def _unstable_reason(case: Case) -> str:
    try:
        items = json.loads(case.unstable_path.read_text(encoding="utf-8"))["unstable"]
        first = items[0]
        return f"{first['artifact']} {first['reason']}"
    except (OSError, ValueError, KeyError, IndexError):
        return "old was not stable across runs"


def _verify_one(
    case: Case,
    *,
    command: Sequence[str],
    manifest: Manifest,
    rules: RulesFile | None,
    expected: ExpectedFile | None,
    timeout_s: float,
) -> tuple[CaseOutcome, set[int]]:
    with tempfile.TemporaryDirectory(prefix="blindspot-verify-") as tmp:
        run_dir = Path(tmp) / "run"
        try:
            run = run_to_folder(
                [*command, *case.meta.args], manifest, run_dir,
                inputs_dir=case.inputs_dir, stdin=case.read_stdin(),
                timeout_s=timeout_s, nested=False,
            )
        except SandboxError as exc:
            return CaseOutcome(case, "ERROR", detail=str(exc)), set()
        if run.timed_out:
            detail = f"new command did not finish in {timeout_s:g} seconds"
            return CaseOutcome(case, "NEW_TIMEOUT", detail=detail), set()
        found, names = compare_case(case, run_dir, manifest, rules)

    found = [f.model_copy(update={"case": case.id}) for f in found]
    match = classify(found, expected)
    status: CaseStatus = "MATCH" if all(f.status == "EXPECTED" for f in match.findings) else "MISMATCH"
    return CaseOutcome(case, status, match.findings, names=names), match.used


def verify_cases(
    *,
    manifest: Manifest,
    cases: Sequence[Case],
    new_cmd: Sequence[str],
    project_dir: Path,
    rules: RulesFile | None,
    expected: ExpectedFile | None,
    timeout_s: float | None,
    fail_fast: bool,
) -> VerifyResult:
    command = resolve_script_paths(new_cmd, project_dir)
    timeout = timeout_s if timeout_s is not None else manifest.timeout_s
    result = VerifyResult()
    for index, case in enumerate(cases):
        if case.unstable_path.is_file():
            outcome = CaseOutcome(case, "OLD_UNSTABLE", detail=_unstable_reason(case))
        else:
            if not (case.golden_dir / "exit_code.json").is_file():
                raise ConfigError(f"case {case.id} has no golden outputs, run blindspot learn first")
            outcome, used = _verify_one(
                case, command=command, manifest=manifest, rules=rules,
                expected=expected, timeout_s=timeout,
            )
            result.used |= used
        result.outcomes.append(outcome)
        if fail_fast and outcome.status in ("MISMATCH", "NEW_TIMEOUT", "ERROR"):
            result.not_run = [c.id for c in cases[index + 1 :]]
            break
    return result