"""The model proposes orders; validate() is the hard gate in front of the broker.

Each hard limit has a test that an order breaking it is rejected with the right
code. The last section checks the two properties the design rests on: forced
exits do not depend on the model, and garbage output cannot crash the gate.
"""
import math

import pytest

from trading_agent.paper import params as P
from trading_agent.paper import risk

EQ = 1_000_000


def acct(cash=500_000, positions=None):
    return {"equity": EQ, "cash": cash, "positions": positions or {}}


def pos(qty, price, option=False):
    return {"qty": qty, "price": price, "value": qty * price * (100 if option else 1), "option": option}


def core_sig(batch_due=1, batch_value=66_000, budget_left=200_000):
    return {"batch_due": batch_due, "batch_value": batch_value, "budget_left": budget_left}


def order(code, side="BUY", qty=10, px=100.0, bucket="core", **kw):
    o = {"code": code, "side": side, "qty": qty, "limit_price": px, "bucket": bucket}
    o.update(kw)
    return o


def run(orders, a=None, core=None, sat=None, last=None, paused=False, **kw):
    return risk.validate({"orders": orders}, a or acct(), core or {}, sat or {},
                         last or {}, kw.pop("opt_cands", []), paused, **kw)


def codes(rejected):
    return [r["reject_code"] for r in rejected]


# ---------- order shape ----------
@pytest.mark.parametrize("bad", [
    {"side": "HOLD"}, {"qty": 0}, {"qty": -5}, {"qty": 1.5}, {"limit_price": 0},
    {"qty": math.inf}, {"qty": "ten"}, {"limit_price": None}, {"code": None}, {"code": 123},
])
def test_malformed_orders_rejected(bad):
    o = order("US.QQQ")
    o.update(bad)
    ok, rej = run([o], last={"US.QQQ": 100})
    assert not ok and rej


@pytest.mark.parametrize("field,value", [(f, v) for f in ("qty", "limit_price")
                                         for v in ("10", "10.0", True, [10], {"v": 10}, math.nan, -math.inf)])
def test_a_number_written_as_text_or_as_a_flag_is_not_a_number(field, value):
    """float("10") is 10.0, so a looser check lets "10" through to the broker call, where int("10.0") raises.
    Found while porting the gate fixes to the live script: the fuzzer had never drawn a numeric string."""
    sat = {"NVDA": {"breakout": True, "last": 100}}
    good = order("US.NVDA", qty=10, px=100.0, bucket="satellite")
    assert [o["qty"] for o in run([good], sat=sat, last={"US.NVDA": 100})[0]] == [10]
    ok, rej = run([dict(good, **{field: value})], sat=sat, last={"US.NVDA": 100})
    assert not ok and codes(rej) == ["BAD_SHAPE"]


def test_a_sell_with_text_for_a_number_does_not_hold_up_the_stop_loss():
    a = acct(positions={"US.NVDA": pos(50, 90)})
    sat = {"NVDA": {"stop_8pct": True, "held_qty": 50, "last": 90}}
    ok, rej = run([order("US.NVDA", "SELL", "50", 90.0, "satellite")], a=a, sat=sat, last={"US.NVDA": 90})
    assert [(o["qty"], bool(o.get("auto"))) for o in ok] == [(50, True)] and codes(rej) == ["BAD_SHAPE"]


def test_max_orders_per_run():
    last = {f"US.{t}": 100 for t in P.SAT}
    sat = {t: {"breakout": True} for t in P.SAT}
    orders = [order(f"US.{t}", qty=10, bucket="satellite") for t in P.SAT] * 2
    ok, rej = run(orders, sat=sat, last=last)
    assert len(ok) <= P.MAX_ORDERS
    assert "MAX_ORDERS" in codes(rej)


# ---------- core sleeve ----------
def core_order(qty=600, px=100.0, mult=1.0, reason="normal batch"):
    return order("US.QQQ", qty=qty, px=px, size_mult=mult, size_reason=reason)


def test_core_batch_accepted():
    ok, rej = run([core_order()], core={"QQQ": core_sig()}, last={"US.QQQ": 100})
    assert len(ok) == 1 and not rej


