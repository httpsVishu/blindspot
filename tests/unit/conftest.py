from collections.abc import Callable
from pathlib import Path

import pytest

from blindspot.cases import Case
from blindspot.config import load_manifest
from blindspot.record import record_case

MANIFEST = """\
version: 1
name: demo
old:
  cmd: ["sh", "legacy/report.sh"]
new:
  cmd: ["sh", "migrated/report.sh"]
inputs:
  - "config/*.ini"
outputs:
  - "out/*.txt"
env:
  pass: ["PATH"]
timeout_s: 20
"""

REPORT_SH = """\
mkdir -p out
tr a-z A-Z < "$1" > out/result.txt
echo "done $1"
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A small Mode B project. The old script upper-cases its input file."""
    root = tmp_path / "proj"
    for folder in ("legacy", "migrated", "config", "data", "cases"):
        (root / folder).mkdir(parents=True)
    (root / "blindspot.yaml").write_text(MANIFEST)
    (root / "legacy" / "report.sh").write_text(REPORT_SH)
    (root / "migrated" / "report.sh").write_text(REPORT_SH)
    (root / "config" / "app.ini").write_text("mode=fast\n")
    (root / "data" / "in.txt").write_text("hello\n")
    monkeypatch.chdir(root)
    return root


@pytest.fixture
def make_case(project: Path) -> Callable[..., Case]:
    """Record a case with the old script. Extra args default to the input file."""

    def _make(*args: str, stdin: bytes | None = None, name: str | None = None) -> Case:
        result = record_case(
            manifest=load_manifest(project / "blindspot.yaml"),
            command=["sh", "legacy/report.sh", *(args or ("data/in.txt",))],
            project_dir=project,
            cases_dir=project / "cases",
            stdin=stdin,
            name=name,
            max_cases=None,
        )
        assert result.case is not None
        return result.case

    return _make