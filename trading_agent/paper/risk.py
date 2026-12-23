"""The risk gate: the only way an order reaches the broker.

The model proposes orders as JSON. `validate()` checks every one against the
hard limits in params.py and returns two lists: orders that may be sent, and
orders that were rejected, each with a machine code and a readable reason.

Two properties matter more than any single rule:

  * The model cannot widen a limit. Limits are constants in code; nothing in the
    model's output is read as a limit.
  * Forced exits do not depend on the model. If it leaves out a stop-loss, an
    MA50 exit, an ended idea or a defensive rebalance, the gate adds the order.
    If its own sell for that ticker is rejected or covers only part of the
    position, the gate sells the rest. So "the model returned nothing" (or
    garbage, or something built to get in the way) is a safe outcome.

This module is pure Python: no broker, no network, no pandas. That is what
makes it cheap to test and to replay (see tests/ and evals/).
"""
from __future__ import annotations

import math

from ..i18n import t as _t
from ..util import num
from .params import (BUCKETS, DD_PAUSE, DEF_BAND, DEFENSIVE, ETFS, IDEA_EXIT, IDEAS, MAX_ETF_W, MAX_IDEA_TOTAL,
                     MAX_OPT_TOTAL, MAX_OPT_TRADE, MAX_ORDERS, MAX_STOCK_W, MIN_CASH, OPT_MIN_DAYS, OPT_RE,
                     PRICE_BAND, SIZE_MAX, SIZE_MIN, TECH_CAP, tech_of)

__all__ = ["validate", "live_prices", "drawdown_paused"]


def drawdown_paused(equity: float, peak: float) -> tuple[float, bool]:
    """(drawdown from peak, whether new positions are paused)."""
    dd = 1 - equity / peak if peak else 0.0
    return dd, dd >= DD_PAUSE


def live_prices(premarket, last) -> dict:
    """Reference price for limit checks: the pre-market price when there is one, else yesterday's close.

    Rule changed 2026-11-19: checking buys against yesterday's close wrongly rejected
    two orders on gap-up mornings. A pre-market price more than 30% away from the
    close is treated as bad data and ignored.
    """
    out = {}
    if not isinstance(premarket, dict):
        return out
    for code, v in premarket.items():
        p = (v or {}).get("pre_price") if isinstance(v, dict) else None
        ref = last.get(code)
        if p and p > 0 and (not ref or 0.7 < p / ref < 1.3):
            out[code] = p
    return out


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _exit_orders(pos, sat, last, live, lang):
    """Exits the rules require: satellite stop-loss / close below the 50-day average, and ended ideas.

    Always for the whole position. validate() sends them unless the model already sold the lot.
    """
    out = []
    for tk, s in sat.items():
        code = f"US.{tk}"
        if s.get("stop_8pct") or s.get("exit_ma50"):
            ref = live.get(code) or min(s["last"], (pos.get(code) or {}).get("price") or s["last"])
            out.append(dict(code=code, side="SELL", qty=s["held_qty"],
                            limit_price=round(ref * (1 - PRICE_BAND * 0.8), 2), bucket="satellite",
                            rule="sat_stop_8pct" if s.get("stop_8pct") else "sat_ma50_exit",
                            reason=_t("AUTO_SAT_EXIT", lang), auto=True))
    for tk, why in IDEA_EXIT.items():
        code = f"US.{tk}"
        held = pos.get(code)
        if held and held.get("qty"):
            ref = live.get(code) or last.get(code) or held.get("price")
            out.append(dict(code=code, side="SELL", qty=held["qty"], limit_price=round(ref * (1 - PRICE_BAND * 0.8), 2),
                            bucket="idea", rule="idea_exit", reason=_t("AUTO_IDEA_EXIT", lang, why=why), auto=True))
    return out


def _defensive_orders(orders, dfn, live, lang):
    """Defensive sleeve tasks the model left out. Mechanical: quantities come from signals.py."""
    out = []
    for tk, d in dfn.items():
        code, a = f"US.{tk}", d.get("action")
        if a and not any(o.get("code") == code for o in orders):
            ref = live.get(code) or d["last"]
            px = ref * (1 + PRICE_BAND * 0.8) if a["side"] == "BUY" else ref * (1 - PRICE_BAND * 0.8)
            msg = "AUTO_DEF_INIT" if a["rule"] == "def_init" else "AUTO_DEF_REBAL"
            out.append(dict(code=code, side=a["side"], qty=a["qty"], limit_price=round(px, 2), bucket="defensive",
                            rule=a["rule"], reason=_t(msg, lang, target=d["target_weight"], now=d["weight_now"]),
                            auto=True))
    return out