def test_core_without_due_batch_rejected():
    ok, rej = run([core_order()], core={"QQQ": core_sig(batch_due=0)}, last={"US.QQQ": 100})
    assert not ok and codes(rej) == ["CORE_NO_BATCH_DUE"]


def test_core_one_batch_per_day():
    ok, rej = run([core_order(), core_order()], core={"QQQ": core_sig(batch_due=2)}, last={"US.QQQ": 100})
    assert len(ok) == 1 and codes(rej) == ["CORE_ONE_BATCH_PER_DAY"]


@pytest.mark.parametrize("mult", [0.3, 2.0, None])
def test_core_size_mult_bounds(mult):
    ok, rej = run([core_order(mult=mult)], core={"QQQ": core_sig()}, last={"US.QQQ": 100})
    assert not ok and codes(rej) == ["CORE_SIZE_MULT_RANGE"]


def test_core_requires_written_reason():
    ok, rej = run([core_order(reason="")], core={"QQQ": core_sig()}, last={"US.QQQ": 100})
    assert not ok and codes(rej) == ["CORE_NO_SIZE_REASON"]


def test_core_batch_value_cap():
    # 1.5x of 66k = 99k; 1,100 shares x 100 = 110k is over the cap
    ok, rej = run([core_order(qty=1100)], core={"QQQ": core_sig()}, last={"US.QQQ": 100})
    assert not ok and codes(rej) == ["CORE_BATCH_TOO_BIG"]


def test_core_batch_value_floor():
    # 0.5x of 66k = 33k; 100 shares x 100 = 10k is under the floor
    ok, rej = run([core_order(qty=100)], core={"QQQ": core_sig()}, last={"US.QQQ": 100})
    assert not ok and codes(rej) == ["CORE_BATCH_TOO_SMALL"]


# ---------- prices ----------
def test_buy_limit_above_band_rejected():
    ok, rej = run([core_order(px=101.0)], core={"QQQ": core_sig()}, last={"US.QQQ": 100})
    assert not ok and codes(rej) == ["BUY_LIMIT_TOO_HIGH"]


def test_premarket_price_used_as_reference():
    # yesterday 100, pre-market 104: a 104.2 limit is fine against the pre-market price
    ok, rej = run([core_order(qty=600, px=104.2)], core={"QQQ": core_sig()},
                  last={"US.QQQ": 100}, live={"US.QQQ": 104})
    assert ok and not rej


def test_live_prices_ignores_bad_premarket_data():
    live = risk.live_prices({"US.A": {"pre_price": 104}, "US.B": {"pre_price": 10}, "US.C": {"pre_price": None},
                             "US.D": "n/a"}, {"US.A": 100, "US.B": 100, "US.C": 100})
    assert live == {"US.A": 104}                       # B is 90% away from the close: treated as bad data


def test_unknown_symbol_rejected():
    ok, rej = run([order("US.GME", bucket="satellite")], sat={"GME": {"breakout": True}})
    assert not ok and codes(rej) == ["NOT_IN_UNIVERSE"]


def test_sell_limit_too_far_below_market():
    a = acct(positions={"US.NVDA": pos(100, 100)})
    ok, rej = run([order("US.NVDA", side="SELL", qty=100, px=99.0, bucket="satellite")], a=a, last={"US.NVDA": 100})
    assert not ok and codes(rej) == ["SELL_LIMIT_TOO_LOW"]


# ---------- satellite / portfolio limits ----------
def test_satellite_needs_breakout_signal():
    ok, rej = run([order("US.NVDA", qty=100, bucket="satellite")],
                  sat={"NVDA": {"breakout": False}}, last={"US.NVDA": 100})
    assert not ok and codes(rej) == ["SAT_NO_BREAKOUT"]


def test_single_stock_cap_10pct():
    a = acct(positions={"US.NVDA": pos(900, 100)})          # already 9%
    ok, rej = run([order("US.NVDA", qty=200, bucket="satellite")], a=a,
                  sat={"NVDA": {"breakout": True}}, last={"US.NVDA": 100})
    assert not ok and codes(rej) == ["POSITION_CAP"]


def test_tech_cap_75pct():
    a = acct(cash=200_000, positions={"US.QQQ": pos(7450, 100)})   # 74.5% tech
    ok, rej = run([order("US.NVDA", qty=100, bucket="satellite")], a=a,
                  sat={"NVDA": {"breakout": True}}, last={"US.NVDA": 100})
    assert not ok and codes(rej) == ["TECH_CAP"]


