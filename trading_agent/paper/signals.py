"""Signals: every trade must trace back to a rule computed here, in Python.

The model never decides *that* something is a buy. It is shown the signals
below and decides whether to act on them and at what size; the risk gate then
rejects any buy that no signal backs. So a persuasive news story, or a prompt
injection hidden in one, cannot create a trade.

Sleeves
    core        left-side accumulation: a base batch, then one more per 8% drop from the 60-day high
    satellite   right-side trend following: buy on a close above the 50-day average, exit below it or at -8%
    defensive   mechanical 5% positions, rebalanced on the first run of each quarter
    idea        single owner-approved test ideas, opened once and never added to

Each function takes a daily-bar DataFrame (columns: close, volume, time_key),
so the maths can be tested without a broker.
"""
from __future__ import annotations

import datetime as dt

from ..i18n import t as _t
from .params import (CORE, DEF_BAND, DEFENSIVE, DIP_STEP, EARN_CORE_BASE_DAYS, EARN_SAT_DAYS, HIGH_WINDOW, IDEA_EXIT, IDEAS,
                     MAX_BATCHES, SAT, SAT_STOP, VOL_MULT)


def _bar_date(k) -> str:
    return str(k["time_key"].iloc[-1])[:10]


def core_signal(k, weight: float, equity: float, held: dict, batches_done: int) -> dict:
    """How many accumulation batches the drawdown from the recent high has unlocked."""
    close = k["close"]
    px, high = float(close.iloc[-1]), float(close.tail(HIGH_WINDOW).max())
    dd = px / high - 1
    # Base batch + one per full 8% step. The epsilon makes a fall of exactly 8.00% count
    # (92/100 - 1 is -0.07999999999999996 in floating point).
    crossed = min(MAX_BATCHES, 1 + (int((-dd + 1e-9) // DIP_STEP) if dd < 0 else 0))
    value = held.get("value", 0)
    return dict(last=round(px, 2), high60=round(high, 2), dd_from_high=round(dd, 4),
                batches_done=batches_done, batch_due=max(0, crossed - batches_done), crossed=crossed,
                batch_value=round(equity * weight / MAX_BATCHES, 0), target_weight=weight,
                budget_left=round(max(0.0, equity * weight - value), 0), max_batches_today=1,
                weight_now=round(value / equity, 4) if equity else 0, bar_date=_bar_date(k))


def satellite_signal(k, held: dict | None) -> dict:
    """Breakout = today's close above the 50-day average and yesterday's close at or below it."""
    close, vol = k["close"], k["volume"]
    ma = close.rolling(50).mean()
    v20 = float(vol.iloc[-21:-1].mean())
    px, ma_now, ma_prev = float(close.iloc[-1]), float(ma.iloc[-1]), float(ma.iloc[-2])
    return dict(last=round(px, 2), ma50=round(ma_now, 2), above_ma50=px > ma_now,
                breakout=bool(px > ma_now and float(close.iloc[-2]) <= ma_prev and float(vol.iloc[-1]) >= VOL_MULT * v20),
                vol_ratio=round(float(vol.iloc[-1]) / v20, 2) if v20 else None,
                held_qty=held["qty"] if held else 0, pl=round(held["pl"], 4) if held else None,
                exit_ma50=bool(held and px < ma_now), stop_8pct=bool(held and held["pl"] <= SAT_STOP),
                bar_date=_bar_date(k))


def close_ended_ideas(ideas: dict) -> dict:
    """An idea whose test is over is reported as closed, not as a buy the gate would then reject.

    The live script left `buy_allowed` true for a month after the one idea so far had ended. The first eval
    recording met it: shown that input, the model bought the closed idea in 4 of 22 replies (docs/evals.md).
    """
    for tk, sig in ideas.items():
        if tk in IDEA_EXIT:
            sig.update(buy_allowed=False, closed=IDEA_EXIT[tk])
    return ideas


def idea_signal(k, cap: float, why: str, held: dict, equity: float) -> dict:
    close = k["close"]
    return dict(last=round(float(close.iloc[-1]), 2), ma50=round(float(close.rolling(50).mean().iloc[-1]), 2),
                high60=round(float(close.tail(HIGH_WINDOW).max()), 2), max_weight=cap, why=why,
                held_qty=held.get("qty", 0), weight_now=round(held.get("value", 0) / equity, 4) if equity else 0,
                pl=round(held["pl"], 4) if held else None, buy_allowed=not held, bar_date=_bar_date(k))


def defensive_signal(k, weight: float, held: dict, equity: float, quarter: str, rebalance_due: bool) -> dict:
    """The task (if any) is computed here; the model only copies it, and the gate adds it if the model forgets."""
    px = float(k["close"].iloc[-1])
    value, target = held.get("value", 0), equity * weight
    off = (value - target) / target if target else 0
    qty, rule = 0, None
    if not held:
        qty, rule = int(target // px), "def_init"
    elif rebalance_due and abs(off) > DEF_BAND:
        qty, rule = int(round((target - value) / px)), "def_rebal"
    return dict(last=round(px, 2), target_weight=weight, weight_now=round(value / equity, 4) if equity else 0,
                off_target=round(off, 3), quarter=quarter, rebalance_due=rebalance_due,
                action=(dict(side="BUY" if qty > 0 else "SELL", qty=abs(qty), rule=rule) if qty else None),
                bar_date=_bar_date(k))


def compute_signals(get_kline, acct: dict, state: dict, now: dt.datetime, lang=None):
    """Signals for all four sleeves. get_kline(code) returns a daily-bar DataFrame or None.

    Returns (core, satellite, last_close_by_code, ideas, defensive).
    """
    eq, pos = acct["equity"], acct["positions"]
    core, sat, last, ideas, dfn = {}, {}, {}, {}, {}
    no_data = {"error": _t("NO_DATA", lang)}

    def bars(tk):
        k = get_kline(f"US.{tk}")
        if k is not None:
            last[f"US.{tk}"] = float(k["close"].iloc[-1])
        return k

    for tk, w in CORE.items():
        k = bars(tk)
        core[tk] = dict(no_data) if k is None else core_signal(
            k, w, eq, pos.get(f"US.{tk}", {}), int(state.get("core_batches", {}).get(tk, 0)))
    for tk in SAT:
        k = bars(tk)
        sat[tk] = dict(no_data) if k is None else satellite_signal(k, pos.get(f"US.{tk}"))
    for tk, (cap, why) in IDEAS.items():
        k = bars(tk)
        ideas[tk] = dict(no_data) if k is None else idea_signal(k, cap, why, pos.get(f"US.{tk}", {}), eq)
    close_ended_ideas(ideas)
    quarter = f"{now.year}Q{(now.month - 1) // 3 + 1}"
    rebalance_due = state.get("def_quarter") != quarter
    for tk, w in DEFENSIVE.items():
        k = bars(tk)
        dfn[tk] = dict(no_data) if k is None else defensive_signal(k, w, pos.get(f"US.{tk}", {}), eq, quarter, rebalance_due)
    return core, sat, last, ideas, dfn


# ---- earnings blackout -----------------------------------------------------
def trading_days_until(today: dt.date, date_iso: str) -> int:
    """Weekdays from `today` up to and including `date_iso`, minus one; -1 if the date has passed.

    0 means "today" (or the next weekday when today is a weekend). Market holidays are not
    modelled, which only ever makes the blackout a day longer, never shorter.
    """
    target = dt.date.fromisoformat(date_iso)
    if target < today:
        return -1
    days = sum(1 for i in range((target - today).days + 1) if (today + dt.timedelta(days=i)).weekday() < 5)
    return days - 1


def earnings_dates(context: dict, confirmed: dict) -> dict:
    """ticker -> earnings date. Company-confirmed dates win over the calendar API's estimates."""
    dates = {tk: e["date"] for tk, e in ((context or {}).get("earnings") or {}).items()
             if not tk.startswith("_") and isinstance(e, dict) and e.get("date")}
    for tk, e in (confirmed or {}).items():
        if not tk.startswith("_") and isinstance(e, dict) and e.get("date"):
            dates[tk] = e["date"]
    return dates


def earnings_guard(core: dict, sat: dict, dates: dict, state: dict, us_today: dt.date, lang=None) -> None:
    """Hold back new positions just before that stock's earnings (rule approved 2026-10-29).

    Rewrites core[*].batch_due and sat[*].breakout in place and records why in `earnings_hold`.
    Satellites: a breakout within 2 trading days of earnings is held, then released once after the
    report if the price is still above its 50-day average. Core: only the first (base) batch waits,
    when earnings are within 5 trading days. Exits are never delayed.
    """
    def days_to(tk):
        d = dates.get(tk)
        return (trading_days_until(us_today, d), d) if d else (None, None)

    for tk, c in core.items():
        n, d = days_to(tk)
        if ("error" not in c and c["batches_done"] == 0 and c["batch_due"] > 0
                and n is not None and 0 <= n <= EARN_CORE_BASE_DAYS):
            c["batch_due"] = 0
            c["earnings_hold"] = _t("EARN_HOLD_CORE", lang, date=d, n=n)
    deferred = state.setdefault("earn_deferred", {})
    for tk, s in sat.items():
        if "error" in s or s.get("held_qty"):
            deferred.pop(tk, None)
            continue
        n, d = days_to(tk)
        if s.get("breakout") and n is not None and 0 <= n <= EARN_SAT_DAYS:
            s["breakout"] = False
            s["earnings_hold"] = _t("EARN_HOLD_SAT", lang, date=d, n=n)
            deferred[tk] = dict(earnings=d, signal_date=s.get("bar_date"))
        elif tk in deferred and deferred[tk]["earnings"] < us_today.isoformat():
            info = deferred.pop(tk)
            if s.get("above_ma50"):
                s["breakout"] = True
                s["earnings_hold"] = _t("EARN_RELEASE_SAT", lang, signal_date=info["signal_date"], date=info["earnings"])


def premarket_guard(sat: dict, live: dict, lang=None) -> list[str]:
    """Rule B: do not chase a breakout that has already failed before the open.

    A breakout is yesterday's close above the 50-day average. If the pre-market price is back
    below that average, the entry is skipped. Backtest of 611 satellite entries (2026-12-05):
    those entries averaged +0.75% against +3.6% for the rest. The rule first lived in the
    lessons file as model guidance; since v0.3 it is enforced here, like every other signal.
    Returns the tickers held back.
    """
    held_back = []
    for tk, s in sat.items():
        pre = live.get(f"US.{tk}")
        if s.get("breakout") and pre and s.get("ma50") and pre < s["ma50"]:
            s["breakout"] = False
            s["premarket_hold"] = _t("PREMARKET_HOLD", lang, pre=pre, ma50=s["ma50"])
            held_back.append(tk)
    return held_back


def us_market_date(now_local: dt.datetime | None = None) -> dt.date:
    """Today's date on the US East Coast (the exchange's calendar)."""
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/New_York")).date() if now_local is None else \
            now_local.astimezone(ZoneInfo("America/New_York")).date()
    except Exception:        # no tz database on this machine: Melbourne evening is about 16h ahead of New York
        return ((now_local or dt.datetime.now()) - dt.timedelta(hours=16)).date()
