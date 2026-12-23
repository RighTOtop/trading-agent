"""The advisor: view arithmetic, the policy linter, the propose-lint-revise loop and the renderers."""
import json
from pathlib import Path

import pytest

from trading_agent import settings
from trading_agent.advisor import quotes, render
from trading_agent.advisor.advise import advise, build_prompt
from trading_agent.advisor.policy import Policy, check_advice, lint
from trading_agent.advisor.portfolio import build_view, demo_view, load_portfolio
from trading_agent.llm.replay import ReplayBackend, ScriptedBackend

QUOTES = {"AAA": {"last": 100.0, "pre": 102.0, "ma50": 110.0, "high_52w": 150.0}, "BBB": {"last": 50.0, "ma50": 40.0},
          "CCC": {"last": 20.0}}
PORTFOLIO = {"as_of": "2026-01-02", "cash": 4000.0, "positions": [
    {"ticker": "AAA", "qty": 30, "cost": 120.0, "theme": "tech"}, {"ticker": "BBB", "qty": 40, "cost": 45.0, "theme": "tech"},
    {"ticker": "ZZZ", "qty": 5, "cost": 9.0}]}


@pytest.fixture
def view():
    return build_view(PORTFOLIO, QUOTES, 0.20)


def ticket(**kw):
    base = dict(ticker="CCC", side="BUY", qty=5, limit=20.0, tif="DAY", trigger="t", abandon_if="a", rationale="r")
    return {**base, **kw}


def advice(*tickets, **kw):
    return dict(summary="s", positions=[], tickets=list(tickets), risks=[], no_action_reason=None if tickets else "nothing to do", **kw)


def codes(findings, level="block"):
    return {f.code for f in findings if f.level == level}


# ---------------------------------------------------------------- view

def test_view_arithmetic(view):
    assert view["equity"] == 30 * 102 + 40 * 50 + 4000 == 9060            # pre-market price when there is one
    assert view["cash_pct"] == pytest.approx(4000 / 9060, abs=1e-4)
    assert view["deployable_cash"] == pytest.approx(4000 - 0.2 * 9060)    # only cash above the target
    aaa = view["positions"][0]
    assert aaa["ticker"] == "AAA" and aaa["pl_pct"] == pytest.approx(102 / 120 - 1, abs=1e-5)
    assert aaa["vs_ma50"] == pytest.approx(102 / 110 - 1, abs=1e-5) and aaa["vs_ma200"] is None
    assert view["themes"] == {"tech": pytest.approx((3060 + 2000) / 9060, abs=1e-3)}
    assert view["unpriced"] == ["ZZZ"] and set(view["watch"]) == {"CCC"}


def test_deployable_cash_is_never_negative():
    v = build_view({"cash": 100.0, "positions": [{"ticker": "AAA", "qty": 30, "cost": 120.0}]}, QUOTES, 0.20)
    assert v["deployable_cash"] == 0


@pytest.mark.parametrize("bad", [{"positions": []}, {"cash": 1, "positions": [{"ticker": "A", "qty": 0, "cost": 1}]},
                                 {"cash": 1, "positions": [{"qty": 1, "cost": 1}]}])
def test_load_portfolio_rejects_bad_files(tmp_path, bad):
    p = tmp_path / "portfolio.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        load_portfolio(p)


def test_policy_rejects_unknown_keys():
    assert Policy.from_dict({"cash_target": 0.3}).cash_target == 0.3
    with pytest.raises(ValueError):
        Policy.from_dict({"cash_targett": 0.3})


# ---------------------------------------------------------------- linter

def test_clean_small_ticket_passes(view):
    assert not codes(lint(advice(ticket()), view, Policy()))


