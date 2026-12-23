"""A portfolio as the advisor sees it: holdings from a local file, joined with market quotes.

The advisor reads holdings from `portfolio.json` in the workspace, a file the owner
maintains (or exports from a broker). It has no broker account connection of any kind,
so it cannot place, change or cancel an order: there is nothing to misuse.
"""
from __future__ import annotations

import json
from pathlib import Path


def load_portfolio(path) -> dict:
    """{"as_of", "cash", "positions": [{"ticker", "qty", "cost", "theme"?}], "policy"?: {...}, "notes"?: {...}}"""
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data.get("positions"), list) or "cash" not in data:
        raise ValueError(f"{path}: expected 'cash' and a 'positions' list")
    for p in data["positions"]:
        if not (isinstance(p.get("ticker"), str) and p.get("qty", 0) > 0 and p.get("cost", 0) > 0):
            raise ValueError(f"{path}: every position needs ticker, qty > 0 and cost > 0 (got {p})")
    return data


def _pct(a, b):
    return round(a / b - 1, 5) if a and b else None


def build_view(portfolio: dict, quotes: dict, cash_target: float) -> dict:
    """Everything the model is shown, computed here so the numbers are right before it writes a word.

    quotes: ticker -> {"last", "pre"?, "ma50"?, "ma200"?, "high_60d"?, "high_52w"?, "low_52w"?, "earnings"?}
    Positions without a quote are listed under `unpriced` and left out of the totals' weights.
    """
    rows, unpriced = [], []
    for p in portfolio["positions"]:
        q = quotes.get(p["ticker"])
        if not q or not q.get("last"):
            unpriced.append(p["ticker"])
            continue
        px = q.get("pre") or q["last"]                       # latest tradable price: pre-market when there is one
        rows.append(dict(
            ticker=p["ticker"], theme=p.get("theme") or "other", qty=p["qty"], cost=p["cost"], price=px,
            last_close=q["last"], value=round(p["qty"] * px, 2), pl_pct=_pct(px, p["cost"]),
            pl_usd=round(p["qty"] * (px - p["cost"]), 2),
            vs_ma50=_pct(px, q.get("ma50")), vs_ma200=_pct(px, q.get("ma200")),
            from_60d_high=_pct(px, q.get("high_60d")),
            from_52w_high=_pct(px, q.get("high_52w")), from_52w_low=_pct(px, q.get("low_52w")),
            ma50=q.get("ma50"), ma200=q.get("ma200"), high_60d=q.get("high_60d"),
            high_52w=q.get("high_52w"), low_52w=q.get("low_52w"),
            earnings=q.get("earnings"), note=(portfolio.get("notes") or {}).get(p["ticker"])))
    cash = float(portfolio["cash"])
    invested = sum(r["value"] for r in rows)
    equity = round(invested + cash, 2)
    for r in rows:
        r["weight"] = round(r["value"] / equity, 4) if equity else 0
    rows.sort(key=lambda r: -r["value"])
    themes: dict[str, float] = {}
    for r in rows:
        themes[r["theme"]] = round(themes.get(r["theme"], 0) + r["weight"], 4)
    deployable = round(max(0.0, cash - cash_target * equity), 2)
    return dict(
        as_of=portfolio.get("as_of"), equity=equity, cash=round(cash, 2),
        cash_pct=round(cash / equity, 4) if equity else 0, cash_target=cash_target,
        deployable_cash=deployable,                          # only cash above the target may fund new buys
        unrealised_pl=round(sum(r["pl_usd"] for r in rows), 2),
        top3_weight=round(sum(r["weight"] for r in rows[:3]), 4), themes=themes,
        positions=rows, unpriced=unpriced,
        watch={t: q for t, q in quotes.items() if t not in {r["ticker"] for r in rows} and t not in unpriced})


def demo_view(policy=None) -> dict:
    """The made-up sample portfolio joined with the saved 2026-12-07 quotes (used by the demo, evals and tests)."""
    from .. import settings
    from .policy import Policy
    from .quotes import from_file
    pf = load_portfolio(settings.fixture("advisor", "sample_portfolio.json"))
    policy = policy or Policy.from_dict(pf.get("policy"))
    return build_view(pf, from_file(settings.fixture("advisor", "quotes_2026-12-07.json")), policy.cash_target)
