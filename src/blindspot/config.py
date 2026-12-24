"""Models and loaders for blindspot.yaml, expected.yaml and blindspot.rules.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ConfigError(Exception):
    """Bad config or missing file. The CLI maps this to exit code 2."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class FloatTol(_Model):
    """Numbers match when either the abs or the rel tolerance holds."""

    abs_: float = Field(default=0.0, alias="abs", ge=0)
    rel: float = Field(default=0.0, ge=0)


# ---------------------------------------------------------------- blindspot.yaml


class CmdSpec(_Model):
    cmd: list[str] = Field(min_length=1)


class NewSpec(CmdSpec):
    editable: list[str] = Field(default_factory=list)


class EnvSpec(_Model):
    pass_: list[str] = Field(default_factory=list, alias="pass")
    set_: dict[str, str] = Field(default_factory=dict, alias="set")


class LearnSpec(_Model):
    runs: int = Field(default=3, ge=2)
    delay_s: float = Field(default=1.1, ge=0)


FileFormat = Literal["text", "csv", "tsv", "json", "jsonl", "binary"]


class FileCompare(_Model):
    format: FileFormat
    key: Literal["auto"] | list[str] = "auto"
    header: bool = True
    float_tol: FloatTol | None = None


class CompareSpec(_Model):
    stdout: Literal["text"] = "text"
    stderr: Literal["ignore", "text"] = "ignore"
    exit_code: Literal["exact", "any_nonzero"] = "exact"
    files: dict[str, FileCompare] = Field(default_factory=dict)


class Manifest(_Model):
    """blindspot.yaml. For Mode A only the compare section is needed."""

    version: Literal[1] = 1
    name: str | None = None
    old: CmdSpec | None = None
    new: NewSpec | None = None
    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    env: EnvSpec = Field(default_factory=EnvSpec)
    timeout_s: float = Field(default=60, gt=0)
    learn: LearnSpec = Field(default_factory=LearnSpec)
    compare: CompareSpec = Field(default_factory=CompareSpec)

    def require_old(self) -> CmdSpec:
        if self.old is None:
            raise ConfigError("blindspot.yaml has no old.cmd (needed for Mode B)")
        return self.old

    def require_new(self) -> NewSpec:
        if self.new is None:
            raise ConfigError("blindspot.yaml has no new.cmd (needed for verify)")
        return self.new


# ----------------------------------------------------------------- expected.yaml

ExpectKind = Literal[
    "changed_cells",
    "missing_rows",
    "extra_rows",
    "changed_values",
    "missing_file",
    "extra_file",
    "schema",
    "text_lines",
]


class Expectation(_Model):
    artifact: str  # a path or a glob
    kind: ExpectKind
    columns: list[str] | None = None
    paths: list[str] | None = None
    where: dict[str, list[str]] | None = None  # matched on the CURRENT row
    max_rows: int | None = Field(default=None, ge=0)
    max_lines: int | None = Field(default=None, ge=0)


class ExpectedFile(_Model):
    version: Literal[1] = 1
    change: str | None = None
    expect: list[Expectation] = Field(default_factory=list)


# ------------------------------------------------------------ blindspot.rules.yaml


class ArtifactRules(_Model):
    masks: list[str] = Field(default_factory=list)
    order: Literal["sensitive", "insensitive"] = "sensitive"
    volatile_columns: list[str] = Field(default_factory=list)
    float_tol: FloatTol | None = None


class RulesFile(_Model):
    version: Literal[1] = 1
    artifacts: dict[str, ArtifactRules] = Field(default_factory=dict)


# ------------------------------------------------------------------------ loaders

T = TypeVar("T", bound=BaseModel)


def _read_yaml(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"file not found: {path}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {path}: {exc}") from exc
    if data is None:
        raise ConfigError(f"{path} is empty")
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a mapping at the top level")
    return data


def _load(model: type[T], path: Path) -> T:
    data = _read_yaml(path)
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        lines = [f"invalid config in {path}"]
        for err in exc.errors():
            where = ".".join(str(part) for part in err["loc"]) or "(top level)"
            lines.append(f"  {where} {err['msg']}")
        raise ConfigError("\n".join(lines)) from exc


def load_manifest(path: Path) -> Manifest:
    return _load(Manifest, path)


def load_expected(path: Path) -> ExpectedFile:
    return _load(ExpectedFile, path)


def load_rules(path: Path) -> RulesFile:
    return _load(RulesFile, path)

# ----------------------------------------------------------------------- blindspot init

INIT_TEMPLATE = """\
# Blindspot project file. Evidence on these outputs, not proof.
version: 1
name: my-project

# The script you trust today (old) and the one under review (new).
old:
  cmd: ["perl", "legacy/report.pl"]
new:
  cmd: ["python3", "migrated/report.py"]
  editable: ["migrated/report.py"]   # only the fix loop may edit these files

# Extra input files copied into every sandbox, and the output files to compare.
inputs: []     # for example ["config/*.ini"]
outputs: []    # for example ["out/*.csv", "out/*.json"]

# The sandbox starts with an empty environment. Only these variables exist.
env:
  pass: ["PATH"]
  set:
    TZ: "UTC"
    LC_ALL: "C.UTF-8"

timeout_s: 60
learn:
  runs: 3        # how often old runs per case to learn noise, minimum 2
  delay_s: 1.1   # pause between those runs

compare:
  stdout: text
  stderr: ignore       # or text
  exit_code: exact     # or any_nonzero
  files: {}
  # files:
  #   "out/*.csv":
  #     format: csv
  #     key: auto
  #     float_tol: { abs: 1.0e-9, rel: 1.0e-6 }
  #   "out/*.json":
  #     format: json
"""


def init_project(project_dir: Path) -> None:
    """Write a commented blindspot.yaml and create cases/ and .blindspot/."""
    target = project_dir / "blindspot.yaml"
    if target.exists():
        raise ConfigError("blindspot.yaml already exists, nothing was changed")
    target.write_text(INIT_TEMPLATE, encoding="utf-8")
    (project_dir / "cases").mkdir(exist_ok=True)
    (project_dir / ".blindspot").mkdir(exist_ok=True)