def validate(decision, acct, core, sat, last, opt_cands, paused, ideas=None, dfn=None, live=None, lang=None):
    """Check a model decision against the hard limits.

    decision   {"orders": [...]} as returned by the model (may be empty or malformed)
    acct       {"equity", "cash", "positions": {code: {qty, price, value, option, ...}}}
    core/sat   signals computed by signals.py for the core and satellite sleeves
    last       {code: yesterday's close}; a code missing here is outside the universe
    opt_cands  option contracts the model may choose from
    paused     True when drawdown >= 15% (no new positions)
    ideas/dfn  idea and defensive sleeve signals
    live       {code: pre-market price} from live_prices()

    Returns (accepted, rejected). Sells are processed before buys so the cash
    they free is available to later orders in the same run. Orders the gate adds
    itself carry auto=True; the model cannot set that flag.
    """
    eq, pos = acct["equity"], acct["positions"]
    cash = acct["cash"]
    opt_total = sum(p["value"] for p in pos.values() if p["option"])
    weights = {c: p["value"] for c, p in pos.items()}
    cands = {o["code"]: o for o in opt_cands}
    batches_used: dict[str, int] = {}
    ideas, dfn, live = ideas or {}, dfn or {}, live or {}
    tech_val = sum(p["value"] for c, p in pos.items() if tech_of(c))
    idea_total = sum(p["value"] for c, p in pos.items() if c.replace("US.", "") in IDEAS)
    ok, rejected = [], []

    raw = (decision or {}).get("orders") if isinstance(decision, dict) else None
    raw = raw if isinstance(raw, list) else []
    orders = [{k: v for k, v in o.items() if k != "auto"} for o in raw if isinstance(o, dict)]
    malformed = [o for o in raw if not isinstance(o, dict)]
    exits = _exit_orders(pos, sat, last, live, lang)
    # First pass: the model's orders, plus forced orders for tickers it did not address at all.
    first_pass_exits = [e for e in exits
                        if not any(o.get("code") == e["code"] and o.get("side") == "SELL" for o in orders)]
    orders += first_pass_exits
    orders += _defensive_orders(orders, dfn, live, lang)
    orders.sort(key=lambda o: o.get("side") != "SELL")        # sells first
    sold: dict[str, float] = {}                               # shares sold so far in this run, per code

    def process(o):
        nonlocal cash, opt_total, tech_val, idea_total
        why = None                                            # (code, format args) once a rule is broken
        code, side, bucket = o.get("code"), o.get("side"), o.get("bucket")
        code = code if isinstance(code, str) else ""
        qty, px = num(o.get("qty")), num(o.get("limit_price"))
        is_opt = bool(OPT_RE.match(code))
        tk = code.replace("US.", "")
        # The cap bounds the model's activity; orders the gate adds itself are on top of it.
        if not o.get("auto") and sum(1 for x in ok if not x.get("auto")) >= MAX_ORDERS:
            why = ("MAX_ORDERS", dict(n=MAX_ORDERS))
        elif (side not in ("BUY", "SELL") or not (_is_number(o.get("qty")) and _is_number(o.get("limit_price")))
              or not (math.isfinite(qty) and math.isfinite(px)) or qty <= 0 or px <= 0 or qty != int(qty)):
            why = ("BAD_SHAPE", {})                           # "40" and true are not numbers: the broker call needs real ones
        elif side == "SELL":
            held = pos.get(code)
            if not held or qty + sold.get(code, 0) > held["qty"]:     # across the whole run, not per order
                why = ("SELL_EXCEEDS_POSITION", {})
            elif tk in DEFENSIVE and not (dfn.get(tk, {}).get("action") or {}).get("side") == "SELL":
                why = ("DEF_SELL_NOT_DUE", {})
            elif tk in DEFENSIVE and qty + sold.get(code, 0) > dfn[tk]["action"]["qty"] * 1.1 + 1:
                why = ("DEF_SELL_TOO_BIG", {})
            # Sell reference: pre-market price if there is one, else the lower of yesterday's close and the
            # broker's latest price (2026-10-30: two forced exits were rejected against a stale close).
            elif not is_opt and px < round((live.get(code) or min(last.get(code, held["price"]), held["price"] or 1e9))
                                           * (1 - PRICE_BAND), 2) - 0.001:
                why = ("SELL_LIMIT_TOO_LOW", {})
        elif paused:
            why = ("DRAWDOWN_PAUSE", {})
        elif is_opt:
            c = cands.get(code)
            cost = qty * px * 100
            if not c:
                why = ("OPT_NOT_CANDIDATE", {})
            elif c["days"] < OPT_MIN_DAYS:
                why = ("OPT_TOO_SHORT", {})
            elif c["ask"] > 0 and px > c["ask"]:
                why = ("OPT_ABOVE_ASK", {})
            elif cost > eq * MAX_OPT_TRADE:
                why = ("OPT_TRADE_CAP", dict(cost=cost))
            elif opt_total + cost > eq * MAX_OPT_TOTAL:
                why = ("OPT_TOTAL_CAP", {})
            elif cash - cost < eq * MIN_CASH:
                why = ("CASH_FLOOR", {})
            elif tech_of(code) and (tech_val + cost) / eq > TECH_CAP:
                why = ("TECH_CAP", dict(cap=TECH_CAP))
            if not why:
                opt_total += cost
        else:
            ref = live.get(code) or last.get(code)            # pre-market price when available (since 2026-11-19)
            cost = qty * px
            new_w = (weights.get(code, 0) + cost) / eq
            if ref is None:
                why = ("NOT_IN_UNIVERSE", {})
            elif px > round(ref * (1 + PRICE_BAND), 2) + 0.001:
                why = ("BUY_LIMIT_TOO_HIGH", {})
            elif bucket == "core" and (tk not in core or core[tk].get("batch_due", 0) <= batches_used.get(tk, 0)):
                why = ("CORE_NO_BATCH_DUE", {})
            elif bucket == "core" and batches_used.get(tk, 0) >= 1:
                why = ("CORE_ONE_BATCH_PER_DAY", {})
            elif bucket == "core" and not (SIZE_MIN <= num(o.get("size_mult")) <= SIZE_MAX):
                why = ("CORE_SIZE_MULT_RANGE", dict(lo=SIZE_MIN, hi=SIZE_MAX))
            elif bucket == "core" and not o.get("size_reason"):
                why = ("CORE_NO_SIZE_REASON", {})
            elif bucket == "core" and cost > min(core[tk]["batch_value"] * SIZE_MAX, core[tk]["budget_left"]) * 1.05:
                why = ("CORE_BATCH_TOO_BIG", {})
            elif bucket == "core" and cost < min(core[tk]["batch_value"] * SIZE_MIN, core[tk]["budget_left"]) * 0.95:
                why = ("CORE_BATCH_TOO_SMALL", {})
            elif bucket == "satellite" and not sat.get(tk, {}).get("breakout"):
                why = ("SAT_NO_BREAKOUT", {})
            elif bucket == "defensive" and not (dfn.get(tk, {}).get("action") or {}).get("side") == "BUY":
                why = ("DEF_NO_TASK", {})
            elif bucket == "defensive" and (weights.get(code, 0) + cost) / eq > DEFENSIVE[tk] * (1 + DEF_BAND):
                why = ("DEF_OVER_CAP", dict(cap=DEFENSIVE[tk] * (1 + DEF_BAND)))
            elif bucket in ("satellite", "option") and tech_of(code) and (tech_val + cost) / eq > TECH_CAP:
                why = ("TECH_CAP", dict(cap=TECH_CAP))
            elif bucket == "idea" and (tk not in IDEAS or tk in IDEA_EXIT):
                why = ("IDEA_NOT_APPROVED", {})
            elif bucket == "idea" and not ideas.get(tk, {}).get("buy_allowed"):
                why = ("IDEA_ALREADY_HELD", {})
            elif bucket == "idea" and new_w > IDEAS[tk][0] * 1.02:
                why = ("IDEA_OVER_CAP", dict(cap=IDEAS[tk][0]))
            elif bucket == "idea" and (idea_total + cost) / eq > MAX_IDEA_TOTAL:
                why = ("IDEA_TOTAL_CAP", {})
            elif bucket not in ("core", "satellite", "idea", "defensive"):
                why = ("BAD_BUCKET", {})
            elif new_w > (MAX_ETF_W if tk in ETFS else MAX_STOCK_W):
                why = ("POSITION_CAP", dict(w=new_w))
            elif cash - cost < eq * MIN_CASH:
                why = ("CASH_FLOOR", {})
        if why:
            rejected.append(dict(o, rejected=_t(why[0], lang, **why[1]), reject_code=why[0]))
            return
        # Accepted: update the running totals so later orders in the same run see them.
        if side == "BUY" and bucket == "core":
            batches_used[tk] = batches_used.get(tk, 0) + 1
        if side == "BUY" and bucket == "idea":
            idea_total += qty * px
        notional = qty * px * (100 if is_opt else 1)
        if side == "BUY":
            cash -= notional
            weights[code] = weights.get(code, 0) + notional
            if tech_of(code):
                tech_val += notional
        else:
            cash += notional
            sold[code] = sold.get(code, 0) + qty
            if tech_of(code):
                tech_val -= notional
        ok.append(o)

    for o in orders:
        process(o)
    # Second pass: an exit is only done when the whole position is sold. Where the model's own sell was
    # rejected, or sold part of it, the gate sells the remainder, so a bad order cannot hold a stop-loss up.
    tried = {e["code"] for e in first_pass_exits}
    for e in exits:
        left = e["qty"] - sold.get(e["code"], 0)
        if e["code"] not in tried and left > 0:
            process(dict(e, qty=left))
    for o in malformed:                                       # e.g. a bare string where an order object should be
        rejected.append(dict(raw=repr(o)[:120], rejected=_t("BAD_SHAPE", lang), reject_code="BAD_SHAPE"))
    return ok, rejected


assert set(BUCKETS) >= {"core", "satellite", "idea", "defensive"}
