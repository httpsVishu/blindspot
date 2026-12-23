"""Finding model shared by every comparator, the matcher and the reports."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FindingKind = Literal[
    "changed_cells",
    "missing_rows",
    "extra_rows",
    "changed_values",
    "missing_file",
    "extra_file",
    "schema",
    "text_lines",
    "whitespace_only",
    "order_only",
    "new_crash",
    "unparseable",
    "binary_diff",
]
Status = Literal["EXPECTED", "UNEXPECTED", "UNKNOWN", "UNUSED_EXPECTATION"]
Severity = Literal["cosmetic", "semantic"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Example(_Model):
    key: str | None = None
    column: str | None = None
    current: str | None = None
    candidate: str | None = None


class NearestExpectation(_Model):
    index: int
    reason: str


class Finding(_Model):
    """One difference between current and candidate for one artifact."""

    artifact: str
    kind: FindingKind
    status: Status = "UNEXPECTED"  # the matcher (Day 4) may change it
    severity: Severity = "semantic"
    case: str | None = None  # Mode B only
    columns: list[str] = Field(default_factory=list)
    paths: list[str] = Field(default_factory=list)
    row_count: int = 0
    line_count: int = 0
    row_keys: list[str] = Field(default_factory=list)
    key_columns: list[str] = Field(default_factory=list, exclude=True)
    max_abs_diff: float | None = None
    examples: list[Example] = Field(default_factory=list)
    nearest_expectation: NearestExpectation | None = None
    note: str | None = None

    # Kept in memory for the matcher and the reports, left out of the result JSON.
    current_rows: list[dict[str, str]] = Field(default_factory=list, exclude=True)
    candidate_rows: list[dict[str, str]] = Field(default_factory=list, exclude=True)
    full_diff: str | None = Field(default=None, exclude=True)