"""Shape checks for what the model returns.

These catch output that cannot be used at all (wrong types, missing fields) so
it can be sent back once for repair. They are deliberately not the risk rules:
a well-formed order that breaks a limit is the risk gate's job (risk.py), and
there it is rejected and logged, not repaired.
"""
from __future__ import annotations

from .params import BUCKETS

RULES = ("core_base", "core_dip_8", "core_dip_16", "sat_breakout", "sat_ma50_exit", "sat_stop_8pct", "opt_follow",
         "idea_entry", "idea_exit", "def_init", "def_rebal")


def _is_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def check_decision(d: dict) -> list[str]:
    """Problems with a trade decision; an empty list means it is well-formed."""
    problems = []
    orders = d.get("orders")
    if not isinstance(orders, list):
        return ["'orders' must be a list (use [] for no trade)"]
    for i, o in enumerate(orders):
        where = f"orders[{i}]"
        if not isinstance(o, dict):
            problems.append(f"{where} must be an object")
            continue
        if not isinstance(o.get("code"), str) or not o["code"].startswith("US."):
            problems.append(f"{where}.code must be a string like 'US.QQQ'")
        if o.get("side") not in ("BUY", "SELL"):
            problems.append(f"{where}.side must be BUY or SELL")
        if not _is_number(o.get("qty")):
            problems.append(f"{where}.qty must be a number")
        if not _is_number(o.get("limit_price")):
            problems.append(f"{where}.limit_price must be a number")
        if o.get("bucket") not in BUCKETS:
            problems.append(f"{where}.bucket must be one of {', '.join(BUCKETS)}")
        if not isinstance(o.get("reason"), str) or not o["reason"].strip():
            problems.append(f"{where}.reason is required")
    if not orders and not (isinstance(d.get("no_trade_reason"), str) and d["no_trade_reason"].strip()):
        problems.append("'no_trade_reason' is required when there are no orders")
    return problems


def check_review(d: dict) -> list[str]:
    if not isinstance(d.get("lessons_md"), str) or len(d["lessons_md"].strip()) < 200:
        return ["'lessons_md' must contain the full rewritten lessons file"]
    return []
