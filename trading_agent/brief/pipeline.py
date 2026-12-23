"""The daily brief, end to end: collect -> analyse -> render -> (notify).

    python -m trading_agent brief            full run (collectors need their API keys; some need OpenD)
    python -m trading_agent brief --no-collect   reuse the report files already in the workspace
    python -m trading_agent brief --demo     sample inputs and a scripted analysis; needs nothing

Read-only: the brief places no orders and sends nothing anywhere. If the model
call fails, the page is still written with every data section and a notice
where the interpretation would be.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .. import settings
from ..advisor.policy import Policy
from ..advisor.portfolio import build_view, demo_view, load_portfolio
from ..util import append_jsonl, read_text
from . import collect, render
from .analyse import analyse, ground


def _view_from_workspace(market: dict) -> dict | None:
    """portfolio.json joined with the quotes the market collector already fetched."""
    path = settings.HOME / "portfolio.json"
    if not path.exists():
        return None
    pf = load_portfolio(path)
    quotes = {t: dict(last=q.get("last"), pre=q.get("pre_price"), ma50=q.get("ma50")) for t, q in (market.get("holdings") or {}).items()
              if isinstance(q, dict) and q.get("last")}
    return build_view(pf, quotes, Policy.from_dict(pf.get("policy")).cash_target)


def owner_rules() -> str:
    """The owner's standing decisions per holding: holding_rules.md in the workspace (private, never committed)."""
    return read_text(settings.HOME / "holding_rules.md", 4000)


def demo(lang: str = "en") -> tuple[str, dict]:
    """The sample page: no collectors, no model. Returns (html, meta)."""
    sample = json.loads(settings.fixture("brief", "sample.json").read_text(encoding="utf-8"))
    view = demo_view()
    held = {p["ticker"] for p in view["positions"]}
    ids = {n["id"] for n in sample["data"]["market"].get("news", [])} | {n["id"] for n in sample["data"].get("news", [])}
    analysis, dropped = ground(sample["analysis"], news_ids=ids, holdings=held, data_text=json.dumps(sample["data"]))
    now = dt.datetime.fromisoformat(sample["as_of"])
    page = render.to_html(analysis, sample["data"], view, now=now, lang=lang, meta=dict(dropped=dropped, backend="scripted"),
                          banner=sample["_note"], paper_text=sample.get("paper_text", ""))
    return page, dict(dropped=dropped)


def main(use_demo: bool = False, out=None, lang: str | None = None, run_collectors: bool = True, backend=None) -> int:
    lang = lang or settings.LANG
    if use_demo:
        page, _ = demo(lang=lang)
        target = Path(out or "brief_demo.html")
        target.write_text(page, encoding="utf-8")
        print("wrote", target)
        return 0
    now = dt.datetime.now()
    status = collect.run_collectors(now) if run_collectors else []
    data = collect.structured()
    view = _view_from_workspace(data["market"])
    text = collect.assemble(view, status)
    (settings.HOME / "brief_input.txt").write_text(text, encoding="utf-8")
    analysis, meta = (None, {"error": "no model backend"})
    if backend is not None:
        ids = {n.get("id") for n in data["market"].get("news") or []} | {n.get("id") for n in data["news"]}
        analysis, meta = analyse(backend, text, owner_rules(), news_ids=ids, now=now, lang=lang,
                                 holdings={p["ticker"] for p in (view or {}).get("positions", [])})
    page = render.to_html(analysis, data, view, now=now, lang=lang, meta=meta,
                          paper_text=read_text(settings.AGENT_DIR / "report_paper.txt", 3000))
    settings.BRIEFS_DIR.mkdir(parents=True, exist_ok=True)
    target = Path(out) if out else settings.BRIEFS_DIR / f"brief_{now:%Y%m%d_%H%M}.html"
    for p in (target, settings.HOME / "brief_latest.html"):
        p.write_text(page, encoding="utf-8")
    append_jsonl(settings.BRIEFS_DIR / "brief_log.jsonl", dict(at=f"{now:%Y-%m-%d %H:%M}", ok=bool(analysis), **meta))
    print(("ok " if analysis else "data only ") + str(target))
    return 0 if analysis else 2
