"""The whole loop, offline: fake broker + scripted model -> risk gate -> journal, state and trace on disk."""
import datetime as dt
import json

from tests.fakes import FakeBroker, bars, crossing_up, held
from trading_agent import tracing
from trading_agent.llm.base import LLMResult
from trading_agent.llm.replay import ScriptedBackend
from trading_agent.paper import agent, journal

NOW = dt.datetime(2026, 12, 7, 22, 0)


def no_context(tickers):
    return {"news": {}, "earnings": {}}


def run(broker, replies, workspace, mode="live", **kw):
    backend = ScriptedBackend(replies) if replies is not None else None
    entry = agent.run_trade(broker, backend, mode=mode, now=NOW, context_fn=no_context,
                            agent_dir=workspace / "agent", **kw)
    return entry, backend


def decision(*orders, **kw):
    return json.dumps(dict({"market_view": "test", "orders": list(orders),
                            "no_trade_reason": None if orders else "no signal"}, **kw))


def core_buy(code="US.QQQ", qty=666, px=100.0, mult=1.0):
    return dict(code=code, side="BUY", qty=qty, limit_price=px, bucket="core", rule="core_base",
                size_mult=mult, size_reason="base batch at the standard size", reason="batch_due=1")


def test_accepted_order_is_sent_and_everything_is_written_down(workspace):
    broker = FakeBroker()
    entry, backend = run(broker, [decision(core_buy())], workspace)
    sent = [o for o in broker.sent if not o.get("auto")]
    assert [(o["code"], o["qty"]) for o in sent] == [("US.QQQ", 666)]
    assert entry["mode"] == "live" and not entry.get("error") and not entry["rejected"]
    a = workspace / "agent"
    assert json.loads((a / "state.json").read_text(encoding="utf-8"))["core_batches"]["QQQ"] == 1
    saved_input = json.loads((a / "input_20261207_2200.json").read_text(encoding="utf-8"))
    assert saved_input["account"] == "paper" and "core_signals" in saved_input      # no account id in the model input
    assert "US.QQQ" in (a / "report_paper.txt").read_text(encoding="utf-8")
    assert "Paper-account trading policy" in backend.prompts[0] and '"core_signals"' in backend.prompts[0]
    assert broker.closed


def test_defensive_sleeve_is_opened_by_code_even_if_the_model_says_nothing(workspace):
    broker = FakeBroker()
    entry, _ = run(broker, [decision()], workspace)
    auto = sorted(o["code"] for o in broker.sent if o.get("auto"))
    assert auto == ["US.BRK.B", "US.XLE", "US.XLV"]
    assert json.loads((workspace / "agent" / "state.json").read_text(encoding="utf-8"))["def_quarter"] == "2026Q4"


def test_off_signal_order_is_rejected_logged_and_never_sent(workspace):
    broker = FakeBroker()
    bad = dict(code="US.NVDA", side="BUY", qty=500, limit_price=100.0, bucket="satellite", rule="sat_breakout",
               reason="the news looks great")
    entry, _ = run(broker, [decision(bad)], workspace)
    assert not [o for o in broker.sent if o["code"] == "US.NVDA"]
    assert [(r["code"], r["reject_code"]) for r in entry["rejected"]] == [("US.NVDA", "SAT_NO_BREAKOUT")]
    trace = tracing.load(tracing.latest(workspace / "runs"))
    assert any(r.get("name") == "order_rejected" and r.get("reject_code") == "SAT_NO_BREAKOUT" for r in trace)


def test_model_outage_means_no_new_trades_but_the_stop_loss_still_goes_out(workspace):
    falling = bars([100] * 79 + [88])
    broker = FakeBroker(positions={"US.NVDA": held(100, cost=100, price=88)}, klines={"US.NVDA": falling})
    outage = LLMResult(error="usage limit reached", fatal="usage_limit")
    entry, backend = run(broker, [outage], workspace)
    assert [(o["code"], o["side"], o["rule"]) for o in broker.sent if o["code"] == "US.NVDA"] == \
        [("US.NVDA", "SELL", "sat_stop_8pct")]
    assert entry["fatal"] == "usage_limit" and entry["error"]          # journalled as failed: the scheduler will re-run
    assert len(backend.prompts) == 1                                   # a quota failure is not retried
    assert not journal.ran_today(NOW, workspace / "agent")


def test_unusable_model_output_falls_back_without_tools_then_gives_up_safely(workspace):
    broker = FakeBroker()
    entry, backend = run(broker, ["no json", "still no json", "nope", "nope again"], workspace)
    assert len(backend.prompts) == 4                                   # (try + repair) with web, (try + repair) without
    assert "LLM call failed" in entry["no_trade_reason"]
    assert all(o.get("auto") for o in broker.sent)                     # only the mechanical defensive orders went out
    assert entry["llm"]["web_error"]


