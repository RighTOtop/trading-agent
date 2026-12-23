"""Turn an AdviceResult into something a person reads: Markdown for the terminal, HTML for a card."""
from __future__ import annotations

import html

E = html.escape


def _pct(x, d=1):
    return "-" if x is None else f"{x * 100:+.{d}f}%"


def _px(x):
    return f"{x:,.2f}" if isinstance(x, (int, float)) and not isinstance(x, bool) else str(x)


def _usd(x):
    return f"-${-x:,.0f}" if x < 0 else f"${x:,.0f}"


def to_markdown(view: dict, result) -> str:
    if result.advice is None:
        return f"**No advice produced**: {result.error}"
    a = result.advice
    out = [f"## Portfolio advice ({view.get('as_of') or 'today'})", "",
           f"Equity ${view['equity']:,.0f} | cash {view['cash_pct']:.1%} (target {view['cash_target']:.0%}) | "
           f"deployable ${view['deployable_cash']:,.0f} | top-3 weight {view['top3_weight']:.0%}", "", a.get("summary", ""), "",
           "| Ticker | Weight | P/L | vs MA50 | Stance | Note |", "|---|---|---|---|---|---|"]
    stance = {p.get("ticker"): p for p in a.get("positions") or [] if isinstance(p, dict)}
    for p in view["positions"]:
        s = stance.get(p["ticker"], {})
        out.append(f"| {p['ticker']} | {p['weight']:.1%} | {_pct(p['pl_pct'])} | {_pct(p['vs_ma50'])} | "
                   f"{s.get('stance', '-')} | {s.get('note', '')} |")
    out += ["", "### Order tickets to consider (you place them; nothing is sent automatically)"]
    if a.get("tickets"):
        out += ["| # | Side | Qty | Ticker | Limit | TIF | Place when | Abandon if |", "|---|---|---|---|---|---|---|---|"]
        for i, t in enumerate(a["tickets"], 1):
            out.append(f"| {i} | {t['side']} | {t['qty']} | {t['ticker']} | {_px(t['limit'])} | {t['tif']} | "
                       f"{t['trigger']} | {t['abandon_if']} |")
        out += [""] + [f"{i}. {t['rationale']}" for i, t in enumerate(a["tickets"], 1)]
    else:
        out.append(f"None. {a.get('no_action_reason') or ''}")
    if result.blocked:
        out += ["", "### Blocked by your policy (shown so you can see what the model got wrong)"]
        for b in result.blocked:
            t = b["ticket"]
            out.append(f"- {t.get('side')} {t.get('qty')} {t.get('ticker')} @ {_px(t.get('limit'))}: " + "; ".join(b["why"]))
    warns = [f for f in result.findings if f.level == "warn"]
    if warns:
        out += ["", "### Check before acting"] + [f"- {f.message}" for f in warns]
    if a.get("risks"):
        out += ["", "### Risks"] + [f"- {r}" for r in a["risks"]]
    first = [f for f in result.first_findings if f.level == "block"]
    if first and result.rounds > 1:
        out += ["", "### Review trail (what the policy check caught in the first draft)"]
        out += [f"- `{f.code}` {f.message}" for f in first]
    out += ["", f"_Model drafts: {result.rounds}. Blocking findings on the first draft: {len(first)}. Not financial advice._"]
    return "\n".join(out)


_CSS = """
:root{--bg:#f6f7f9;--card:#fff;--fg:#1d2330;--mute:#6b7485;--line:#e4e7ec;--up:#12855b;--dn:#c93a35;--acc:#2f5fd0;--warn:#8a5a00;--warnbg:#fff6e0;--blockbg:#fdeceb}
@media (prefers-color-scheme:dark){:root{--bg:#12151b;--card:#1b2029;--fg:#e6e9ef;--mute:#98a1b3;--line:#2a313d;--up:#39c78a;--dn:#ff7a73;--acc:#7f9cff;--warn:#f2c76b;--warnbg:#3a2e17;--blockbg:#3b1f1e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 -apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:20px}h1{font-size:22px;margin:4px 0}h2{font-size:16px;margin:0 0 10px}
section{background:var(--card);border-radius:12px;padding:16px 18px;margin:14px 0;border:1px solid var(--line)}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}.chip{border:1px solid var(--line);border-radius:8px;padding:5px 10px;font-size:13px}
.chip b{display:block;font-size:17px}.mute{color:var(--mute)}.up{color:var(--up)}.dn{color:var(--dn)}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{padding:7px 6px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{color:var(--mute);font-weight:500;font-size:12.5px}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.tag{display:inline-block;border-radius:6px;padding:1px 8px;font-size:12px;border:1px solid var(--line)}
.buy{color:var(--up);font-weight:600}.sell{color:var(--dn);font-weight:600}.blocked{background:var(--blockbg)}.warn{background:var(--warnbg);color:var(--warn)}
li{margin:4px 0}.scroll{overflow-x:auto}footer{color:var(--mute);font-size:12px;text-align:center;margin:18px 0}
"""