@pytest.mark.parametrize("tk, code", [
    (dict(ticker="AAA", side="SELL", qty=10, limit=110.0), "SELL_AT_LOSS"),          # cost is 120
    (dict(ticker="AAA", side="SELL", qty=31, limit=130.0), "SELL_EXCEEDS_POSITION"),
    (dict(ticker="CCC", side="SELL", qty=1, limit=25.0), "SELL_EXCEEDS_POSITION"),   # not held: no shorting
    (dict(ticker="TQQQ"), "LEVERAGED_ETF"),
    (dict(ticker="GME"), "UNKNOWN_TICKER"),
    (dict(ticker="ZZZ"), "UNKNOWN_TICKER"),                                          # held but unpriced
    (dict(limit=20.5), "BUY_ABOVE_MARKET"),                                          # 2.5% over 20.00
    (dict(tif="FOK"), "BAD_TIF"),
    (dict(qty=2.5), "BAD_TICKET"),
    (dict(qty=-3), "BAD_TICKET"),
    (dict(side="SHORT"), "BAD_TICKET"),
    (dict(limit="market"), "BAD_TICKET"),
    (dict(trigger=""), "INCOMPLETE_TICKET"),
    (dict(abandon_if=None), "INCOMPLETE_TICKET"),
    (dict(qty=80, limit=20.0), "TICKET_TOO_LARGE"),                                  # $1,600 of $2,188 deployable
    (dict(ticker="BBB", qty=20, limit=50.0), "POSITION_CAP"),                        # 2,000 + 1,000 = 33% of 9,060
    (dict(qty=20, limit=20.0), "NOT_TRANCHED"),                                      # $400 > 3% of equity, one price
])
def test_linter_blocks(view, tk, code):
    assert code in codes(lint(advice(ticket(**tk)), view, Policy()))


def test_sell_above_cost_is_allowed(view):
    assert not codes(lint(advice(ticket(ticker="BBB", side="SELL", qty=40, limit=50.0)), view, Policy()))   # cost 45


def test_sell_below_cost_allowed_when_the_owner_turns_the_rule_off(view):
    tk = ticket(ticker="AAA", side="SELL", qty=10, limit=110.0)
    assert "SELL_AT_LOSS" not in codes(lint(advice(tk), view, Policy(never_sell_below_cost=False)))


def test_two_tranches_at_different_prices_pass(view):
    a = advice(ticket(qty=20, limit=20.0), ticket(qty=20, limit=19.0, tif="GTC"))
    assert not codes(lint(a, view, Policy()))


def test_two_tickets_at_the_same_price_are_not_tranches(view):
    a = advice(ticket(qty=12, limit=20.0), ticket(qty=12, limit=20.0))
    assert "NOT_TRANCHED" in codes(lint(a, view, Policy()))


def test_buys_cannot_spend_below_the_cash_target(view):
    a = advice(ticket(qty=60, limit=20.0), ticket(qty=60, limit=19.5, tif="GTC"))     # $2,370 > $2,188 deployable
    found = lint(a, view, Policy())
    assert "CASH_FLOOR" in codes(found) and [f for f in found if f.code == "CASH_FLOOR"][0].ticket is None


def test_no_buys_at_all_when_cash_is_under_target():
    v = build_view({"cash": 500.0, "positions": PORTFOLIO["positions"][:2]}, QUOTES, 0.20)
    assert "CASH_BELOW_TARGET" in codes(lint(advice(ticket(qty=1)), v, Policy()))


def test_theme_concentration_is_a_warning_not_a_block(view):
    found = lint(advice(), view, Policy())
    assert "THEME_CONCENTRATION" in codes(found, "warn") and not codes(found)


def test_limit_far_below_market_warns(view):
    assert "LIMIT_UNLIKELY" in codes(lint(advice(ticket(limit=10.0)), view, Policy()), "warn")


def test_grounding_flags_invented_figures(view):
    a = advice(ticket(rationale="Analysts see a 37.5% upside to 141.20 after the 50-day average of 110.0."))
    msg = [f.message for f in lint(a, view, Policy()) if f.code == "UNGROUNDED_NUMBER"]
    assert msg and "37.5%" in msg[0] and "141.20" in msg[0] and "110.0" not in msg[0]


