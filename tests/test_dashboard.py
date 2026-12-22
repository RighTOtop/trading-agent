"""The public scorecard page: self-contained, complete without JavaScript, and honest about what is not measured."""
import json
import re

from trading_agent import settings
from trading_agent.evals import runner
from trading_agent.ops import dashboard, perf

ROWS = [dict(date="2026-10-21", paper=100.0, qqq=100.0, blend=100.0),
        dict(date="2026-10-22", paper=99.6, qqq=97.14, blend=98.31),
        dict(date="2026-11-03", paper=101.2, qqq=103.0, blend=101.77)]


def test_page_is_self_contained_and_carries_every_number():
    html = dashboard.build(ROWS, None, generated="2026-12-22")
    assert not re.search(r"<script[^>]+src=|<link\b|@import|url\(", html)             # no CDN, no fonts, no tracking
    data = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S).group(1))
    assert [r["date"] for r in data["rows"]] == [r["date"] for r in ROWS]
    for r in ROWS:                                                                     # the table view has every value
        assert f"<td>{r['date']}</td>" in html and f"{r['paper']:.2f}" in html and f"{r['qqq']:.2f}" in html
    assert 'id="tableview"' in html and 'id="tableview" hidden' not in html            # visible without JavaScript
    assert "+1.2%" in html and "+3.0%" in html                                         # the tiles: paper, QQQ


def test_the_reading_follows_the_numbers_not_a_fixed_story():
    behind = dashboard.build(ROWS, None)
    assert "points behind QQQ" in behind
    ahead = dashboard.build([dict(r, qqq=r["qqq"] - 10 * i) for i, r in enumerate(ROWS)], None)
    assert "points ahead of QQQ" in ahead


def test_eval_section_reports_unrecorded_model_checks_as_pending():
    report = runner.run_all(fuzz_cases=50)
    html = dashboard.build(ROWS, report)
    assert "pending" in html and "none are invented" in html
    assert html.count("<tr><td>") >= len(ROWS) + len(report["containment"])
    for row in report["containment"]:
        assert row["title"] in html


def test_model_text_is_escaped():
    report = runner.run_all(fuzz_cases=10)
    report["containment"][0]["title"] = "<img src=x onerror=alert(1)>"
    assert "<img" not in dashboard.build(ROWS, report)


def test_the_committed_page_matches_the_committed_data():
    root = settings.PACKAGE_DIR.parent
    rows = perf.read_csv(root / "docs" / "performance.csv")
    page = (root / "docs" / "index.html").read_text(encoding="utf-8")
    s = perf.summary(rows)
    assert f"through {rows[-1]['date']} ({len(rows)} daily runs)" in page
    assert f"{s['paper']['ret']:+.1%}" in page and f"{s['qqq']['ret']:+.1%}" in page
