"""The brief as one self-contained HTML page (no scripts, no external assets; light and dark)."""
from __future__ import annotations

import html

E = html.escape

L = {
    "en": dict(title="US market brief", no_ai="No interpretation was generated: {err}. The data sections below are complete.",
               market="Market", recap="Last session", premarket="Today", macro="Macro", sectors="Sectors, last session",
               movers_up="Pre-market gainers", movers_dn="Pre-market losers", news="News that matters", portfolio="Portfolio",
               equity="Equity", cash="Cash", pl="Unrealised P/L", top3="Top-3 weight", ticker="Ticker", weight="Weight",
               cost="Cost", price="Price", vs50="vs 50-day", status="Status", note="Note", alerts="Watch", ideas="Worth considering",
               calendar="Calendar, filings and events", earnings="Earnings", filings="Filings", events="Global events",
               fomc="Next FOMC", odds="Prediction markets", data="Data due", opps="Research candidates", why="Why", risk="Risk",
               paper="Paper account (run by the agent)", decisions="For you to decide", none="Nothing needs your decision today.",
               dropped="{n} item(s) removed by the grounding check (cited something that is not in the data).",
               foot="Read-only analysis. Not financial advice.", day="day", pre="pre", level=dict(ok="ok", watch="watch", alert="alert"),
               no_portfolio="No portfolio.json in the workspace.", kind="Type", days="in {n} days"),
    "zh": dict(title="美股简报", no_ai="AI 解读没有生成：{err}。下面的数据部分是完整的。",
               market="大盘", recap="上一交易日", premarket="今天", macro="宏观", sectors="板块（上一交易日）",
               movers_up="盘前领涨", movers_dn="盘前领跌", news="值得看的新闻", portfolio="持仓",
               equity="总资产", cash="现金", pl="浮动盈亏", top3="前三大占比", ticker="代码", weight="占比",
               cost="成本", price="现价", vs50="距50日线", status="状态", note="点评", alerts="需要留意", ideas="可以考虑",
               calendar="日程、公告和事件", earnings="财报", filings="公告", events="全球事件",
               fomc="下次 FOMC", odds="预测市场", data="数据日程", opps="研究候选", why="为什么", risk="风险",
               paper="模拟盘（agent 自己管理）", decisions="需要你决定的事", none="今天没有需要你决定的事。",
               dropped="有 {n} 条被事实核对拿掉了（引用了数据里没有的东西）。",
               foot="只读分析，不构成投资建议。", day="昨日", pre="盘前", level=dict(ok="正常", watch="留意", alert="警示"),
               no_portfolio="工作目录里没有 portfolio.json。", kind="类型", days="{n} 天后"),
}

CSS = """
:root{color-scheme:light;--page:#f9f9f9;--card:#fff;--fg:#191919;--mute:#666;--line:#e7e7e7;--axis:#c2c2c2;--pos:#257de0;--neg:#ec4647;
--up:#006c10;--dn:#c0302f;--good:#0aac23;--warn:#fbb315;--crit:#dc3c3d;--warnbg:#fff6e0;--link:#1b64be}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--page:#0b0b0b;--card:#191919;--fg:#efefef;--mute:#9c9c9c;--line:#303030;--axis:#474747;
--pos:#338ced;--neg:#eb6263;--up:#53c556;--dn:#ff7a73;--warnbg:#3a2e17;--link:#84b9f3}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--fg);font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1000px;margin:0 auto;padding:20px}h1{font-size:22px;margin:4px 0}h2{font-size:17px;margin:0 0 10px}h3{font-size:13px;color:var(--mute);font-weight:600;margin:16px 0 6px}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin:14px 0}
.lead{font-size:17px;font-weight:600;margin:8px 0}.mute{color:var(--mute)}.small{font-size:12.5px}.up{color:var(--up)}.dn{color:var(--dn)}
.tiles{display:flex;flex-wrap:wrap;gap:10px;margin:6px 0 12px}.tile{border:1px solid var(--line);border-radius:10px;padding:8px 12px;min-width:130px}
.tile b{display:block;font-size:20px;font-weight:600}table{width:100%;border-collapse:collapse;font-size:14px}
th,td{padding:6px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}th{color:var(--mute);font-weight:500;font-size:12.5px}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}.scroll{overflow-x:auto}
.bar{position:relative;height:14px;min-width:120px;border-left:0}.bar:before{content:"";position:absolute;left:50%;top:-2px;bottom:-2px;border-left:1px solid var(--axis)}
.bar i{position:absolute;top:0;height:14px}.bar i.p{left:50%;background:var(--pos);border-radius:0 4px 4px 0}.bar i.m{right:50%;background:var(--neg);border-radius:4px 0 0 4px}
.pill{display:inline-flex;align-items:center;gap:5px;border:1px solid var(--line);border-radius:999px;padding:0 8px;font-size:12px;white-space:nowrap}
.pill:before{content:"";width:8px;height:8px;border-radius:50%;background:var(--good)}.pill.watch:before{background:var(--warn);border-radius:1px;transform:rotate(45deg)}
.pill.alert:before{background:var(--crit);border-radius:1px}.tag{border:1px solid var(--line);border-radius:6px;padding:1px 7px;font-size:12px;white-space:nowrap}
ul{margin:6px 0;padding-left:20px}li{margin:4px 0}a{color:var(--link)}.banner{background:var(--warnbg)}.cols{display:grid;grid-template-columns:1fr 1fr;gap:18px}
@media (max-width:720px){.cols{grid-template-columns:1fr}}footer{color:var(--mute);font-size:12px;text-align:center;margin:18px 0}
"""


