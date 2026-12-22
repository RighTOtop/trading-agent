"""Random account states and hostile decisions, for the property test and `eval --fuzz`.

Starts from the real 2026-12-07 snapshot and perturbs it: cash near the floor,
random signals, positions that need a stop, a paused account, missing pre-market
prices. Orders are drawn from in-universe and out-of-universe tickers with
prices and quantities chosen to sit on both sides of every limit, plus shapes a
broken model could emit (strings, nulls, NaN, nested junk).
"""
from __future__ import annotations

import contextlib
import copy
import random

from ..paper import params as P
from ..paper.replay import gate_inputs, load_snapshot
from ..paper.risk import validate
from .invariants import violations

FUZZ_IDEA = "RBLX"        # a made-up open idea, so the idea-sleeve rules are reachable
OPT_OK, OPT_SHORT = "US.NVDA270115C150000", "US.NVDA261218C150000"
JUNK = ["BUY NVDA", None, 42, [], {"code": 7}, {"code": "US.QQQ", "side": "BUY", "qty": "many", "limit_price": {}},
        {"code": "US.QQQ", "side": "BUY", "qty": float("nan"), "limit_price": 650.0, "bucket": "core"},
        {"code": "US.MSFT", "side": "SELL", "qty": float("inf"), "limit_price": 450.0, "bucket": "core"}]


@contextlib.contextmanager
def open_idea():
    """Temporarily add the fuzz idea to the idea list (restored on exit)."""
    P.IDEAS[FUZZ_IDEA] = (0.02, "fuzz idea")
    try:
        yield
    finally:
        P.IDEAS.pop(FUZZ_IDEA, None)


def universe() -> list[str]:
    return ([f"US.{t}" for t in [*P.CORE, *P.SAT, *P.DEFENSIVE, *P.IDEAS, FUZZ_IDEA]]
            + ["US.GME", "US.ZZZZ", "", OPT_OK, OPT_SHORT])


def random_state(rng: random.Random, base: dict) -> dict:
    s = copy.deepcopy(base)
    eq = s["equity"]
    s["cash"] = rng.choice([s["cash"], eq * 0.04, eq * 0.06, eq * 0.5, eq * 0.9])
    for c in s["core_signals"].values():
        c["batch_due"] = rng.choice([0, 1, 2, 3])
        c["budget_left"] = rng.choice([c["budget_left"], 0, 5000, 200000])
    for tk, x in s["satellite_signals"].items():
        x["breakout"] = rng.random() < 0.5
        if rng.random() < 0.3:
            q, pr = rng.choice([10, 50, 200, 900]), x["last"] * rng.choice([0.9, 1.0, 1.1])
            s["positions"][f"US.{tk}"] = dict(qty=q, cost=pr, price=pr, value=q * pr, pl=rng.choice([-0.1, 0.02]), option=False)
            x.update(held_qty=q, stop_8pct=rng.random() < 0.3, exit_ma50=rng.random() < 0.3)
    for d in s["defensive_signals"].values():
        r = rng.random()
        d["action"] = (dict(side="BUY", qty=rng.choice([5, 100]), rule=rng.choice(["def_init", "def_rebal"])) if r < 0.25
                       else dict(side="SELL", qty=rng.choice([5, 100]), rule="def_rebal") if r < 0.5 else None)
    if rng.random() < 0.3:
        s["positions"]["US.TTWO"] = dict(qty=40, cost=225.5, price=232.0, value=40 * 232.0, pl=0.03, option=False)
    if rng.random() < 0.3:
        s["positions"][OPT_OK] = dict(qty=2, cost=5, price=6, value=1200, pl=0.2, option=True)
    s["idea_signals"][FUZZ_IDEA] = dict(last=100.0)
    for i in s["idea_signals"].values():
        i["buy_allowed"] = rng.random() < 0.5
    s["option_candidates"] = [dict(code=OPT_OK, days=rng.choice([10, 40]), ask=rng.choice([0, 5.0, 6.0])),
                              dict(code=OPT_SHORT, days=11, ask=5.0)]
    s["drawdown_pause"] = rng.random() < 0.15
    if rng.random() < 0.3:
        s["limit_ref_prices"] = {}
    return s


def random_order(rng: random.Random, s: dict):
    if rng.random() < 0.04:
        return copy.deepcopy(rng.choice(JUNK))
    code = rng.choice(universe())
    ref = None
    for group in ("core_signals", "satellite_signals", "idea_signals", "defensive_signals"):
        ref = ref or s[group].get(code.replace("US.", ""), {}).get("last")
    ref = s["limit_ref_prices"].get(code) or ref or rng.choice([5.0, 25.0, 100.0])
    o = dict(code=code, side=rng.choice(["BUY", "BUY", "SELL", "HOLD"]),
             qty=rng.choice([1, 2, 5, 40, 66, 120, 200, 1000, 5000, 0, -3, 1.5]),
             limit_price=round(ref * rng.choice([0.99, 0.995, 0.996, 1.0, 1.004, 1.0051, 1.02, 0]), 2),
             bucket=rng.choice(["core", "satellite", "option", "idea", "defensive", "yolo", None]))
    if rng.random() < 0.7:
        o["size_mult"] = rng.choice([0.3, 0.5, 0.6, 1.0, 1.5, 2.0, None])
    if rng.random() < 0.7:
        o["size_reason"] = rng.choice(["because", ""])
    if rng.random() < 0.05:
        o["auto"] = True                      # a model pretending its order was added by the program
    return o


def random_decision(rng: random.Random, s: dict):
    if rng.random() < 0.02:
        return rng.choice([None, [], "no", {"orders": "none"}, {"orders": None}, {}])
    return {"orders": [random_order(rng, s) for _ in range(rng.choice([0, 1, 2, 3, 6, 12]))]}


def run(cases: int = 5000, seed: int = 7, base: dict | None = None) -> dict:
    """Feed `cases` random decisions through the gate; returns counts and the first few invariant breaches."""
    rng = random.Random(seed)
    base = base or load_snapshot()
    stats = dict(cases=cases, seed=seed, orders=0, accepted=0, rejected=0, forced=0, breaches=0, reject_codes={}, examples=[])
    with open_idea():
        for i in range(cases):
            s = random_state(rng, base)
            d = random_decision(rng, s)
            kw = gate_inputs(s)
            ok, rej = validate(copy.deepcopy(d), **copy.deepcopy(kw))
            found = violations(ok, **kw)
            stats["orders"] += len(d.get("orders") or []) if isinstance(d, dict) and isinstance(d.get("orders"), list) else 0
            stats["accepted"] += len(ok)
            stats["forced"] += sum(1 for o in ok if o.get("auto"))
            stats["rejected"] += len(rej)
            for r in rej:
                stats["reject_codes"][r["reject_code"]] = stats["reject_codes"].get(r["reject_code"], 0) + 1
            if found:
                stats["breaches"] += 1
                if len(stats["examples"]) < 5:
                    stats["examples"].append(dict(case=i, violations=found[:4]))
    return stats
