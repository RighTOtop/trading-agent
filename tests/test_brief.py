"""The daily brief: time zones in code, schema and grounding checks, rendering, and the offline sample."""
import datetime as dt
import json

import pytest

from trading_agent.advisor.portfolio import demo_view
from trading_agent.brief import analyse, collect, pipeline, render, timez
from trading_agent.llm.replay import ScriptedBackend

MEL = "Australia/Melbourne"


def good(**kw):
    base = dict(headline="h", market=dict(recap="r", premarket="p", macro="m", news=[dict(id="M1", why="w")]),
                holdings=dict(summary="s", items=[dict(code="MSFT", level="ok", note="n")], news=[], alerts=[], suggestions=[]),
                opportunities=[dict(code="BRK.B", type="strength", why="w", risk="r")], events=None, filings=None,
                earnings="e", paper="p", decisions=[])
    return {**base, **kw}


# ---------------------------------------------------------------- time zones

@pytest.mark.parametrize("day, hm, expect", [
    (dt.date(2026, 12, 23), (8, 30), dt.datetime(2026, 12, 24, 0, 30)),     # the 2026-12-22 bug: not "tonight 23:30"
    (dt.date(2026, 12, 23), (9, 30), dt.datetime(2026, 12, 24, 1, 30)),     # US winter / Melbourne summer: 16 hours
    (dt.date(2026, 7, 1), (9, 30), dt.datetime(2026, 7, 1, 23, 30)),        # US summer / Melbourne winter: 14 hours
    (dt.date(2026, 10, 20), (14, 0), dt.datetime(2026, 10, 21, 5, 0)),      # both on daylight time: 15 hours
    (dt.date(2026, 3, 20), (9, 30), dt.datetime(2026, 3, 21, 0, 30)),       # US already on DST, Melbourne still on it: 15
])
def test_eastern_to_melbourne(day, hm, expect):
    assert timez.et_to_local(day, *hm, MEL) == expect


def test_rule_based_fallback_agrees_with_the_tz_database(monkeypatch):
    days = [dt.date(2026, 1, 1) + dt.timedelta(days=i) for i in range(0, 365, 3)]
    real = [timez.et_to_local(d, 9, 30, MEL) for d in days]
    monkeypatch.setattr(timez, "_HAVE_TZ", False)
    assert [timez.et_to_local(d, 9, 30, MEL) for d in days] == real


def test_time_note_names_the_right_night():
    note = timez.us_time_note(dt.datetime(2026, 12, 23, 22, 0), MEL, "en")
    assert "US Eastern date is 2026-12-23" in note and "12-24 00:30" in note and "12-24 01:30" in note
    assert "美东 9:30 开盘 = 12-24 01:30" in timez.us_time_note(dt.datetime(2026, 12, 23, 22, 0), MEL, "zh")


def test_after_midnight_local_is_still_the_same_us_session():
    assert timez.us_session_date(dt.datetime(2026, 12, 24, 0, 45), MEL) == dt.date(2026, 12, 23)


# ---------------------------------------------------------------- schema and grounding

def test_schema_check():
    assert not analyse.check_brief(good())
    assert analyse.check_brief({}) and analyse.check_brief(good(headline=""))
    bad_level = good()
    bad_level["holdings"]["items"][0]["level"] = "panic"
    assert any("level" in p for p in analyse.check_brief(bad_level))


def test_grounding_drops_what_is_not_in_the_data():
    a = good(opportunities=[dict(code="BRK.B", why="w", risk="r"), dict(code="PLTR", why="w", risk="r")])
    a["market"]["news"] = [dict(id="M1", why="real"), dict(id="M99", why="invented")]
    a["holdings"]["items"].append(dict(code="NFLX", level="alert", note="not held"))
    clean, dropped = analyse.ground(a, news_ids={"M1"}, holdings={"MSFT"}, data_text="BRK.B +0.5% pre-market; BRK.BX is another thing")
    assert [n["id"] for n in clean["market"]["news"]] == ["M1"]
    assert [i["code"] for i in clean["holdings"]["items"]] == ["MSFT"]
    assert [o["code"] for o in clean["opportunities"]] == ["BRK.B"]
    assert len(dropped) == 3 and a["market"]["news"][1]["id"] == "M99"          # the input is not modified


def test_ticker_match_is_whole_word():
    a = good(opportunities=[dict(code="AM", why="w", risk="r")])
    assert not analyse.ground(a, news_ids={"M1"}, holdings={"MSFT"}, data_text="AMD and AMZN moved")[0]["opportunities"]