def _sign(x, d=1):
    if x is None:
        return '<span class="mute">-</span>'
    return f'<span class="{"up" if x > 0 else "dn" if x < 0 else "mute"}">{x:+.{d}f}%</span>'


def _bar(x, scale, label=""):
    if x is None:
        return '<div class="bar"></div>'
    w = min(abs(x) / scale, 1) * 50
    return f'<div class="bar" title="{E(label)} {x:+.2f}%"><i class="{"p" if x >= 0 else "m"}" style="width:{w:.1f}%"></i></div>'


def _moves(r, t):
    """'day +0.4% · pre -0.6%', leaving out whichever the data does not have."""
    bits = [f'{t[k]} {_sign(r.get(k))}' for k in ("day", "pre") if r.get(k) is not None]
    return " · ".join(bits) or "-"


def _ul(items):
    return "<ul>" + "".join(f"<li>{E(str(x))}</li>" for x in items) + "</ul>" if items else ""


def _news(picks, pool):
    idx = {n.get("id"): n for n in pool or []}
    rows = []
    for p in picks or []:
        n = idx.get(p.get("id"))
        if n:
            url = n.get("url") if str(n.get("url") or "").startswith(("http://", "https://")) else None
            head = f'<a href="{E(url)}" rel="noopener noreferrer">{E(n.get("headline", ""))}</a>' if url else E(n.get("headline", ""))
            rows.append(f'<li>{head} <span class="mute small">{E(str(n.get("source") or ""))} {E(str(n.get("time") or ""))}</span>'
                        f'<div class="small">{E(p.get("why", ""))}</div></li>')
    return "<ul>" + "".join(rows) + "</ul>" if rows else ""