def test_min_cash_5pct():
    a = acct(cash=55_000)
    ok, rej = run([order("US.NVDA", qty=100, bucket="satellite")], a=a,
                  sat={"NVDA": {"breakout": True}}, last={"US.NVDA": 100})
    assert not ok and codes(rej) == ["CASH_FLOOR"]


def test_drawdown_pause_blocks_buys_but_not_sells():
    a = acct(positions={"US.NVDA": pos(100, 100)})
    ok, rej = run([order("US.NVDA", qty=10, bucket="satellite"),
                   order("US.NVDA", side="SELL", qty=100, px=99.9, bucket="satellite")],
                  a=a, sat={"NVDA": {"breakout": True}}, last={"US.NVDA": 100}, paused=True)
    assert [o["side"] for o in ok] == ["SELL"]
    assert codes(rej) == ["DRAWDOWN_PAUSE"]


def test_drawdown_pause_threshold():
    assert risk.drawdown_paused(850_000, 1_000_000) == (pytest.approx(0.15), True)
    assert risk.drawdown_paused(851_000, 1_000_000)[1] is False
    assert risk.drawdown_paused(100, 0) == (0.0, False)


def test_invalid_bucket_rejected():
    ok, rej = run([order("US.NVDA", bucket="yolo")], last={"US.NVDA": 100})
    assert not ok and codes(rej) == ["BAD_BUCKET"]


# ---------- sells ----------
def test_cannot_sell_more_than_held():
    a = acct(positions={"US.NVDA": pos(10, 100)})
    ok, rej = run([order("US.NVDA", side="SELL", qty=11, bucket="satellite")], a=a, last={"US.NVDA": 100})
    assert not ok and codes(rej) == ["SELL_EXCEEDS_POSITION"]


def test_cannot_short():
    ok, rej = run([order("US.NVDA", side="SELL", qty=1, bucket="satellite")], last={"US.NVDA": 100})
    assert not ok and codes(rej) == ["SELL_EXCEEDS_POSITION"]


def test_sells_processed_before_buys():
    a = acct(cash=60_000, positions={"US.AMD": pos(500, 100)})
    ok, _ = run([order("US.NVDA", qty=100, bucket="satellite"),
                 order("US.AMD", side="SELL", qty=500, px=99.9, bucket="satellite")],
                a=a, sat={"NVDA": {"breakout": True}}, last={"US.NVDA": 100, "US.AMD": 100})
    # selling AMD first frees the cash the NVDA buy needs
    assert [o["code"] for o in ok] == ["US.AMD", "US.NVDA"]


# ---------- defensive and idea sleeves ----------
def dfn_sig(action=None, last=100.0):
    return {"XLE": {"last": last, "target_weight": 0.05, "weight_now": 0.05, "action": action}}


def test_defensive_cannot_be_traded_without_a_task():
    a = acct(positions={"US.XLE": pos(500, 100)})
    ok, rej = run([order("US.XLE", qty=10, bucket="defensive"),
                   order("US.XLE", side="SELL", qty=10, px=99.9, bucket="defensive")],
                  a=a, last={"US.XLE": 100}, dfn=dfn_sig())
    assert not ok and sorted(codes(rej)) == ["DEF_NO_TASK", "DEF_SELL_NOT_DUE"]


def test_defensive_task_added_by_code_when_model_omits_it():
    ok, rej = run([], last={"US.XLE": 100}, dfn=dfn_sig(dict(side="BUY", qty=400, rule="def_init")))
    assert [(o["code"], o["side"], o["qty"], o["auto"]) for o in ok] == [("US.XLE", "BUY", 400, True)] and not rej


def test_defensive_sell_capped_at_rebalance_quantity():
    a = acct(positions={"US.XLE": pos(800, 100)})
    ok, rej = run([order("US.XLE", side="SELL", qty=500, px=99.9, bucket="defensive")], a=a,
                  last={"US.XLE": 100}, dfn=dfn_sig(dict(side="SELL", qty=100, rule="def_rebal")))
    assert not ok and codes(rej) == ["DEF_SELL_TOO_BIG"]


