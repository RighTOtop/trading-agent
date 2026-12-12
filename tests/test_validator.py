"""The LLM proposes orders; validate() is the hard gate in front of the broker.
These tests pin down that every risk limit rejects an order that breaks it."""
import pytest

import run_agent as ra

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
    return ra.validate({"orders": orders}, a or acct(), core or {}, sat or {},
                       last or {}, kw.pop("opt_cands", []), paused, **kw)


def reasons(rej):
    return [r["rejected"] for r in rej]


# ---------- order shape ----------
@pytest.mark.parametrize("bad", [
    {"side": "HOLD"}, {"qty": 0}, {"qty": -5}, {"qty": 1.5}, {"limit_price": 0},
])
def test_malformed_orders_rejected(bad):
    o = order("US.QQQ", **{k: v for k, v in bad.items() if k not in ("qty", "limit_price", "side")})
    o.update(bad)
    ok, rej = run([o], last={"US.QQQ": 100})
    assert not ok and rej


def test_max_orders_per_run():
    last = {f"US.{t}": 100 for t in ra.SAT}
    sat = {t: {"breakout": True} for t in ra.SAT}
    orders = [order(f"US.{t}", qty=10, bucket="satellite") for t in ra.SAT] * 2
    ok, rej = run(orders, sat=sat, last=last)
    assert len(ok) <= ra.MAX_ORDERS
    assert any("超过单次" in r for r in reasons(rej))


# ---------- core sleeve ----------
def core_order(qty=600, px=100.0, mult=1.0, reason="normal batch"):
    return order("US.QQQ", qty=qty, px=px, size_mult=mult, size_reason=reason)


def test_core_batch_accepted():
    ok, rej = run([core_order()], core={"QQQ": core_sig()}, last={"US.QQQ": 100})
    assert len(ok) == 1 and not rej


def test_core_without_due_batch_rejected():
    ok, rej = run([core_order()], core={"QQQ": core_sig(batch_due=0)}, last={"US.QQQ": 100})
    assert not ok and "批次" in rej[0]["rejected"]


def test_core_one_batch_per_day():
    ok, rej = run([core_order(), core_order()], core={"QQQ": core_sig(batch_due=2)}, last={"US.QQQ": 100})
    assert len(ok) == 1 and "每天最多一批" in rej[0]["rejected"]


@pytest.mark.parametrize("mult", [0.3, 2.0])
def test_core_size_mult_bounds(mult):
    ok, rej = run([core_order(mult=mult)], core={"QQQ": core_sig()}, last={"US.QQQ": 100})
    assert not ok and "size_mult" in rej[0]["rejected"]


def test_core_requires_written_reason():
    ok, rej = run([core_order(reason="")], core={"QQQ": core_sig()}, last={"US.QQQ": 100})
    assert not ok and "size_reason" in rej[0]["rejected"]


def test_core_batch_value_cap():
    # 1.5x of 66k = 99k; 1,100 shares x 100 = 110k is over the cap
    ok, rej = run([core_order(qty=1100)], core={"QQQ": core_sig()}, last={"US.QQQ": 100})
    assert not ok and "上限" in rej[0]["rejected"]


# ---------- prices ----------
def test_buy_limit_above_band_rejected():
    ok, rej = run([core_order(px=101.0)], core={"QQQ": core_sig()}, last={"US.QQQ": 100})
    assert not ok and "限价" in rej[0]["rejected"]


def test_premarket_price_used_as_reference():
    # yesterday 100, premarket 104: a 104.2 limit is fine against premarket
    ok, rej = run([core_order(qty=600, px=104.2)], core={"QQQ": core_sig()},
                  last={"US.QQQ": 100}, live={"US.QQQ": 104})
    assert ok and not rej


def test_unknown_symbol_rejected():
    ok, rej = run([order("US.GME", bucket="satellite")], sat={"GME": {"breakout": True}})
    assert not ok and "股票池" in rej[0]["rejected"]


# ---------- satellite / limits ----------
def test_satellite_needs_breakout_signal():
    ok, rej = run([order("US.NVDA", qty=100, bucket="satellite")],
                  sat={"NVDA": {"breakout": False}}, last={"US.NVDA": 100})
    assert not ok and "突破" in rej[0]["rejected"]