def test_dry_run_and_no_llm_send_nothing(workspace):
    for mode, replies in (("dry-run", [decision(core_buy())]), ("no-llm", None)):
        broker = FakeBroker()
        entry, _ = run(broker, replies, workspace, mode=mode)
        assert broker.sent == [] and all(o["status"] == "DRY_RUN" for o in entry["executed"])
    assert not (workspace / "agent" / "state.json").exists()           # a rehearsal leaves no state behind


def test_second_live_run_on_the_same_day_is_skipped(workspace):
    run(FakeBroker(), [decision()], workspace)
    broker2 = FakeBroker()
    entry, _ = run(broker2, [decision(core_buy())], workspace)
    assert "skipped" in entry and broker2.sent == []
    forced, _ = run(FakeBroker(), [decision()], workspace, force=True)
    assert "skipped" not in forced


def test_no_trading_on_an_unfinished_bar_or_without_the_broker(workspace):
    entry, _ = run(FakeBroker(market="AFTERNOON"), [decision(core_buy())], workspace)
    assert "market is open" in entry["error"]
    entry, _ = run(FakeBroker(), [decision(core_buy())], workspace, opend_check=lambda: False)
    assert "OpenD" in entry["error"]


def test_failed_breakout_is_held_back_by_code_and_journalled(workspace):
    broker = FakeBroker(klines={"US.AMD": crossing_up(100)}, premarket={"US.AMD": {"pre_price": 100.0, "pre_pct": -4.8}})
    # Yesterday closed at 105 against a 50-day average of 100.1; before the open it is back at 100.0.
    chase = dict(code="US.AMD", side="BUY", qty=100, limit_price=100.4, bucket="satellite", rule="sat_breakout",
                 reason="breakout yesterday")
    entry, backend = run(broker, [decision(chase)], workspace)
    assert "AMD" in entry["signals_held"] and [r["reject_code"] for r in entry["rejected"]] == ["SAT_NO_BREAKOUT"]
    assert '"premarket_hold"' in backend.prompts[0]                    # the model was told why the signal is off


def test_drawdown_pause_is_computed_from_the_stored_peak(workspace):
    a = workspace / "agent"
    a.mkdir()
    (a / "state.json").write_text(json.dumps({"peak_equity": 1_200_000, "core_batches": {}, "def_quarter": "2026Q4"}))
    broker = FakeBroker(cash=1_000_000)                                # 16.7% below the peak
    entry, _ = run(broker, [decision(core_buy())], workspace)
    # Every buy is refused while paused: the model's core order and the mechanical defensive openings alike.
    assert entry["paused"] and {r["reject_code"] for r in entry["rejected"]} == {"DRAWDOWN_PAUSE"} and broker.sent == []


def test_weekly_review_rewrites_memory_and_keeps_the_previous_version(workspace):
    a = workspace / "agent"
    journal.write_lessons("# Lessons v1\n" + "old evidence. " * 30, a)
    new = "# Lessons v2\n" + "new evidence with numbers. " * 20
    backend = ScriptedBackend([json.dumps({"rule_stats": {"sat_breakout": {"n": 4, "win": 0}}, "lessons_md": new,
                                           "notes_for_owner": None})])
    entry = agent.run_review(backend, now=NOW, agent_dir=a)
    assert (a / "lessons.md").read_text(encoding="utf-8").startswith("# Lessons v2")
    assert (a / "lessons_prev.md").read_text(encoding="utf-8").startswith("# Lessons v1")
    assert entry["mode"] == "review" and "sat_breakout" in entry["lessons"]


def test_review_that_returns_no_lessons_changes_nothing(workspace):
    a = workspace / "agent"
    journal.write_lessons("# Lessons v1\n" + "old evidence. " * 30, a)
    backend = ScriptedBackend(['{"lessons_md": ""}', '{"lessons_md": "too short"}'])
    entry = agent.run_review(backend, now=NOW, agent_dir=a)
    assert entry["error"] and (a / "lessons.md").read_text(encoding="utf-8").startswith("# Lessons v1")


def test_owner_note_reads_journals_written_before_the_key_was_renamed():
    from trading_agent.util import owner_note
    assert owner_note({"notes_for_owner": "a"}) == "a"
    assert owner_note({"notes_for_" + "someone": "b"}) == "b"
    assert owner_note({"notes_for_owner": None, "other": 1}) is None
    assert owner_note("not a dict") is None