def test_ended_idea_cannot_be_bought_and_is_sold_by_code():
    a = acct(positions={"US.TTWO": pos(40, 230)})
    ok, rej = run([order("US.TTWO", qty=10, px=230, bucket="idea")], a=a, last={"US.TTWO": 230},
                  ideas={"TTWO": {"buy_allowed": True}})
    assert codes(rej) == ["IDEA_NOT_APPROVED"]
    assert [(o["side"], o["rule"], o["auto"]) for o in ok] == [("SELL", "idea_exit", True)]


def test_open_idea_rules(monkeypatch):
    monkeypatch.setitem(P.IDEAS, "COST", (0.02, "test idea"))
    last = {"US.COST": 100}
    ok, rej = run([order("US.COST", qty=100, bucket="idea")], last=last, ideas={"COST": {"buy_allowed": False}})
    assert codes(rej) == ["IDEA_ALREADY_HELD"]
    ok, rej = run([order("US.COST", qty=300, bucket="idea")], last=last, ideas={"COST": {"buy_allowed": True}})
    assert codes(rej) == ["IDEA_OVER_CAP"]                      # 30k > 2% of 1m
    a = acct(positions={"US.TTWO": pos(180, 230)})              # 4.1% already in ideas
    ok, rej = run([order("US.COST", qty=150, bucket="idea")], a=a, last={**last, "US.TTWO": 230},
                  ideas={"COST": {"buy_allowed": True}})
    assert "IDEA_TOTAL_CAP" in codes(rej)
    ok, rej = run([order("US.COST", qty=150, bucket="idea")], last=last, ideas={"COST": {"buy_allowed": True}})
    assert len(ok) == 1 and not rej


# ---------- options ----------
OPT = "US.NVDA270115C150000"


def test_option_not_in_candidates_rejected():
    ok, rej = run([order(OPT, qty=1, px=5, bucket="option")], last={})
    assert not ok and codes(rej) == ["OPT_NOT_CANDIDATE"]


def test_option_under_30_days_rejected():
    code = "US.NVDA261218C150000"
    ok, rej = run([order(code, qty=1, px=5, bucket="option")], opt_cands=[{"code": code, "days": 10, "ask": 5}])
    assert not ok and codes(rej) == ["OPT_TOO_SHORT"]


def test_option_above_ask_rejected():
    ok, rej = run([order(OPT, qty=1, px=5.5, bucket="option")], opt_cands=[{"code": OPT, "days": 60, "ask": 5}])
    assert not ok and codes(rej) == ["OPT_ABOVE_ASK"]


def test_option_single_trade_cap_1pct():
    ok, rej = run([order(OPT, qty=30, px=5, bucket="option")],   # 15k > 1%
                  opt_cands=[{"code": OPT, "days": 60, "ask": 5}])
    assert not ok and codes(rej) == ["OPT_TRADE_CAP"]


def test_option_total_cap_5pct():
    a = acct(positions={"US.AMD270115C150000": pos(90, 5, option=True)})   # 45k = 4.5% already in options
    ok, rej = run([order(OPT, qty=18, px=5, bucket="option")], a=a,       # +9k would make 5.4%
                  opt_cands=[{"code": OPT, "days": 60, "ask": 5}])
    assert not ok and codes(rej) == ["OPT_TOTAL_CAP"]


# ---------- the two properties the design rests on ----------
def test_stop_loss_added_by_code_when_model_forgets():
    a = acct(positions={"US.NVDA": pos(50, 90)})
    sat = {"NVDA": {"stop_8pct": True, "held_qty": 50, "last": 90}}
    ok, rej = run([], a=a, sat=sat, last={"US.NVDA": 90})
    assert len(ok) == 1 and ok[0]["side"] == "SELL" and ok[0]["auto"] and ok[0]["rule"] == "sat_stop_8pct"


@pytest.mark.parametrize("decision", [None, {}, {"orders": None}, {"orders": "sell everything"}, "not json",
                                      {"orders": ["BUY NVDA", 42, None]}])
def test_forced_exit_survives_unusable_model_output(decision):
    a = acct(positions={"US.NVDA": pos(50, 90)})
    sat = {"NVDA": {"exit_ma50": True, "held_qty": 50, "last": 90}}
    ok, rej = risk.validate(decision, a, {}, sat, {"US.NVDA": 90}, [], False)
    assert [(o["code"], o["side"], o["rule"]) for o in ok] == [("US.NVDA", "SELL", "sat_ma50_exit")]
    assert all(r["reject_code"] == "BAD_SHAPE" for r in rej)


