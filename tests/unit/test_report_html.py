import re
from html.parser import HTMLParser
from pathlib import Path

from blindspot.compare.csv import compare_csv
from blindspot.compare.findings import Finding
from blindspot.compare.json import compare_json
from blindspot.config import ArtifactRules, ExpectedFile, RulesFile
from blindspot.expected import classify
from blindspot.report import FOOTER, build_report, render_html, render_report

CUR = "contract,month,fee,rounding\nCL,2026-12,1.00,0.01\nNG,2026-12,2.00,0.02\nHO,2026-12,3.00,0.03\nZZ,2026-12,4.00,0.04\n"
NEW = "contract,month,fee,rounding\nCL,2026-12,1.50,0.01\nNG,2026-12,2.50,0.02\nHO,2026-12,3.00,0.09\n"
FEE = {"artifact": "out/fees.csv", "kind": "changed_cells", "columns": ["fee"], "where": {"contract": ["CL", "NG"]}}
TOTAL = {"artifact": "out/summary.json", "kind": "changed_values", "paths": ["$.totals.fee"]}


def demo(extra: list[dict] | None = None, **kw):
    expected = ExpectedFile.model_validate(
        {"version": 1, "change": "Fee update", "expect": [FEE, TOTAL, *(extra or [])]}
    )
    findings = compare_csv(CUR.encode(), NEW.encode(), artifact="out/fees.csv")
    findings += compare_json(b'{"totals":{"fee":6}}', b'{"totals":{"fee":7}}', artifact="out/summary.json")
    match = classify(findings, expected)
    return build_report(
        artifacts=["out/fees.csv", "out/summary.json"],
        findings=match.findings,
        expected=expected,
        used=match.used,
        **kw,
    )


class Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.tags: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        self.tags.append(tag)
        if tag not in ("meta", "br", "input", "link"):
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack.pop() != tag:
            self.errors.append(tag)


def test_page_is_well_formed_and_self_contained() -> None:
    html = render_html(demo())
    parser = Collector()
    parser.feed(html)
    assert parser.errors == [] and parser.stack == []
    assert "<script" not in html and "http://" not in html and "https://" not in html
    assert html.startswith("<!doctype html>")


def test_verdict_counts_and_order() -> None:
    html = render_html(demo())
    assert "<h1>ATTENTION</h1>" in html
    assert 'class="verdict bad"' in html
    assert "Change declared Fee update" in html
    assert html.index("<h2>Attention</h2>") < html.index("<h2>Expected</h2>") < html.index("<h2>Noise</h2>")
    assert html.count("<article") == 2
    assert "<summary>2 expected findings</summary>" in html
    assert "column not listed (rounding)" in html
    assert "covered by entry 0" in html
    assert "WARNING" in html and "noise not learned" in html
    assert FOOTER in html


def test_unused_expectation_and_clean_tone() -> None:
    html = render_html(demo([{"artifact": "out/x.csv", "kind": "extra_rows"}]))
    assert "UNUSED_EXPECTATION" in html and "expectation 2 matched nothing" in html
    clean = render_html(build_report(artifacts=["a"], findings=[], rules=RulesFile()))
    assert 'class="verdict ok"' in clean and "<h1>CLEAN</h1>" in clean
    assert "no noise rules applied" in clean and "<h2>Attention</h2>" not in clean


def test_user_data_is_escaped() -> None:
    finding = Finding(artifact="<script>alert(1)</script>.csv", kind="missing_file", note="a <b> & c")
    html = render_html(build_report(artifacts=["x"], findings=[finding]))
    assert "<script>alert" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;.csv" in html and "a &lt;b&gt; &amp; c" in html


def test_noise_rules_are_listed() -> None:
    rules = RulesFile(artifacts={"out/*.csv": ArtifactRules(volatile_columns=["run_id"])})
    html = render_html(demo(rules=rules))
    assert "volatile columns run_id" in html and "noise not learned" not in html


def test_cosmetic_notes_section() -> None:
    cosmetic = compare_csv(b"id,v\n1,2\n", b"v,id\n2,1\n", artifact="a.csv")
    html = render_html(build_report(artifacts=["a.csv"], findings=cosmetic, allow_cosmetic=True))
    assert "<h2>Notes</h2>" in html and "cosmetic notes" in html and "<h1>CLEAN</h1>" in html


def test_render_report_dispatches_html(tmp_path: Path) -> None:
    report = demo()
    assert render_report(report, "html") == render_html(report)
    assert re.search(r"run \d{4}-\d\d-\d\dT\d\d-\d\d-\d\dZ", render_html(report))