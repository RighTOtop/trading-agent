"""Gather the brief's raw data: run each collector, then assemble what they wrote.

Every collector is a separate process with a timeout. One slow or failing API
costs the brief that section, shown as missing, and nothing else. Collectors
that need the moomoo quote gateway are skipped when it is not running.
"""
from __future__ import annotations

import datetime as dt
import subprocess
import sys

from .. import settings
from ..ops.notify import opend_up
from ..util import read_text, rjson

# (section title, collector module, report file, needs OpenD)
STEPS = [
    ("Market and pre-market", "market_overview", "report_market.txt", True),
    ("Key price levels", "price_levels", "report_levels.txt", True),
    ("Macro and earnings", "macro_earnings", "report_macro.txt", False),
    ("Fed odds and data calendar", "macro_odds", "report_odds.txt", False),
    ("Holdings news", "news_fetch", "report_news.txt", False),
    ("SEC filings", "sec_filings", "report_sec.txt", False),
    ("Analyst ratings", "analyst_fetch", "report_analyst.txt", False),
    ("Market scan", "market_scan", "report_scan.txt", True),
    ("Global events", "event_watch", "report_events.txt", False),
    ("Value scan", "value_scan", "report_value.txt", False),
]
WEEKLY = {"value_scan": 0}          # module -> weekday it runs on (0 = Monday); also re-run when older than a week


def run_collectors(now: dt.datetime | None = None, timeout: int = 400) -> list[str]:
    """Run what is due. Returns one status line per step."""
    now = now or dt.datetime.now()
    have_opend = opend_up()
    status = []
    for title, module, report, needs_opend in STEPS:
        path = settings.HOME / report
        if needs_opend and not have_opend:
            status.append(f"skipped  {title}: OpenD is not running")
            continue
        if module in WEEKLY:
            fresh = path.exists() and now.timestamp() - path.stat().st_mtime < 6.5 * 86400
            if now.weekday() != WEEKLY[module] and fresh:
                status.append(f"skipped  {title}: weekly")
                continue
        try:
            r = subprocess.run([sys.executable, "-m", f"trading_agent.collectors.{module}"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=timeout, cwd=str(settings.HOME),
                               stdin=subprocess.DEVNULL, env=settings.child_env())
            ok = r.returncode == 0 and path.exists()
            status.append(f"{'ok      ' if ok else 'FAILED  '} {title}" + ("" if ok else f": {(r.stderr or r.stdout)[-200:]}"))
        except subprocess.TimeoutExpired:
            status.append(f"FAILED   {title}: timed out")
    return status


def portfolio_text(view: dict | None) -> str:
    """The holdings section, from portfolio.json joined with quotes (the same view the advisor uses)."""
    if not view:
        return "(no portfolio.json in the workspace)"
    lines = [f"Equity ${view['equity']:,.0f} | cash {view['cash_pct']:.1%} (target {view['cash_target']:.0%}) | "
             f"top-3 weight {view['top3_weight']:.0%}"]
    for p in view["positions"]:
        bits = [f"{p['ticker']}: weight {p['weight']:.1%}", f"cost {p['cost']:.2f}", f"price {p['price']:.2f}", f"P/L {p['pl_pct']:+.1%}"]
        if p.get("vs_ma50") is not None:
            bits.append(f"vs 50-day average {p['vs_ma50']:+.1%}")
        if p.get("note"):
            bits.append(f"owner's note: {p['note']}")
        lines.append("- " + ", ".join(bits))
    return "\n".join(lines)


def assemble(view: dict | None = None, status: list[str] | None = None, max_chars: int = 6000) -> str:
    """One text block for the prompt: every report that exists, each under its title."""
    parts = ["\n".join(status)] if status else []
    parts.append("######## Portfolio ########\n" + portfolio_text(view))
    for title, _, report, _ in STEPS:
        parts.append(f"######## {title} ########\n" + read_text(settings.HOME / report, max_chars, "(missing)"))
    parts.append("######## Paper account journal ########\n" + read_text(settings.AGENT_DIR / "report_paper.txt", 3000, "(no runs yet)"))
    return "\n\n".join(parts)


def structured() -> dict:
    """The JSON files the page is drawn from (charts and tables need numbers, not text)."""
    return dict(market=rjson(settings.HOME / "report_market.json", {}) or {}, news=rjson(settings.HOME / "report_news.json", []) or [],
                odds=rjson(settings.HOME / "report_odds.json", {}) or {}, sec=rjson(settings.HOME / "report_sec.json", {}) or {},
                events=rjson(settings.HOME / "report_events.json", []) or [])
