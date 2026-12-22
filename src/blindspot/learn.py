"""Noise learning. Mode A today, Mode B (per-case runs) on Days 10 and 11."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .compare.findings import Example, Finding
from .compare.text import prepare_text
from .config import ArtifactRules, ConfigError, FileCompare, FloatTol, Manifest, RulesFile
from .diff import compare_pair, list_files, lookup
from .masks import masks_matching

JITTER_CAP = 1e-6
JITTER_FACTOR = 10
MAX_REGION_LINES = 10


@dataclass
class Unstable:
    artifact: str
    reason: str
    region: list[str] = field(default_factory=list)


@dataclass
class LearnResult:
    rules: RulesFile = field(default_factory=RulesFile)
    unstable: list[Unstable] = field(default_factory=list)
    no_noise: int = 0  # artifacts that matched across the snapshots without any rule


# ------------------------------------------------------------------------ helpers


def _num(value: str | None) -> float | None:
    if value is None or not value or "_" in value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _findings(
    rel: str, paths: Sequence[Path], cfg: FileCompare | None, rules: ArtifactRules
) -> list[Finding]:
    return [f for other in paths[1:] for f in compare_pair(rel, paths[0], other, cfg, rules)]


def _differing_lines(paths: Sequence[Path]) -> list[str]:
    """Lines that are not matched one for one between the first snapshot and another."""
    base = Counter(prepare_text(paths[0].read_bytes()).split("\n"))
    lines: list[str] = []
    for other in paths[1:]:
        text = Counter(prepare_text(other.read_bytes()).split("\n"))
        lines += list((base - text).elements()) + list((text - base).elements())
    return lines


def _numeric_pairs(findings: Sequence[Finding]) -> list[tuple[float, float]] | None:
    """The differing number pairs, or None when any difference is not numeric."""
    pairs: list[tuple[float, float]] = []
    for f in findings:
        if f.kind == "changed_cells":
            column = f.columns[0]
            for cur, new in zip(f.current_rows, f.candidate_rows, strict=True):
                a, b = _num(cur[column]), _num(new[column])
                if a is None or b is None:
                    return None
                pairs.append((a, b))
        elif f.kind == "changed_values" and f.examples:
            a, b = _num(f.examples[0].current), _num(f.examples[0].candidate)
            if a is None or b is None:
                return None
            pairs.append((a, b))
        else:
            return None
    return pairs


def _volatile_columns(findings: Sequence[Finding]) -> list[str]:
    """Columns with a non-numeric difference for the same key across snapshots."""
    columns: set[str] = set()
    for f in findings:
        if f.kind != "changed_cells":
            continue
        column = f.columns[0]
        for cur, new in zip(f.current_rows, f.candidate_rows, strict=True):
            if _num(cur[column]) is None or _num(new[column]) is None:
                columns.add(column)
                break
    return sorted(columns)


def _max_relative_gap(pairs: Sequence[tuple[float, float]]) -> float | None:
    gap = 0.0
    for a, b in pairs:
        if not (math.isfinite(a) and math.isfinite(b)):
            return None
        scale = max(abs(a), abs(b))
        if scale:
            gap = max(gap, abs(a - b) / scale)
    return gap if gap > 0 else None


def _example_text(ex: Example) -> str:
    head = " ".join(part for part in (ex.key, ex.column) if part)
    if ex.current is not None and ex.candidate is not None:
        body = f"{ex.current} -> {ex.candidate}"
    elif ex.current is not None:
        body = f"only in current {ex.current}"
    elif ex.candidate is not None:
        body = f"only in candidate {ex.candidate}"
    else:
        body = ""
    return f"{head} {body}".strip()


def _region(findings: Sequence[Finding]) -> list[str]:
    lines: list[str] = []
    for f in findings:
        detail = ", ".join(f.columns or f.paths)
        head = f"{f.kind} [{detail}]" if detail else f.kind
        if f.examples:
            lines += [f"{head} {_example_text(ex)}" for ex in f.examples[:3]]
        else:
            lines.append(f"{head} {f.note or ''}".strip())
    return lines[:MAX_REGION_LINES]


# --------------------------------------------------------------------- the tests


def _learn_one(
    rel: str, paths: Sequence[Path], cfg: FileCompare | None
) -> ArtifactRules | Unstable | None:
    """Run the tests of section 12 in order. Stop as soon as the snapshots match."""
    rules = ArtifactRules()
    found = _findings(rel, paths, cfg, rules)
    if not found:
        return None
    if any(f.kind in ("binary_diff", "unparseable") for f in found):
        what = "binary content differs" if found[0].kind == "binary_diff" else "file cannot be parsed"
        return Unstable(rel, what, _region(found))

    # 1. order test
    trial = rules.model_copy(update={"order": "insensitive"})
    if not _findings(rel, paths, cfg, trial):
        return trial

    # 2. mask test, keeping only masks that match inside a differing region
    masks = masks_matching(_differing_lines(paths))
    if masks:
        rules = rules.model_copy(update={"masks": masks})
        found = _findings(rel, paths, cfg, rules)
        if not found:
            return rules
        trial = rules.model_copy(update={"order": "insensitive"})
        if not _findings(rel, paths, cfg, trial):
            return trial

    # 3. column test, tables only. Columns whose cells change to non-numbers are volatile.
    volatile = _volatile_columns(found)
    if volatile:
        rules = rules.model_copy(update={"volatile_columns": volatile})
        found = _findings(rel, paths, cfg, rules)
        if not found:
            return rules

    # 4. jitter test, only when every remaining difference is a number
    pairs = _numeric_pairs(found)
    gap = _max_relative_gap(pairs) if pairs else None
    if gap is not None:
        tolerance = float(f"{min(JITTER_FACTOR * gap, JITTER_CAP):.3g}")  # readable in the rules file
        trial = rules.model_copy(update={"float_tol": FloatTol(rel=tolerance)})
        found_after = _findings(rel, paths, cfg, trial)
        if not found_after:
            return trial
        found = found_after

    # 5. still different
    kinds = {f.kind for f in found}
    if kinds & {"missing_rows", "extra_rows"}:
        reason = (
            "rows differ between snapshots, a changing column may be part of the key, "
            "set the key in blindspot.yaml"
        )
    elif gap is not None:
        reason = (
            f"numeric differences are larger than the jitter limit of {JITTER_CAP:g} "
            f"(largest relative gap {gap:.3g}), edit the rules file by hand if they are noise"
        )
    else:
        reason = "differences remain after the order, mask, column and jitter tests"
    return Unstable(rel, reason, _region(found))


def learn_noise(snapshots: Sequence[Path], manifest: Manifest | None = None) -> LearnResult:
    """Learn noise rules from two or more snapshots of the same CURRENT outputs."""
    if len(snapshots) < 2:
        raise ConfigError("noise learning needs at least two snapshots")
    for folder in snapshots:
        if not folder.is_dir():
            raise ConfigError(f"snapshot folder not found: {folder}")

    listings = [list_files(folder) for folder in snapshots]
    file_table = manifest.compare.files if manifest is not None else {}
    result = LearnResult()
    for rel in sorted(set().union(*listings)):
        absent = [i + 1 for i, files in enumerate(listings) if rel not in files]
        if absent:
            result.unstable.append(Unstable(rel, f"file missing in snapshot {absent[0]}"))
            continue
        outcome = _learn_one(rel, [files[rel] for files in listings], lookup(file_table, rel))
        if outcome is None:
            result.no_noise += 1
        elif isinstance(outcome, Unstable):
            result.unstable.append(outcome)
        else:
            result.rules.artifacts[rel] = outcome
    return result


# -------------------------------------------------------------- output and files


def rules_to_yaml(rules: RulesFile) -> str:
    artifacts = {
        name: rule.model_dump(by_alias=True, exclude_defaults=True)
        for name, rule in rules.artifacts.items()
    }
    body = yaml.safe_dump({"version": 1, "artifacts": artifacts}, sort_keys=False)
    return "# Learned by blindspot learn-noise. Review every rule before trusting it.\n" + body


def render_learn_result(result: LearnResult, out: Path, replaced: bool, snapshots: int) -> str:
    lines = [f"Learned noise rules from {snapshots} snapshots"]
    lines.append(f"{len(result.rules.artifacts)} rules created, {len(result.unstable)} unstable")
    lines.append(f"Wrote {out}" + (" and replaced the file that was there" if replaced else ""))
    if result.rules.artifacts:
        lines += ["", "RULES"]
        for name, rule in result.rules.artifacts.items():
            parts = []
            if rule.masks:
                parts.append(f"masks {', '.join(rule.masks)}")
            if rule.order == "insensitive":
                parts.append("order insensitive")
            if rule.volatile_columns:
                parts.append(f"volatile columns {', '.join(rule.volatile_columns)}")
            if rule.float_tol is not None:
                parts.append(f"float tolerance rel {rule.float_tol.rel:g}")
            lines.append(f"  {name} {', '.join(parts)}")
    if result.unstable:
        lines += ["", "UNSTABLE, not covered by any rule"]
        for item in result.unstable:
            lines.append(f"  {item.artifact} {item.reason}")
            lines += [f"    {row}" for row in item.region]
    lines += ["", f"{result.no_noise} artifacts matched without any rule"]
    lines.append("Run learn-noise again on another day, noise that only shows across days or machines is not visible in back-to-back snapshots.")
    lines += ["", "evidence on these outputs, not proof"]
    return "\n".join(lines)