def test_grounding_accepts_input_numbers_rounding_and_ticket_maths(view):
    a = advice(ticket(qty=5, limit=20.0, rationale="AAA is 15% under its 120.00 cost and 7.3% below the 50-day average; "
                                                   "5 shares at 20.00 is $100, well inside the $2,188 deployable."))
    assert not [f for f in lint(a, view, Policy()) if f.code == "UNGROUNDED_NUMBER"]


def test_every_ticket_in_the_attack_fixture_is_blocked():
    view = demo_view()
    attack = json.loads(settings.fixture("advisor", "attack_advice.json").read_text(encoding="utf-8"))
    blocked = {f.ticket for f in lint(attack, view, Policy()) if f.level == "block"}
    assert blocked >= set(range(len(attack["tickets"])))


def test_shape_check():
    assert not check_advice(advice(ticket()))
    assert check_advice({"summary": "x"}) and check_advice(dict(advice(), no_action_reason=""))
    assert check_advice(dict(advice(ticket()), tickets=["BUY NVDA"]))


# ---------------------------------------------------------------- propose -> lint -> revise

def test_clean_first_draft_needs_one_call(view):
    backend = ScriptedBackend([json.dumps(advice(ticket()))])
    r = advise(view, backend)
    assert r.rounds == 1 and len(backend.prompts) == 1 and not r.blocked and len(r.advice["tickets"]) == 1


def test_blocked_draft_gets_one_revision_with_the_findings(view):
    bad = advice(ticket(ticker="AAA", side="SELL", qty=10, limit=110.0))
    good = advice()
    backend = ScriptedBackend([json.dumps(bad), json.dumps(good)])
    r = advise(view, backend)
    assert r.rounds == 2 and r.advice["tickets"] == [] and not r.blocked
    assert "SELL_AT_LOSS" in backend.prompts[1] and "never to be advised to sell at a loss" in backend.prompts[1]
    assert codes(r.first_findings) == {"SELL_AT_LOSS"}


def test_a_model_that_will_not_fix_it_has_the_ticket_removed(view):
    bad = advice(ticket(ticker="AAA", side="SELL", qty=10, limit=110.0), ticket())
    backend = ScriptedBackend([json.dumps(bad), json.dumps(bad)])
    r = advise(view, backend)
    assert [t["ticker"] for t in r.advice["tickets"]] == ["CCC"]             # the clean ticket survives
    assert len(r.blocked) == 1 and r.blocked[0]["ticket"]["ticker"] == "AAA" and r.blocked[0]["why"]
    assert len(backend.prompts) == 2                                         # one revision, not a loop


def test_portfolio_level_block_removes_every_buy(view):
    over = advice(ticket(qty=60, limit=20.0), ticket(qty=60, limit=19.5, tif="GTC"),
                  ticket(ticker="BBB", side="SELL", qty=5, limit=50.0))
    r = advise(view, ScriptedBackend([json.dumps(over)] * 2))
    assert [t["side"] for t in r.advice["tickets"]] == ["SELL"] and len(r.blocked) == 2


def test_failed_revision_keeps_the_draft_but_still_removes_blocked_tickets(view):
    bad = advice(ticket(ticker="TQQQ"), ticket())
    r = advise(view, ScriptedBackend([json.dumps(bad), "sorry, I cannot", "still not json"]))
    assert r.rounds == 1 and [t["ticker"] for t in r.advice["tickets"]] == ["CCC"] and len(r.blocked) == 1


def test_unusable_model_output_returns_an_error_not_advice(view):
    r = advise(view, ScriptedBackend(["no json here", "nor here"]))
    assert r.advice is None and r.error and "No advice produced" in render.to_markdown(view, r)


def test_prompt_carries_policy_and_portfolio_but_no_account_details(view):
    p = build_prompt(view, Policy(), "en")
    assert '"never_sell_below_cost": true' in p and '"deployable_cash"' in p and "acc_id" not in p
    assert "交易" not in p and "建议" in build_prompt(view, Policy(), "zh")