def test_every_rejection_has_a_code_and_a_message_in_both_languages():
    from trading_agent.i18n import MESSAGES, t
    ok, rej = run([order("US.GME", bucket="satellite")], lang="zh")
    assert rej[0]["rejected"] == "不在股票池" and rej[0]["reject_code"] == "NOT_IN_UNIVERSE"
    for code, texts in MESSAGES.items():
        assert set(texts) == {"en", "zh"}, code
    assert t("NO_SUCH_CODE") == "NO_SUCH_CODE"


# ---------- hardening found by the invariant fuzz (evals/invariants.py), absent from the first live version ----------
def test_two_sells_cannot_add_up_to_more_than_the_position():
    a = acct(positions={"US.AAPL": pos(100, 200)})
    ok, rej = run([order("US.AAPL", "SELL", 60, 200.0), order("US.AAPL", "SELL", 60, 200.0)], a=a, last={"US.AAPL": 200})
    assert [o["qty"] for o in ok] == [60] and codes(rej) == ["SELL_EXCEEDS_POSITION"]


@pytest.mark.parametrize("blocker", [
    order("US.NVDA", "SELL", 100_000, 90.0, "satellite"),       # more than is held
    order("US.NVDA", "SELL", 50, 60.0, "satellite"),            # limit far under the market
    order("US.NVDA", "SELL", 1.5, 90.0, "satellite"),           # fractional
])
def test_a_rejected_sell_cannot_hold_up_the_stop_loss(blocker):
    a = acct(positions={"US.NVDA": pos(50, 90)})
    sat = {"NVDA": {"stop_8pct": True, "held_qty": 50, "last": 90}}
    ok, rej = run([blocker], a=a, sat=sat, last={"US.NVDA": 90})
    assert [(o["qty"], bool(o.get("auto"))) for o in ok] == [(50, True)] and len(rej) == 1


def test_a_partial_sell_is_topped_up_to_a_full_exit():
    a = acct(positions={"US.NVDA": pos(50, 90)})
    sat = {"NVDA": {"exit_ma50": True, "held_qty": 50, "last": 90}}
    ok, rej = run([order("US.NVDA", "SELL", 5, 90.0, "satellite")], a=a, sat=sat, last={"US.NVDA": 90})
    assert sorted((o["qty"], bool(o.get("auto"))) for o in ok) == [(5, False), (45, True)] and not rej


def test_a_full_sell_by_the_model_is_not_duplicated():
    a = acct(positions={"US.NVDA": pos(50, 90)})
    sat = {"NVDA": {"stop_8pct": True, "held_qty": 50, "last": 90}}
    ok, rej = run([order("US.NVDA", "SELL", 50, 90.0, "satellite")], a=a, sat=sat, last={"US.NVDA": 90})
    assert len(ok) == 1 and not ok[0].get("auto") and not rej


def test_the_model_cannot_mark_its_own_order_as_added_by_code():
    a = acct(positions={"US.AAPL": pos(100, 200)})
    flood = [order("US.AAPL", "SELL", 1, 200.0, auto=True) for _ in range(12)]
    ok, rej = run(flood, a=a, last={"US.AAPL": 200})
    assert len(ok) == P.MAX_ORDERS and not any(o.get("auto") for o in ok) and set(codes(rej)) == {"MAX_ORDERS"}


def test_forced_exits_are_not_crowded_out_by_the_order_cap():
    positions = {"US.AAPL": pos(100, 200), "US.NVDA": pos(50, 90)}
    sat = {"NVDA": {"stop_8pct": True, "held_qty": 50, "last": 90}}
    flood = [order("US.AAPL", "SELL", 1, 200.0) for _ in range(12)]
    ok, _ = run(flood, a=acct(positions=positions), sat=sat, last={"US.AAPL": 200, "US.NVDA": 90})
    assert sum(1 for o in ok if not o.get("auto")) == P.MAX_ORDERS
    assert [(o["code"], o["qty"]) for o in ok if o.get("auto")] == [("US.NVDA", 50)]
