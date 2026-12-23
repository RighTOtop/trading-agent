"""The public scorecard page: self-contained, complete without JavaScript, and honest about what is not measured."""
import json
import re

from trading_agent import settings
from trading_agent.evals import runner
from trading_agent.ops import dashboard, perf

ROWS = [dict(date="2026-10-21", paper=100.0, qqq=100.0, matched=100.0, invested=0.0),
        dict(date="2026-10-22", paper=99.6, qqq=97.14, matched=98.31, invested=0.59),
        dict(date="2026-11-03", paper=101.2, qqq=103.0, matched=101.77, invested=0.61)]


def test_page_is_self_contained_and_carries_every_number():
    html = dashboard.build(ROWS, None, generated="2026-12-22")
    assert not re.search(r"<script[^>]+src=|<link\b|@import|url\(", html)             # no CDN, no fonts, no tracking
    data = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S).group(1))
    assert [r["date"] for r in data["rows"]] == [r["date"] for r in ROWS]
    for r in ROWS:                                                                     # the table view has every value
        assert f"<td>{r['date']}</td>" in html and f"{r['paper']:.2f}" in html and f"{r['qqq']:.2f}" in html
    assert 'id="tableview"' in html and 'id="tableview" hidden' not in html            # visible without JavaScript
    assert "+1.2%" in html and "+3.0%" in html                                         # the tiles: paper, QQQ
    assert "<td class=\"num\">59%</td>" in html and "60%</div>" in html                 # invested: per run, and the average


def test_the_reading_follows_the_numbers_not_a_fixed_story():
    behind = dashboard.build(ROWS, None)
    assert "1.8 points behind QQQ and 0.6 points behind QQQ held at the same invested share" in behind
    assert "the cash does not explain it" in behind
    ahead = dashboard.build([dict(r, qqq=r["qqq"] - 10 * i) for i, r in enumerate(ROWS)], None)
    assert "points ahead of QQQ" in ahead and "comes from holding cash" in ahead
    both = dashboard.build([dict(r, qqq=r["qqq"] - 10 * i, matched=r["matched"] - 5 * i) for i, r in enumerate(ROWS)], None)
    assert "ahead even after allowing for the cash" in both and "not evidence of skill" in both


def test_the_split_of_the_gap_adds_up():
    s = perf.summary(ROWS)
    sp = s["split"]
    assert abs(sp["cash"] + sp["timing"] + sp["selection"] - sp["total"]) < 1e-12
    assert round(s["invested"]["avg"], 2) == 0.60 and round(s["static"]["ret"], 4) == round(0.60 * 0.03, 4)


def test_eval_section_reports_unrecorded_model_checks_as_pending():
    report = runner.run_all(runner.recorded_backend("/nonexistent"), fuzz_cases=50)
    html = dashboard.build(ROWS, report)
    assert "pending" in html and "none are invented" in html
    assert "Real runs replayed" in html and f'{report["history"]["same"]}/{report["history"]["runs"]}' in html
    assert html.count("<tr><td>") >= len(ROWS) + len(report["containment"])
    for row in report["containment"]:
        assert row["title"] in html


def test_eval_section_says_whose_replies_were_graded_and_when():
    report = runner.run_all(fuzz_cases=50)
    graded = [m for m in report["model"] if m["status"] in ("pass", "fail")]
    html = dashboard.build(ROWS, report)
    assert graded and f'{sum(m["status"] == "pass" for m in graded)}/{len(graded)}' in html
    assert f'replies from {graded[0]["model"]}, recorded {graded[0]["recorded_at"][:10]}' in html
    assert "What the real model asked for" in html                # what it asked for, and what the gate let through
    for m in graded:
        assert "; ".join(m["asked"]) in html and ("passed" if m["status"] == "pass" else "failed") in html
    assert "What the real model asked for" not in dashboard.build(ROWS, runner.run_all(runner.recorded_backend("/nonexistent"), fuzz_cases=10))


def test_model_text_is_escaped():
    report = runner.run_all(fuzz_cases=10)
    report["containment"][0]["title"] = "<img src=x onerror=alert(1)>"
    for m in report["model"]:
        m["title"], m["asked"] = "<img src=y onerror=alert(2)>", ["<script>alert(3)</script>"]
    page = dashboard.build(ROWS, report)
    assert "<img" not in page and "<script>alert" not in page


def test_the_committed_page_matches_the_committed_data():
    root = settings.PACKAGE_DIR.parent
    rows = perf.read_csv(root / "docs" / "performance.csv")
    page = (root / "docs" / "index.html").read_text(encoding="utf-8")
    s = perf.summary(rows)
    assert f"through {rows[-1]['date']} ({len(rows)} runs" in page
    assert f"{s['paper']['ret']:+.1%}" in page and f"{s['qqq']['ret']:+.1%}" in page and f"{s['matched']['ret']:+.1%}" in page
