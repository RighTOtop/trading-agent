"""The paper account's memory on disk: state, run journal, readable report, shadow book.

Everything is a plain file in the workspace's `agent/` folder, so every run can
be inspected, diffed and replayed later:

    state.json         peak equity, core batches done, pending orders, quarter markers
    paper_log.jsonl    one line per run: what the model said, what was sent, what was rejected and why
    report_paper.txt   the last five runs in readable form (the daily brief includes it)
    lessons.md         long-term memory, rewritten by the weekly review and fed into every decision
    input_*.json / decision_*.json / claude_*.json   the exact input, parsed decision and raw model reply
"""
from __future__ import annotations

import datetime as dt

from .. import settings
from ..util import append_jsonl, owner_note, read_jsonl, read_text, rjson, wjson, write_text

LESSONS_MAX = 12_000        # characters; the weekly review must fit the whole memory in this


def paths(agent_dir=None) -> dict:
    d = agent_dir or settings.AGENT_DIR
    return dict(dir=d, state=d / "state.json", log=d / "paper_log.jsonl", lessons=d / "lessons.md",
                lessons_prev=d / "lessons_prev.md", report=d / "report_paper.txt", lock=d / "trade.lock",
                context=d / "context_latest.json")


def load_state(agent_dir=None) -> dict:
    return rjson(paths(agent_dir)["state"], None) or {"peak_equity": 0, "core_batches": {}}


def save_state(state: dict, agent_dir=None) -> None:
    wjson(paths(agent_dir)["state"], state)


def recent_log(n: int, agent_dir=None) -> list[dict]:
    return read_jsonl(paths(agent_dir)["log"], last=n)


def ran_today(now: dt.datetime, agent_dir=None) -> bool:
    """A successful live run already happened today: the retry triggers must not trade twice."""
    today = f"{now:%Y-%m-%d}"
    return any(e.get("mode") == "live" and not e.get("error") and e.get("time", "").startswith(today)
               for e in recent_log(20, agent_dir))


def append_log(entry: dict, agent_dir=None, lang=None) -> None:
    append_jsonl(paths(agent_dir)["log"], entry)
    write_report(agent_dir, lang)


_LABELS = {
    "en": dict(title="[Paper account journal] last 5 runs, newest first", equity="equity", dd="drawdown",
               paused="  PAUSED: no new positions", recon="reconcile", view="view", none="no trade", learned="learned",
               note="note for owner"),
    "zh": dict(title="【模拟盘日志】模拟盘（最近 5 次运行，新的在上）", equity="总资产", dd="回撤",
               paused="  ⛔暂停开新仓", recon="对账", view="看法", none="不交易", learned="学到", note="给用户"),
}


def write_report(agent_dir=None, lang=None) -> str:
    """Rewrite report_paper.txt from the last five journal entries."""
    L = _LABELS.get(lang or settings.LANG, _LABELS["en"])
    out = [L["title"]]
    for e in reversed(recent_log(5, agent_dir)):
        out.append(f"\n> {e['time']}  {e['mode']}  {L['equity']} {e.get('equity') or 0:,.0f}"
                   f"  {L['dd']} {(e.get('drawdown') or 0):.1%}{L['paused'] if e.get('paused') else ''}")
        if e.get("error"):
            out.append(f"  ERROR {e['error']}")
        if e.get("reconcile"):
            out.append(f"  {L['recon']}: {'; '.join(e['reconcile'])}")
        if e.get("market_view"):
            out.append(f"  {L['view']}: {e['market_view']}")
        for o in e.get("executed", []):
            out.append(f"  OK   {o['side']} {o['code']} x{o['qty']} @ {o['limit_price']}"
                       f" [{o.get('rule', '')}] {o.get('status', '')}: {o.get('reason', '')}")
        for o in e.get("rejected", []):
            out.append(f"  REJ  {o.get('side')} {o.get('code')} x{o.get('qty')}: {o['rejected']}")
        if not e.get("executed") and e.get("no_trade_reason"):
            out.append(f"  {L['none']}: {e['no_trade_reason']}")
        if e.get("lessons"):
            out.append(f"  {L['learned']}: {e['lessons']}")
        note = owner_note(e)
        if note:
            out.append(f"  {L['note']}: {note}")
    text = "\n".join(out)
    write_text(paths(agent_dir)["report"], text)
    return text


def shadow_update(state: dict, core: dict, executed: list[dict], today: str) -> dict:
    """Shadow book: what the old fixed-size rule would have bought, next to what was actually bought.

    Since 2026-10-24 the model may size a core batch between 0.5x and 1.5x. To know whether that
    judgement is worth anything, a second ledger keeps buying the mechanical way (every batch that
    is due, at exactly 1/3 of the target). Returns the unrealised P/L of both books per ticker.
    Lesson recorded in docs/lessons.md: both books must use the same fill price or the comparison is biased.
    """
    sh = state.setdefault("shadow", {"batches": dict(state.get("core_batches", {})), "lots": [], "actual_lots": []})
    for tk, c in core.items():
        if "error" in c:
            continue
        n = max(0, c["crossed"] - sh["batches"].get(tk, 0))
        if n:
            sh["lots"].append(dict(t=tk, qty=int(c["batch_value"] * n // c["last"]), px=c["last"], date=today))
            sh["batches"][tk] = sh["batches"].get(tk, 0) + n
    for o in executed:
        if o.get("bucket") == "core" and o["side"] == "BUY" and o.get("status") != "FAILED":
            sh["actual_lots"].append(dict(t=o["code"][3:], qty=int(o["qty"]), px=o["limit_price"], date=today))
    out = {}
    for tk, c in core.items():
        if "error" in c:
            continue
        r = {}
        for book in ("lots", "actual_lots"):
            lots = [x for x in sh[book] if x["t"] == tk]
            cost = sum(x["qty"] * x["px"] for x in lots)
            r[book] = round((sum(x["qty"] for x in lots) * c["last"] - cost) / cost, 4) if cost else None
        out[tk] = dict(fixed_rule=r["lots"], actual=r["actual_lots"])
    return out


def read_lessons(agent_dir=None) -> str:
    return read_text(paths(agent_dir)["lessons"], LESSONS_MAX)


def write_lessons(text: str, agent_dir=None) -> None:
    """Replace the long-term memory, keeping the previous version next to it."""
    p = paths(agent_dir)
    old = read_text(p["lessons"])
    if old:
        write_text(p["lessons_prev"], old)
    write_text(p["lessons"], text[:LESSONS_MAX])
