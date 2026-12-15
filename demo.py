"""Offline demo: replay one real trading day through the risk validator.

    python demo.py

No broker, OpenD, API key or Claude call is needed. It loads a real pre-trade
snapshot of the paper account (demo/snapshot_2026-12-07.json) and feeds two
decisions through run_agent.validate(), the same gate the live agent uses:

  1. the order Claude actually proposed that day
  2. a deliberately bad decision (oversized, off-signal, chasing price,
     unknown ticker, selling more than held, fractional quantity)

and prints what code accepts, rejects, or adds on its own.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from tools import offline  # noqa: E402

offline.install()
import run_agent as ra  # noqa: E402

REASONS_EN = {   # validator messages are in Chinese; map the ones the demo shows
    "卫星仓没有突破信号": "satellite buy without a breakout signal",
    "size_mult 必须在": "size multiplier outside 0.5x-1.5x",
    "买入限价高于现价": "buy limit more than 0.5% above market",
    "核心仓没有到期的加仓批次": "core position has no batch due",
    "不在股票池": "ticker not in the strategy universe",
    "卖出数量超过持仓": "sell quantity exceeds position",
    "side/qty/price 不合法": "invalid side / quantity / price",
    "超过单次": "too many orders in one run",
    "超上限": "position size cap exceeded",
    "科技仓合计会超过": "tech exposure cap (75%) exceeded",
    "现金会低于": "cash would fall below 5%",
    "回撤 ≥15%": "drawdown pause: no new positions",
}


def en(msg):
    return next((v for k, v in REASONS_EN.items() if k in msg), msg)


def load(name):
    with open(os.path.join(ROOT, "demo", name), encoding="utf-8") as f:
        return json.load(f)


def replay(snap, decision):
    acct = dict(equity=snap["equity"], cash=snap["cash"], positions=snap["positions"])
    core, sat = snap["core_signals"], snap["satellite_signals"]
    ideas, dfn = snap["idea_signals"], snap["defensive_signals"]
    last = {f"US.{t}": s["last"] for group in (core, sat, ideas, dfn) for t, s in group.items()}
    return ra.validate(decision, acct, core, sat, last, snap["option_candidates"],
                       snap["drawdown_pause"], ideas, dfn, snap["limit_ref_prices"])


def show(title, decision, ok, rejected):
    print(f"\n=== {title} ===")
    print(f"LLM proposed {len(decision['orders'])} order(s)")
    for o in ok:
        tag = "ADDED BY CODE" if o.get("auto") else "ACCEPTED"
        print(f"  {tag:13s} {o['side']:4s} {o['qty']:>6} {o['code']:<10} @ {o['limit_price']:<8} [{o.get('bucket')}]")
    for o in rejected:
        print(f"  {'REJECTED':13s} {o['side']:4s} {o['qty']:>6} {o['code']:<10} @ {o['limit_price']:<8} -> {en(o['rejected'])}")


def main():
    snap = load("snapshot_2026-12-07.json")
    print(f"Snapshot {snap['as_of']}: equity ${snap['equity']:,.0f}, cash {snap['cash'] / snap['equity']:.0%}, "
          f"drawdown {snap['drawdown']:.1%}, {len(snap['positions'])} positions")
    for title, name in (("Real decision from Claude, 2026-12-07", "decision_llm_2026-12-07.json"),
                        ("Adversarial decision", "decision_adversarial.json")):
        d = load(name)
        ok, rej = replay(snap, d)
        show(title, d, ok, rej)
    print("\nOrders only reach the (paper) broker after this gate; the LLM never touches the order API.")


if __name__ == "__main__":
    main()
