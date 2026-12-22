"""Signals are computed in Python, so each rule can be pinned down with a few bars of made-up data."""
import datetime as dt

import pandas as pd
import pytest

from tests.fakes import bars, crossing_up, flat, held
from trading_agent.paper import signals as S


# ---------- core: accumulation batches ----------
@pytest.mark.parametrize("last,crossed", [(100, 1), (93, 1), (92, 2), (85, 2), (84, 3), (60, 3)])
def test_core_batches_unlock_every_8pct_below_the_60_day_high(last, crossed):
    sig = S.core_signal(bars([100] * 70 + [last]), 0.20, 1_000_000, {}, batches_done=0)
    assert sig["crossed"] == crossed and sig["batch_due"] == crossed
    assert sig["batch_value"] == round(1_000_000 * 0.20 / 3)


def test_core_batches_already_done_are_not_due_again():
    sig = S.core_signal(bars([100] * 70 + [84]), 0.20, 1_000_000, {"value": 130_000}, batches_done=2)
    assert sig["batch_due"] == 1 and sig["budget_left"] == 70_000 and sig["weight_now"] == 0.13


def test_core_high_only_looks_back_60_days():
    sig = S.core_signal(bars([200] * 10 + [100] * 60), 0.10, 1_000_000, {}, 0)
    assert sig["high60"] == 100 and sig["dd_from_high"] == 0      # the old 200 high has rolled out of the window


# ---------- satellite: trend following ----------
def test_breakout_is_a_close_crossing_above_the_50_day_average():
    assert S.satellite_signal(crossing_up(), None)["breakout"] is True
    assert S.satellite_signal(flat(100), None)["breakout"] is False
    already_above = bars([100] * 78 + [105, 106])                # crossed yesterday, not today
    sig = S.satellite_signal(already_above, None)
    assert sig["above_ma50"] and sig["breakout"] is False


def test_satellite_exit_and_stop_flags_only_apply_to_held_positions():
    falling = bars([100] * 79 + [90])
    assert S.satellite_signal(falling, None)["exit_ma50"] is False
    sig = S.satellite_signal(falling, held(50, cost=100, price=90))
    assert sig["exit_ma50"] and sig["stop_8pct"] and sig["held_qty"] == 50
    assert S.satellite_signal(flat(100), held(50, cost=105, price=100))["stop_8pct"] is False     # -4.8%: no stop yet


# ---------- defensive: mechanical ----------
def test_defensive_opens_when_not_held_and_rebalances_only_outside_the_band():
    k = flat(50)
    assert S.defensive_signal(k, 0.05, {}, 1_000_000, "2026Q4", True)["action"] == dict(side="BUY", qty=1000, rule="def_init")
    inside = S.defensive_signal(k, 0.05, {"value": 45_000}, 1_000_000, "2027Q1", True)       # 10% under target
    assert inside["action"] is None
    over = S.defensive_signal(k, 0.05, {"value": 65_000}, 1_000_000, "2027Q1", True)         # 30% over target
    assert over["action"] == dict(side="SELL", qty=300, rule="def_rebal")
    assert S.defensive_signal(k, 0.05, {"value": 65_000}, 1_000_000, "2027Q1", False)["action"] is None   # not the first run of the quarter


def test_compute_signals_reports_missing_data_instead_of_guessing():
    acct = dict(equity=1_000_000, cash=1_000_000, positions={})
    core, sat, last, ideas, dfn = S.compute_signals(lambda code: None if code == "US.NVDA" else flat(100),
                                                    acct, {}, dt.datetime(2026, 12, 7, 22, 0))
    assert sat["NVDA"] == {"error": "no data"} and "US.NVDA" not in last
    assert set(core) == {"QQQ", "SMH", "MSFT", "AAPL"} and len(sat) == 8 and len(dfn) == 3
    assert last["US.QQQ"] == 100.0


# ---------- earnings blackout ----------
def test_trading_days_until_matches_the_pandas_business_day_count_it_replaced():
    start = dt.date(2026, 10, 1)
    for i in range(0, 60, 3):
        today = start + dt.timedelta(days=i)
        for j in range(0, 20):
            d = (today + dt.timedelta(days=j)).isoformat()
            assert S.trading_days_until(today, d) == int(pd.bdate_range(today, d).size) - 1, (today, d)
    assert S.trading_days_until(dt.date(2026, 12, 9), "2026-12-08") == -1