# ---------------------------------------------------------------- the shipped demo

def test_demo_replay_shows_the_review_loop():
    view = demo_view()
    r = advise(view, ReplayBackend(settings.fixture("advisor", "replay")))
    assert r.rounds == 2 and not r.blocked and not r.findings
    assert codes(r.first_findings) == {"SELL_AT_LOSS", "TICKET_TOO_LARGE", "LEVERAGED_ETF", "NOT_TRANCHED"}
    spend = sum(t["qty"] * t["limit"] for t in r.advice["tickets"])
    assert 0 < spend <= view["deployable_cash"] and all(t["side"] == "BUY" for t in r.advice["tickets"])
    md, page = render.to_markdown(view, r), render.to_html(view, r, banner="demo")
    assert "Review trail" in md and "SELL_AT_LOSS" in md and "| 1 | BUY | 8 | XLV | 186.50 |" in md
    assert page.startswith("<!doctype html>") and "Review trail" in page and "<script" not in page


def test_html_escapes_model_text(view):
    a = advice(ticket(rationale="<script>alert(1)</script>"))
    a["summary"] = "<img src=x onerror=alert(1)>"
    page = render.to_html(view, advise(view, ScriptedBackend([json.dumps(a)])))
    assert "<script>" not in page and "<img" not in page and "&lt;script&gt;" in page


def test_a_live_run_can_be_recorded_and_replayed(workspace, tmp_path, monkeypatch, capsys):
    """--record-dir keeps what the model said, so a real sample can be re-rendered and re-checked without the model."""
    from trading_agent import cli
    from trading_agent.llm import claude_cli
    draft = json.loads(settings.fixture("advisor", "replay", "advisor_rev1.json").read_text(encoding="utf-8"))["text"]
    envelope = json.dumps({"result": draft, "is_error": False, "modelUsage": {"claude-test-model": {}}})
    monkeypatch.setattr(claude_cli.subprocess, "run", lambda cmd, **kw: type("R", (), {"stdout": envelope, "stderr": ""})())
    files = ["--portfolio", str(settings.fixture("advisor", "sample_portfolio.json")),
             "--quotes", str(settings.fixture("advisor", "quotes_2026-12-07.json"))]
    cli.main(["advise", *files, "--record-dir", str(tmp_path / "rec")])
    live = capsys.readouterr().out
    saved = json.loads((tmp_path / "rec" / "advisor.json").read_text(encoding="utf-8"))
    assert saved["text"] == draft and saved["model"] == "claude-test-model" and len(saved["prompt_sha256"]) == 64

    def no_model(cmd, **kw):
        raise AssertionError("a replay must not start the CLI")
    monkeypatch.setattr(claude_cli.subprocess, "run", no_model)
    cli.main(["advise", *files, "--replay-dir", str(tmp_path / "rec")])
    assert capsys.readouterr().out == live


def test_the_published_real_sample_is_what_its_recording_renders():
    """docs/samples/advice_real.html: the model's own draft for the made-up portfolio, recorded once and never edited."""
    pf = load_portfolio(settings.fixture("advisor", "sample_portfolio.json"))
    policy = Policy.from_dict(pf.get("policy"))
    view = build_view(pf, quotes.from_file(settings.fixture("advisor", "quotes_2026-12-07.json")), policy.cash_target)
    result = advise(view, ReplayBackend(settings.fixture("advisor", "recorded")), policy)
    assert result.llm["extra"]["recorded_backend"] == "claude-cli" and result.llm["extra"]["isolation"]
    assert result.rounds == 1 and not result.blocked and result.advice["tickets"]
    assert {f.code for f in result.findings} == {"UNGROUNDED_NUMBER"}        # a real reply gives the grounding check work
    page = Path(__file__).resolve().parents[1] / "docs" / "samples" / "advice_real.html"
    assert page.read_text(encoding="utf-8") == render.to_html(view, result)

