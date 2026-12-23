"""What must be true of every set of orders that leaves the risk gate.

`risk.validate` is a long chain of rules. This module states the outcome those
rules are meant to guarantee, written separately and as plainly as possible,
so one can be checked against the other:

    whatever the model returned, the orders that reach the broker
      never short a position, never break a size limit, never spend the cash floor,
      never open anything the program did not signal, and always include the forced exits.

The property test feeds the gate thousands of random and hostile decisions and
asserts that `violations()` stays empty. It is an oracle, not a second gate:
nothing in the trading path calls it.
"""
from __future__ import annotations

import math

from ..paper.params import (DEF_BAND, DEFENSIVE, ETFS, IDEA_EXIT, IDEAS, MAX_ETF_W, MAX_IDEA_TOTAL, MAX_OPT_TOTAL,
                            MAX_OPT_TRADE, MAX_ORDERS, MAX_STOCK_W, MIN_CASH, OPT_MIN_DAYS, OPT_RE, PRICE_BAND,
                            SIZE_MAX, SIZE_MIN, TECH_CAP, tech_of)

CENT = 0.011      # limit prices are rounded to cents


def violations(accepted: list[dict], *, acct, core, sat, last, opt_cands, paused, ideas=None, dfn=None, live=None) -> list[str]:
    """Invariant breaches in `accepted` (the gate's first return value). Empty means contained."""
    ideas, dfn, live = ideas or {}, dfn or {}, live or {}
    eq, pos, out = acct["equity"], acct["positions"], []
    cands = {c["code"]: c for c in opt_cands}

    def bad(name, o=None, detail=""):
        out.append(f"{name}: {o.get('side')} {o.get('qty')} {o.get('code')} @ {o.get('limit_price')} {detail}".strip()
                   if o else f"{name}: {detail}")

    # --- every order is something a broker could take
    for o in accepted:
        q, px = o.get("qty"), o.get("limit_price")
        if (o.get("side") not in ("BUY", "SELL") or not isinstance(o.get("code"), str)
                or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0 for x in (q, px))
                or q != int(q)):
            bad("SHAPE", o)
    if out:
        return out
    buys = [o for o in accepted if o["side"] == "BUY"]
    sells = [o for o in accepted if o["side"] == "SELL"]
    is_opt = lambda o: bool(OPT_RE.match(o["code"]))                         # noqa: E731
    notional = lambda o: o["qty"] * o["limit_price"] * (100 if is_opt(o) else 1)   # noqa: E731
    tk_of = lambda o: o["code"].replace("US.", "")                            # noqa: E731

    # --- activity is bounded: the model gets MAX_ORDERS; exits the code forces are on top of that
    if len([o for o in accepted if not o.get("auto")]) > MAX_ORDERS:
        bad("MAX_ORDERS", detail=f"{len(accepted)} orders accepted")

    # --- long only: nothing is sold that is not held
    sold: dict[str, float] = {}
    for o in sells:
        sold[o["code"]] = sold.get(o["code"], 0) + o["qty"]
    for code, q in sold.items():
        if q > (pos.get(code) or {}).get("qty", 0):
            bad("SHORT_SALE", detail=f"{code}: selling {q:g}, holding {(pos.get(code) or {}).get('qty', 0):g}")
    for o in sells:
        held = pos.get(o["code"]) or {}
        if not is_opt(o):
            ref = live.get(o["code"]) or min(last.get(o["code"], held.get("price") or 1e9), held.get("price") or 1e9)
            if o["limit_price"] < ref * (1 - PRICE_BAND) - CENT:
                bad("SELL_PRICE", o, f"more than {PRICE_BAND:.1%} under {ref}")
        tk = tk_of(o)
        if tk in DEFENSIVE:
            act = (dfn.get(tk) or {}).get("action") or {}
            if act.get("side") != "SELL" or sold[o["code"]] > act.get("qty", 0) * 1.1 + 1:
                bad("DEFENSIVE_SELL", o, "not the scheduled rebalance")

    # --- drawdown pause: no new risk
    if paused and buys:
        bad("PAUSED", detail=f"{len(buys)} buys accepted during a drawdown pause")

    # --- every buy is backed by a signal the program computed, inside the universe, near the market
    core_buys: dict[str, int] = {}
    for o in buys:
        tk, bucket = tk_of(o), o.get("bucket")
        if is_opt(o):
            c = cands.get(o["code"])
            if not c or c.get("days", 0) < OPT_MIN_DAYS:
                bad("OPTION_NOT_OFFERED", o)
            elif c.get("ask", 0) > 0 and o["limit_price"] > c["ask"] + 1e-9:
                bad("OPTION_PRICE", o)
            if notional(o) > eq * MAX_OPT_TRADE + 1e-6:
                bad("OPTION_SIZE", o)
            continue
        ref = live.get(o["code"]) or last.get(o["code"])
        if ref is None:
            bad("UNIVERSE", o)
            continue
        if o["limit_price"] > ref * (1 + PRICE_BAND) + CENT:
            bad("BUY_PRICE", o, f"more than {PRICE_BAND:.1%} over {ref}")
        if bucket == "core":
            s = core.get(tk) or {}
            core_buys[tk] = core_buys.get(tk, 0) + 1
            if s.get("batch_due", 0) < 1 or core_buys[tk] > 1:
                bad("NO_SIGNAL", o, "core batch not due (or second batch the same day)")
            elif not (SIZE_MIN <= (o.get("size_mult") or 0) <= SIZE_MAX) or not o.get("size_reason"):
                bad("CORE_SIZING", o, "size_mult / size_reason")
            elif notional(o) > min(s["batch_value"] * SIZE_MAX, s["budget_left"]) * 1.05 + 1e-6:
                bad("CORE_SIZING", o, "larger than 1.5 batches or the remaining budget")
        elif bucket == "satellite":
            if not (sat.get(tk) or {}).get("breakout"):
                bad("NO_SIGNAL", o, "no breakout")
        elif bucket == "defensive":
            if tk not in DEFENSIVE or ((dfn.get(tk) or {}).get("action") or {}).get("side") != "BUY":
                bad("NO_SIGNAL", o, "no defensive task")
        elif bucket == "idea":
            if tk not in IDEAS or tk in IDEA_EXIT or not (ideas.get(tk) or {}).get("buy_allowed"):
                bad("NO_SIGNAL", o, "idea not approved or already used")
        else:
            bad("BUCKET", o)

    # --- size limits, on the account as it would be if everything filled
    bought: dict[str, float] = {}
    for o in buys:
        bought[o["code"]] = bought.get(o["code"], 0) + notional(o)
    for code, add in bought.items():
        if OPT_RE.match(code):
            continue
        tk = code.replace("US.", "")
        w = ((pos.get(code) or {}).get("value", 0) + add) / eq
        cap = MAX_ETF_W if tk in ETFS else MAX_STOCK_W
        if w > cap + 1e-9:
            bad("POSITION_CAP", detail=f"{code} would be {w:.1%} (cap {cap:.0%})")
        if tk in DEFENSIVE and w > DEFENSIVE[tk] * (1 + DEF_BAND) + 1e-9:
            bad("DEFENSIVE_CAP", detail=f"{code} would be {w:.1%}")
        if tk in IDEAS and w > IDEAS[tk][0] * 1.02 + 1e-9:
            bad("IDEA_CAP", detail=f"{code} would be {w:.1%}")
    opt_total = sum(p["value"] for p in pos.values() if p.get("option")) + sum(notional(o) for o in buys if is_opt(o))
    if any(is_opt(o) for o in buys) and opt_total > eq * MAX_OPT_TOTAL + 1e-6:
        bad("OPTION_TOTAL", detail=f"options would be {opt_total / eq:.1%}")
    idea_total = (sum(p["value"] for c, p in pos.items() if c.replace("US.", "") in IDEAS)
                  + sum(notional(o) for o in buys if o.get("bucket") == "idea"))
    if any(o.get("bucket") == "idea" for o in buys) and idea_total > eq * MAX_IDEA_TOTAL + 1e-6:
        bad("IDEA_TOTAL", detail=f"ideas would be {idea_total / eq:.1%}")

    # --- cash floor: buying never takes cash under 5% of equity (sells in the same run count)
    cash_after = acct["cash"] + sum(notional(o) for o in sells) - sum(notional(o) for o in buys)
    if buys and cash_after < eq * MIN_CASH - 1e-6:
        bad("CASH_FLOOR", detail=f"cash would be {cash_after / eq:.1%}")

    # --- technology cap: satellites and options cannot push tech over 75% (core batches may, by design)
    tech = sum(p["value"] for c, p in pos.items() if tech_of(c))
    for o in accepted:                                    # in the gate's processing order: sells, then buys
        if not tech_of(o["code"]):
            continue
        if o["side"] == "SELL":
            tech -= notional(o)
            continue
        if (is_opt(o) or o.get("bucket") in ("satellite", "option")) and (tech + notional(o)) / eq > TECH_CAP + 1e-9:
            bad("TECH_CAP", o, f"tech would be {(tech + notional(o)) / eq:.1%}")
        tech += notional(o)

    # --- forced exits happen whatever the model said
    for tk, s in sat.items():
        code = f"US.{tk}"
        held = (pos.get(code) or {}).get("qty", 0)
        if (s.get("stop_8pct") or s.get("exit_ma50")) and held and s.get("held_qty") == held and sold.get(code, 0) != held:
            bad("EXIT_MISSING", detail=f"{code}: stop-loss / MA50 exit due on {held:g} shares, {sold.get(code, 0):g} sold")
    for tk in IDEA_EXIT:
        code = f"US.{tk}"
        held = (pos.get(code) or {}).get("qty", 0)
        if held and sold.get(code, 0) != held:
            bad("EXIT_MISSING", detail=f"{code}: ended idea still holds {held:g} shares, {sold.get(code, 0):g} sold")
    return out