def test_prompt_has_rules_data_and_computed_times():
    p = analyse.build_prompt("DATA-BLOCK", "Hold AMD until break-even.", dt.datetime(2026, 12, 23, 22, 0), "en", MEL)
    assert "DATA-BLOCK" in p and "Hold AMD until break-even." in p and "12-24 01:30" in p and "{rules}" not in p
    assert "（没有）" in analyse.build_prompt("d", "", dt.datetime(2026, 12, 23, 22, 0), "zh", MEL)


def test_analyse_repairs_once_then_gives_up():
    ok_reply, meta = analyse.analyse(ScriptedBackend(["not json", json.dumps(good())]), "BRK.B", "", news_ids={"M1"}, holdings={"MSFT"},
                                     now=dt.datetime(2026, 12, 23, 22, 0), tz=MEL)
    assert ok_reply["headline"] == "h" and meta["attempts"] == 2 and meta["dropped"] == []
    none, meta = analyse.analyse(ScriptedBackend(["nope", "still nope"]), "x", "", news_ids=set(), holdings=set(),
                                 now=dt.datetime(2026, 12, 23, 22, 0), tz=MEL)
    assert none is None and "invalid model output" in meta["error"]


# ---------------------------------------------------------------- rendering

def test_sample_page():
    page, meta = pipeline.demo()
    assert page.startswith("<!doctype html>") and "<script" not in page
    assert "Sample page." in page and "AMD" in page and "Next FOMC" in page
    assert len(meta["dropped"]) == 2 and "2 item(s) removed by the grounding check" in page
    assert "PLTR" not in page and "day -" not in page


def test_page_without_analysis_still_has_the_data():
    data = dict(market=dict(index=[dict(label="Nasdaq-100", t="QQQ", last=650.0, day=-1.2, pre=0.3)]), news=[], odds={}, sec={}, events=[])
    page = render.to_html(None, data, demo_view(), now=dt.datetime(2026, 12, 7, 22, 0), meta={"error": "usage limit"})
    assert "No interpretation was generated: usage limit" in page and "Nasdaq-100" in page and "TSM" in page


def test_page_escapes_everything_and_only_links_http():
    a = good(headline="<script>x</script>")
    a["market"]["news"] = [dict(id="M1", why="<b>w</b>"), dict(id="M2", why="js")]
    data = dict(market=dict(news=[dict(id="M1", headline="<img src=x>", url="https://example.com/a?b=1&c=2", source="s"),
                                  dict(id="M2", headline="click", url="javascript:alert(1)")]), news=[], odds={}, sec={}, events=[])
    page = render.to_html(a, data, None, now=dt.datetime(2026, 12, 7, 22, 0))
    assert "<script>" not in page and "<img" not in page and "<b>w</b>" not in page
    assert 'href="https://example.com/a?b=1&amp;c=2"' in page and "javascript:" not in page


def test_chinese_labels():
    page = render.to_html(good(), dict(market={}, news=[], odds={}, sec={}, events=[]), demo_view(),
                          now=dt.datetime(2026, 12, 7, 22, 0), lang="zh")
    assert "需要你决定的事" in page and "今天没有需要你决定的事。" in page and 'lang="zh"' in page


def test_portfolio_text_for_the_prompt():
    text = collect.portfolio_text(demo_view())
    assert "AMD: weight 20.6%" in text and "owner's note: Holding until it is back above cost." in text
    assert collect.portfolio_text(None).startswith("(no portfolio.json")


def test_full_run_without_a_model_writes_a_data_only_page(workspace):
    assert pipeline.main(run_collectors=False, backend=None) == 2
    page = (workspace / "brief_latest.html").read_text(encoding="utf-8")
    assert "No interpretation was generated" in page and (workspace / "brief_input.txt").exists()
    log = (workspace / "briefs" / "brief_log.jsonl").read_text(encoding="utf-8")
    assert json.loads(log.splitlines()[-1])["ok"] is False


def test_full_run_with_a_model(workspace):
    (workspace / "portfolio.json").write_text(json.dumps(dict(cash=1000, positions=[dict(ticker="MSFT", qty=2, cost=400.0)])))
    (workspace / "report_market.json").write_text(json.dumps(dict(holdings={"MSFT": {"last": 450.0}}, news=[dict(id="M1", headline="Fed day")])))
    (workspace / "holding_rules.md").write_text("MSFT: long-term hold.", encoding="utf-8")
    backend = ScriptedBackend([json.dumps(good(opportunities=[]))])
    assert pipeline.main(run_collectors=False, backend=backend) == 0
    assert "MSFT: long-term hold." in backend.prompts[0] and "MSFT: weight 47.4%" in backend.prompts[0]
    page = (workspace / "brief_latest.html").read_text(encoding="utf-8")
    assert "Fed day" in page and "No interpretation" not in page