def to_html(view: dict, result, title: str = "Portfolio advice", banner: str = "") -> str:
    a = result.advice or {}

    def signed(x):
        return f'<span class="{"up" if (x or 0) >= 0 else "dn"}">{_pct(x)}</span>' if x is not None else "-"

    stance = {p.get("ticker"): p for p in a.get("positions") or [] if isinstance(p, dict)}
    pos_rows = "".join(
        f"<tr><td><b>{E(p['ticker'])}</b> <span class='mute'>{E(p['theme'])}</span></td><td class='n'>{p['weight']:.1%}</td>"
        f"<td class='n'>{p['cost']:.2f}</td><td class='n'>{p['price']:.2f}</td><td class='n'>{signed(p['pl_pct'])}</td>"
        f"<td class='n'>{signed(p['vs_ma50'])}</td><td><span class='tag'>{E(str(stance.get(p['ticker'], {}).get('stance', '-')))}</span></td>"
        f"<td>{E(str(stance.get(p['ticker'], {}).get('note', '')))}</td></tr>" for p in view["positions"])
    tickets = a.get("tickets") or []
    t_rows = "".join(
        f"<tr><td>{i}</td><td class='{t['side'].lower()}'>{E(t['side'])}</td><td class='n'>{E(str(t['qty']))}</td><td><b>{E(t['ticker'])}</b></td>"
        f"<td class='n'>{E(_px(t['limit']))}</td><td>{E(t['tif'])}</td><td>{E(t['trigger'])}</td><td>{E(t['abandon_if'])}</td></tr>"
        f"<tr><td></td><td colspan='7' class='mute'>{E(t['rationale'])}</td></tr>" for i, t in enumerate(tickets, 1))
    blocked = "".join(
        f"<tr class='blocked'><td class='{str(b['ticket'].get('side', '')).lower()}'>{E(str(b['ticket'].get('side')))}</td>"
        f"<td class='n'>{E(str(b['ticket'].get('qty')))}</td><td><b>{E(str(b['ticket'].get('ticker')))}</b></td>"
        f"<td class='n'>{E(_px(b['ticket'].get('limit')))}</td><td>{E('; '.join(b['why']))}</td></tr>" for b in result.blocked)
    first = [f for f in result.first_findings if f.level == "block"]
    trail = "".join(f"<li><span class='tag'>{E(f.code)}</span> {E(f.message)}</li>" for f in first) if result.rounds > 1 else ""
    warns = "".join(f"<li>{E(f.message)}</li>" for f in result.findings if f.level == "warn")
    risks = "".join(f"<li>{E(str(r))}</li>" for r in a.get("risks") or [])
    first_blocks = len(first)
    body = f"""
{f'<section class="warn">{E(banner)}</section>' if banner else ''}
<h1>{E(title)}</h1><div class="mute">as of {E(str(view.get('as_of') or ''))} · read-only analysis · the owner places every order</div>
<section><div class="chips">
<div class="chip"><span class="mute">Equity</span><b>${view['equity']:,.0f}</b></div>
<div class="chip"><span class="mute">Cash (target {view['cash_target']:.0%})</span><b>{view['cash_pct']:.1%}</b></div>
<div class="chip"><span class="mute">Deployable</span><b>${view['deployable_cash']:,.0f}</b></div>
<div class="chip"><span class="mute">Unrealised P/L</span><b>{_usd(view['unrealised_pl'])}</b></div>
<div class="chip"><span class="mute">Top-3 weight</span><b>{view['top3_weight']:.0%}</b></div></div>
<p>{E(a.get('summary', result.error or ''))}</p></section>
<section><h2>Positions</h2><div class="scroll"><table><tr><th>Ticker</th><th class="n">Weight</th><th class="n">Cost</th><th class="n">Price</th>
<th class="n">P/L</th><th class="n">vs MA50</th><th>Stance</th><th>Note</th></tr>{pos_rows}</table></div></section>
<section><h2>Order tickets to consider</h2>
{f'<div class="scroll"><table><tr><th>#</th><th>Side</th><th class="n">Qty</th><th>Ticker</th><th class="n">Limit</th><th>TIF</th><th>Place when</th><th>Abandon if</th></tr>{t_rows}</table></div>' if tickets else f'<p class="mute">None. {E(str(a.get("no_action_reason") or ""))}</p>'}
</section>
{f'<section><h2>Blocked by policy</h2><p class="mute">Removed before reaching you; shown so the model&#39;s mistakes stay visible.</p><div class="scroll"><table><tr><th>Side</th><th class="n">Qty</th><th>Ticker</th><th class="n">Limit</th><th>Why</th></tr>{blocked}</table></div></section>' if blocked else ''}
{f'<section class="warn"><h2>Check before acting</h2><ul>{warns}</ul></section>' if warns else ''}
{f'<section><h2>Risks</h2><ul>{risks}</ul></section>' if risks else ''}
{f'<section><h2>Review trail</h2><p class="mute">The first draft broke the policy; the model was shown these findings and wrote the version above.</p><ul>{trail}</ul></section>' if trail else ''}
<footer>Model drafts: {result.rounds} · blocking findings on the first draft: {first_blocks} · {E(str(result.llm.get('backend', '')))} {E(str(result.llm.get('model', '')))} · not financial advice</footer>"""
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{E(title)}</title><style>{_CSS}</style></head><body><main>{body}</main></body></html>'