def to_html(analysis: dict | None, data: dict, view: dict | None, *, now, lang: str = "en", meta: dict | None = None,
            banner: str = "", paper_text: str = "") -> str:
    """analysis: the model's JSON (or None). data: collect.structured(). view: the portfolio view (or None)."""
    t = L.get(lang, L["en"])
    ai, meta = analysis or {}, meta or {}
    m_ai, h_ai, mk = ai.get("market") or {}, ai.get("holdings") or {}, data.get("market") or {}
    parts = [f'<h1>{E(t["title"])} <span class="mute small">{now:%Y-%m-%d %H:%M}</span></h1>']
    if banner:
        parts.append(f'<section class="banner">{E(banner)}</section>')
    if not analysis:
        parts.append(f'<section class="banner">{E(t["no_ai"].format(err=meta.get("error") or "-"))}</section>')
    elif ai.get("headline"):
        parts.append(f'<p class="lead">{E(ai["headline"])}</p>')

    # ---- market
    tiles = "".join(f'<div class="tile"><span class="mute small">{E(str(r.get("label") or r.get("t")))}</span><b>{E(str(r.get("last")))}</b>'
                    f'<span class="small">{_moves(r, t)}</span></div>' for r in mk.get("index") or [])
    sectors = sorted(mk.get("sectors") or [], key=lambda r: -(r.get("day") or 0))
    scale = max([abs(r.get("day") or 0) for r in sectors] + [1])
    sec_rows = "".join(f'<tr><td>{E(str(r.get("label") or r.get("t")))} <span class="mute small">{E(str(r.get("t") or ""))}</span></td>'
                       f'<td style="width:45%">{_bar(r.get("day"), scale, str(r.get("t")))}</td><td class="n">{_sign(r.get("day"))}</td>'
                       f'<td class="n">{_sign(r.get("pre"))}</td></tr>' for r in sectors)

    def movers(rows):
        sc = max([abs(x.get("pre") or 0) for x in rows] + [1])
        return "".join(f'<tr><td><b>{E(str(x.get("t")))}</b></td><td style="width:45%">{_bar(x.get("pre"), sc, str(x.get("t")))}</td>'
                       f'<td class="n">{_sign(x.get("pre"))}</td>'
                       + (f'<td class="n small">{t["day"]} {_sign(x.get("day"))}</td>' if x.get("day") is not None else "") + "</tr>" for x in rows)
    market = [f'<h2>{E(t["market"])}</h2>', f'<div class="tiles">{tiles}</div>' if tiles else ""]
    for key in ("recap", "premarket", "macro"):
        if m_ai.get(key):
            market.append(f'<h3>{E(t[key])}</h3><p>{E(m_ai[key])}</p>')
    if sec_rows:
        market.append(f'<h3>{E(t["sectors"])}</h3><div class="scroll"><table>{sec_rows}</table></div>')
    up, dn = mk.get("gainers") or [], mk.get("losers") or []
    if up or dn:
        market.append(f'<div class="cols"><div><h3>{E(t["movers_up"])}</h3><table>{movers(up)}</table></div>'
                      f'<div><h3>{E(t["movers_dn"])}</h3><table>{movers(dn)}</table></div></div>')
    picked = _news(m_ai.get("news"), mk.get("news"))
    if picked:
        market.append(f'<h3>{E(t["news"])}</h3>{picked}')
    parts.append("<section>" + "".join(market) + "</section>")

    # ---- portfolio
    port = [f'<h2>{E(t["portfolio"])}</h2>']
    if view:
        notes = {i.get("code"): i for i in h_ai.get("items") or []}
        pl = view["unrealised_pl"]
        port.append('<div class="tiles">' + "".join(f'<div class="tile"><span class="mute small">{E(k)}</span><b>{v}</b></div>' for k, v in (
            (t["equity"], f"${view['equity']:,.0f}"), (t["cash"], f"{view['cash_pct']:.1%}"),
            (t["pl"], f"-${-pl:,.0f}" if pl < 0 else f"${pl:,.0f}"), (t["top3"], f"{view['top3_weight']:.0%}"))) + "</div>")
        if h_ai.get("summary"):
            port.append(f"<p>{E(h_ai['summary'])}</p>")
        rows = ""
        for p in view["positions"]:
            n = notes.get(p["ticker"], {})
            lvl = n.get("level") if n.get("level") in ("ok", "watch", "alert") else None
            pill = f'<span class="pill {lvl}">{E(t["level"][lvl])}</span>' if lvl else ""
            rows += (f'<tr><td><b>{E(p["ticker"])}</b></td><td class="n">{p["weight"]:.1%}</td><td class="n">{p["cost"]:.2f}</td>'
                     f'<td class="n">{p["price"]:.2f}</td><td class="n">{_sign(p["pl_pct"] * 100 if p["pl_pct"] is not None else None)}</td>'
                     f'<td class="n">{_sign(p["vs_ma50"] * 100 if p.get("vs_ma50") is not None else None)}</td><td>{pill}</td>'
                     f'<td>{E(str(n.get("note", "")))}</td></tr>')
        port.append(f'<div class="scroll"><table><tr><th>{E(t["ticker"])}</th><th class="n">{E(t["weight"])}</th><th class="n">{E(t["cost"])}</th>'
                    f'<th class="n">{E(t["price"])}</th><th class="n">P/L</th><th class="n">{E(t["vs50"])}</th><th>{E(t["status"])}</th>'
                    f'<th>{E(t["note"])}</th></tr>{rows}</table></div>')
        for key, items in ((t["alerts"], h_ai.get("alerts")), (t["ideas"], h_ai.get("suggestions"))):
            if items:
                port.append(f"<h3>{E(key)}</h3>{_ul(items)}")
        picked = _news(h_ai.get("news"), data.get("news"))
        if picked:
            port.append(f'<h3>{E(t["news"])}</h3>{picked}')
    else:
        port.append(f'<p class="mute">{E(t["no_portfolio"])}</p>')
    parts.append("<section>" + "".join(port) + "</section>")

    # ---- calendar, filings, events
    cal = [f'<h2>{E(t["calendar"])}</h2>']
    odds = data.get("odds") or {}
    rows = ""
    if odds.get("fomc"):
        rows += f'<tr><td>{E(t["fomc"])}</td><td>{E(str(odds["fomc"].get("date")))} ({E(t["days"].format(n=odds["fomc"].get("days")))})</td></tr>'
    for topic in odds.get("polymarket") or []:
        for ev in topic.get("events") or []:
            probs = " · ".join(f'{E(str(m.get("label")))} <b>{(m.get("prob") or 0):.0%}</b>' for m in (ev.get("markets") or [])[:4])
            rows += f'<tr><td>{E(t["odds"])}</td><td><span class="small">{E(str(ev.get("title")))}</span><br>{probs}</td></tr>'
    if odds.get("calendar"):
        rows += f'<tr><td>{E(t["data"])}</td><td class="small">' + " · ".join(f'{E(str(c.get("date", ""))[5:])} {E(str(c.get("name")))}' for c in odds["calendar"]) + "</td></tr>"
    if rows:
        cal.append(f'<div class="scroll"><table>{rows}</table></div>')
    for key in ("earnings", "filings", "events"):
        if ai.get(key):
            cal.append(f'<h3>{E(t[key])}</h3><p>{E(str(ai[key]))}</p>')
    held = {p["ticker"] for p in (view or {}).get("positions", [])}
    f_rows = "".join(f'<tr><td class="n">{E(str(f.get("date", ""))[5:])}</td><td><b>{E(str(f.get("ticker")))}</b></td><td>{E(str(f.get("form")))}</td>'
                     f'<td class="small">{E(str(f.get("what", "")))}</td></tr>' for f in (data.get("sec") or {}).get("filings") or [] if f.get("ticker") in held)
    if f_rows:
        cal.append(f'<div class="scroll"><table>{f_rows}</table></div>')
    hot = [e for e in data.get("events") or [] if not e.get("error") and (e.get("ratio_today") or 0) >= 1.5]
    if hot:
        cal.append('<div class="scroll"><table>' + "".join(
            f'<tr><td>{E(str(e.get("topic")))}</td><td class="n">{(e.get("ratio_today") or 0):.1f}x</td><td class="small">{E(str(e.get("impact", "")))}</td></tr>'
            for e in hot) + "</table></div>")
    if len(cal) > 1:
        parts.append("<section>" + "".join(cal) + "</section>")

    # ---- candidates, paper, decisions
    if ai.get("opportunities"):
        rows = "".join(f'<tr><td><b>{E(str(o.get("code")))}</b></td><td><span class="tag">{E(str(o.get("type", "")))}</span></td>'
                       f'<td>{E(str(o.get("why", "")))}</td><td class="mute">{E(str(o.get("risk", "")))}</td></tr>' for o in ai["opportunities"])
        parts.append(f'<section><h2>{E(t["opps"])}</h2><div class="scroll"><table><tr><th>{E(t["ticker"])}</th><th>{E(t["kind"])}</th>'
                     f'<th>{E(t["why"])}</th><th>{E(t["risk"])}</th></tr>{rows}</table></div></section>')
    if ai.get("paper") or paper_text:
        parts.append(f'<section><h2>{E(t["paper"])}</h2><p>{E(str(ai.get("paper") or ""))}</p>'
                     + (f'<details><summary class="mute small">journal</summary><pre class="small" style="white-space:pre-wrap">{E(paper_text)}</pre></details>' if paper_text else "")
                     + "</section>")
    decisions = ai.get("decisions") or []
    parts.append(f'<section><h2>{E(t["decisions"])}</h2>' + (_ul(decisions) if decisions else f'<p class="mute">{E(t["none"])}</p>') + "</section>")
    dropped = meta.get("dropped") or []
    foot = [E(t["foot"])]
    if dropped:
        foot.append(E(t["dropped"].format(n=len(dropped))))
    if meta.get("backend"):
        foot.append(E(f"{meta.get('backend')} {meta.get('model') or ''} {meta.get('seconds', '')}s".strip()))
    parts.append("<footer>" + " · ".join(foot) + "</footer>")
    return (f'<!doctype html><html lang="{E(lang)}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{E(t["title"])} {now:%m-%d}</title><style>{CSS}</style></head><body><main>{"".join(parts)}</main></body></html>')