def test_single_stock_cap_10pct():
    a = acct(positions={"US.NVDA": pos(900, 100)})          # already 9%
    ok, rej = run([order("US.NVDA", qty=200, bucket="satellite")], a=a,
                  sat={"NVDA": {"breakout": True}}, last={"US.NVDA": 100})
    assert not ok and "超上限" in rej[0]["rejected"]


def test_tech_cap_75pct():
    a = acct(cash=200_000, positions={"US.QQQ": pos(7450, 100)})   # 74.5% tech
    ok, rej = run([order("US.NVDA", qty=100, bucket="satellite")], a=a,
                  sat={"NVDA": {"breakout": True}}, last={"US.NVDA": 100})
    assert not ok and "科技仓" in rej[0]["rejected"]


def test_min_cash_5pct():
    a = acct(cash=55_000)
    ok, rej = run([order("US.NVDA", qty=100, bucket="satellite")], a=a,
                  sat={"NVDA": {"breakout": True}}, last={"US.NVDA": 100})
    assert not ok and "现金" in rej[0]["rejected"]


def test_drawdown_pause_blocks_buys_but_not_sells():
    a = acct(positions={"US.NVDA": pos(100, 100)})
    ok, rej = run([order("US.NVDA", qty=10, bucket="satellite"),
                   order("US.NVDA", side="SELL", qty=100, px=99.9, bucket="satellite")],
                  a=a, sat={"NVDA": {"breakout": True}}, last={"US.NVDA": 100}, paused=True)
    assert [o["side"] for o in ok] == ["SELL"]
    assert "暂停" in rej[0]["rejected"]


def test_invalid_bucket_rejected():
    ok, rej = run([order("US.NVDA", bucket="yolo")], last={"US.NVDA": 100})
    assert not ok and "bucket" in rej[0]["rejected"]


# ---------- sells ----------
def test_cannot_sell_more_than_held():
    a = acct(positions={"US.NVDA": pos(10, 100)})
    ok, rej = run([order("US.NVDA", side="SELL", qty=11, bucket="satellite")], a=a, last={"US.NVDA": 100})
    assert not ok and "超过持仓" in rej[0]["rejected"]


def test_stop_loss_auto_added_when_llm_forgets():
    a = acct(positions={"US.NVDA": pos(50, 90)})
    sat = {"NVDA": {"stop_8pct": True, "held_qty": 50, "last": 90}}
    ok, rej = run([], a=a, sat=sat, last={"US.NVDA": 90})
    assert len(ok) == 1 and ok[0]["side"] == "SELL" and ok[0]["auto"] and ok[0]["rule"] == "sat_stop_8pct"


def test_sells_processed_before_buys():
    a = acct(cash=60_000, positions={"US.AMD": pos(500, 100)})
    ok, _ = run([order("US.NVDA", qty=100, bucket="satellite"),
                 order("US.AMD", side="SELL", qty=500, px=99.9, bucket="satellite")],
                a=a, sat={"NVDA": {"breakout": True}}, last={"US.NVDA": 100, "US.AMD": 100})
    # selling AMD first frees the cash the NVDA buy needs
    assert [o["code"] for o in ok] == ["US.AMD", "US.NVDA"]


# ---------- options ----------
def test_option_not_in_candidates_rejected():
    ok, rej = run([order("US.NVDA270115C150000", qty=1, px=5, bucket="option")], last={})
    assert not ok and "候选" in rej[0]["rejected"]


def test_option_under_30_days_rejected():
    code = "US.NVDA261218C150000"
    ok, rej = run([order(code, qty=1, px=5, bucket="option")],
                  opt_cands=[{"code": code, "days": 10, "ask": 5}])
    assert not ok and "30" in rej[0]["rejected"]


def test_option_single_trade_cap_1pct():
    code = "US.NVDA270115C150000"
    ok, rej = run([order(code, qty=30, px=5, bucket="option")],   # 15k > 1%
                  opt_cands=[{"code": code, "days": 60, "ask": 5}])
    assert not ok and "1%" in rej[0]["rejected"]


def test_only_simulated_env_is_possible():
    assert ra.ENV == ra.TrdEnv.SIMULATE