def sat_sig(**kw):
    return dict(dict(breakout=True, above_ma50=True, held_qty=0, bar_date="2026-12-04", ma50=100.0), **kw)


def test_satellite_breakout_is_held_before_earnings_then_released_once():
    state, sat = {}, {"AVGO": sat_sig()}
    S.earnings_guard({}, sat, {"AVGO": "2026-12-09"}, state, dt.date(2026, 12, 7))     # 2 trading days away
    assert sat["AVGO"]["breakout"] is False and "2026-12-09" in sat["AVGO"]["earnings_hold"]
    assert state["earn_deferred"]["AVGO"]["earnings"] == "2026-12-09"

    after = {"AVGO": sat_sig(breakout=False)}                                           # no fresh cross on the day after
    S.earnings_guard({}, after, {"AVGO": "2026-12-09"}, state, dt.date(2026, 12, 10))
    assert after["AVGO"]["breakout"] is True and "AVGO" not in state["earn_deferred"]

    again = {"AVGO": sat_sig(breakout=False)}
    S.earnings_guard({}, again, {"AVGO": "2026-12-09"}, state, dt.date(2026, 12, 11))
    assert again["AVGO"]["breakout"] is False                                           # released once, not every day


def test_held_breakout_is_dropped_if_price_fell_back_under_the_average_after_earnings():
    state = {"earn_deferred": {"AVGO": {"earnings": "2026-12-09", "signal_date": "2026-12-04"}}}
    sat = {"AVGO": sat_sig(breakout=False, above_ma50=False)}
    S.earnings_guard({}, sat, {}, state, dt.date(2026, 12, 10))
    assert sat["AVGO"]["breakout"] is False and state["earn_deferred"] == {}


def test_earnings_never_delay_exits_or_far_off_breakouts():
    sat = {"AVGO": sat_sig(), "NVDA": sat_sig(held_qty=10, exit_ma50=True)}
    S.earnings_guard({}, sat, {"AVGO": "2026-12-15", "NVDA": "2026-12-08"}, {}, dt.date(2026, 12, 7))
    assert sat["AVGO"]["breakout"] is True                      # 6 trading days away: outside the 2-day window
    assert sat["NVDA"]["exit_ma50"] is True and "earnings_hold" not in sat["NVDA"]


def test_core_base_batch_waits_for_earnings_but_dip_batches_do_not():
    core = {"MSFT": dict(batches_done=0, batch_due=1), "AAPL": dict(batches_done=1, batch_due=1)}
    S.earnings_guard(core, {}, {"MSFT": "2026-12-10", "AAPL": "2026-12-10"}, {}, dt.date(2026, 12, 7))
    assert core["MSFT"]["batch_due"] == 0 and "earnings_hold" in core["MSFT"]
    assert core["AAPL"]["batch_due"] == 1


def test_confirmed_dates_override_calendar_estimates():
    ctx = {"earnings": {"MU": {"date": "2026-12-20"}, "_error": "x", "TSM": {"date": None}}}
    assert S.earnings_dates(ctx, {"MU": {"date": "2026-12-17"}, "_note": "manual"}) == {"MU": "2026-12-17"}


# ---------- rule B: failed breakouts are not chased ----------
def test_premarket_guard_holds_a_breakout_that_is_back_below_the_average():
    sat = {"AMD": sat_sig(ma50=496.19), "MU": sat_sig(ma50=796.42), "TSM": sat_sig(ma50=300.0)}
    held_back = S.premarket_guard(sat, {"US.AMD": 496.0, "US.MU": 811.5})      # the two real cases of 2026-12-18
    assert held_back == ["AMD"]
    assert sat["AMD"]["breakout"] is False and "496.19" in sat["AMD"]["premarket_hold"]
    assert sat["MU"]["breakout"] is True and sat["TSM"]["breakout"] is True     # TSM has no pre-market price: unchanged


def test_us_market_date_from_a_melbourne_evening():
    from zoneinfo import ZoneInfo
    evening = dt.datetime(2026, 12, 7, 22, 0, tzinfo=ZoneInfo("Australia/Melbourne"))
    after_midnight = dt.datetime(2026, 12, 8, 1, 10, tzinfo=ZoneInfo("Australia/Melbourne"))
    assert S.us_market_date(evening) == dt.date(2026, 12, 7)
    assert S.us_market_date(after_midnight) == dt.date(2026, 12, 7)
