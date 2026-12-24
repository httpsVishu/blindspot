from pathlib import Path

import pytest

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