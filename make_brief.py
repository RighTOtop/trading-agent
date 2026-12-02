"""
自动简报：拉数据（daily_brief.py）→ claude -p 写解读（JSON）→ 生成带图表的 HTML → 通知。
输出：briefs\brief_YYYYMMDD_HHMM.html，以及 brief_latest.html（总是最新一份）
运行：
  python make_brief.py               完整流程
  python make_brief.py --skip-data   不重新拉数据，用现有 report_*.txt
  python make_brief.py --no-claude   不调 Claude，只测排版
  python make_brief.py --notify      完成后弹 Windows 通知（点击打开简报）
只读：不下单，不对外发送任何东西。
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
import time

from config import HOLDINGS

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
CLAUDE = os.path.join(os.path.expanduser("~"), ".local", "bin", "claude.exe")
CLAUDE_MODEL = "sonnet"
NOW = dt.datetime.now()
STAMP = f"{NOW:%Y%m%d_%H%M}"
REPORTS = [("大盘与盘前", "report_market.txt"), ("持仓体检", "report_real.txt"), ("关键价位", "report_levels.txt"),
           ("宏观与财报", "report_macro.txt"), ("联储概率与数据日程", "report_odds.txt"),
           ("持仓新闻", "report_news.txt"), ("SEC 公告", "report_sec.txt"), ("分析师评级", "report_analyst.txt"),
           ("市场扫描", "report_scan.txt"), ("全球事件", "report_events.txt"), ("价值扫描", "report_value.txt"),
           ("模拟盘日志", os.path.join("agent", "report_paper.txt"))]


def read(path, default=""):
    if path == "report_value.txt" and os.path.exists(path) and \
            dt.date.fromtimestamp(os.path.getmtime(path)) != dt.date.today():
        return "（价值扫描每周一更新，今天没有新结果）"
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return default


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


# 止盈提醒：代码 -> (浮盈阈值, 动作)。只提醒，真实账户不下单。
# 可选第 3 项 = 计算浮盈用的成本（不填用 moomoo 摊薄成本）。例：{"US.AAPL": (0.05, "浮盈 5% 减半仓")}
TAKE_PROFIT = {}


def holding_rules():
    """holding_rules.md：用户对每只持仓做过的决定（私人文件，不进 Git）"""
    return read("holding_rules.md") or "（没有 holding_rules.md）"


# ---------- Claude ----------
PROMPT = """你是用户的美股简报分析师。现在是墨尔本时间 {now}，美股即将开盘（墨尔本约 00:30 开盘）。
下面是今天的原始数据。写一份中文简报的解读部分。

要求：
- 简洁、强逻辑、一针见血，不鼓励不废话。每句话要有数据或新闻支撑（引用新闻用它的 id，如 M7、GOOG3）。
- 真实账户只读：你只做分析和提示，不替他下单。建议写成"可以考虑…/需要留意…"，不要写成指令。
- 尊重用户对每只持仓已经做过的决定（见"持仓规则"），不要反复劝他推翻；只在逻辑破了或触发他定的条件时提醒。
- 止盈线由程序判断并单独列在"需要你决定的事"，你的 decisions 里不要再写；持仓点评里只在程序判定已触发时才说"已触发"。
- 数据里的 ★ 是用户真实账户的持仓标记，不是数据错误。
- 持仓规则里用户已经做过的决定不要放进 decisions 让他"确认是否维持"，只有出现新的事实需要他决定时才提。
- 模拟盘由 agent 自主管理：规则调整只在 paper 里汇报，不放进 decisions。
- 机会：从"盘前领涨/领跌""昨日放量异动""市场扫描"里挑 2–4 个最值得关注的，说清楚为什么、风险是什么。只是研究候选，不是买入建议。
- 周一有"价值扫描"（巴菲特式低估值、高股息、低关注）：额外挑 1–3 只放进 opportunities，type 写"价值"，说清楚便宜在哪、为什么可能便宜（价值陷阱风险）。
- 只输出下面这个 JSON，前后不要任何文字或代码块标记。

{{
  "headline": "一句话：今天最重要的事",
  "market": {{
    "recap": "昨夜美股复盘：指数、板块、驱动因素，2–4 句",
    "premarket": "今晚盘前展望：期货/盘前走势、要盯的事件，2–3 句",
    "macro": "宏观一句话（利率、通胀、VIX；加上 Polymarket 联储概率和本周要发布的 CPI/非农等数据）",
    "news": [{{"id": "M7", "why": "一句话：这条新闻对市场或他的持仓意味着什么"}}]
  }},
  "holdings": {{
    "summary": "真实账户整体：表现、原因，2–3 句",
    "items": [{{"code": "GOOG", "level": "ok|watch|alert", "note": "表现 + 原因 + 跟他的规则对照，1–2 句"}}],
    "news": [{{"id": "GOOG3", "why": "一句话"}}],
    "alerts": ["需要留意的风险提示"],
    "suggestions": ["可以考虑的操作或观察点"]
  }},
  "opportunities": [{{"code": "LMT", "type": "盘前领涨|盘前领跌|放量异动|强势|回踩|价值", "why": "一句话", "risk": "一句话"}}],
  "events": "全球事件：report_events 里升温的主题、跟价格是否对得上、可能受影响的板块/标的（含做空或买看跌的思路，注明只是研究），1–2 句；全部正常就写 null",
  "filings": "SEC 公告：持仓（★）的 8-K 重要事项（⚠️）和内部人买卖，有信息量的 1–2 句；没有就写 null",
  "earnings": "未来两周财报要点，一句话（✔ 是官方确认日期，其余是估算）",
  "paper": "模拟盘：做了什么、结果怎样、学到什么，1–2 句",
  "decisions": ["需要用户决定的事，没有就给空数组"]
}}
market.news 选 3–6 条，holdings.news 选 2–5 条，holdings.items 覆盖每只真实持仓（赠股除外）。

==== 持仓规则（用户的决定）====
{rules}

==== 原始数据 ====
{data}
"""


def call_claude(prompt):
    """输出的 JSON 偶尔格式坏（11/18 多了一个右括号），坏了就重试一次"""
    res, meta = _call_claude_once(prompt)
    if res is None:
        res, meta2 = _call_claude_once(prompt + "\n\n（注意：只输出一个合法 JSON 对象，括号要配对。）")
        meta = dict(meta2, retried=True, first_error=meta.get("error"))
    return res, meta


def _call_claude_once(prompt):
    cmd = [CLAUDE, "-p", "--output-format", "json", "--tools", "", "--model", CLAUDE_MODEL,
           "--no-session-persistence", "--permission-prompts", "none"]
    t0 = time.time()
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=600, cwd=ROOT)
    os.makedirs("briefs", exist_ok=True)
    with open(os.path.join("briefs", f"claude_brief_{STAMP}.json"), "w", encoding="utf-8") as f:
        f.write(r.stdout or r.stderr)
    meta = dict(seconds=round(time.time() - t0, 1))
    try:
        env = json.loads(r.stdout)
        meta["cost_usd"] = env.get("total_cost_usd")
        text = (env.get("result") or "").strip()
        return json.loads(re.search(r"\{.*\}", text, re.S).group(0)), meta
    except (json.JSONDecodeError, AttributeError) as e:
        return None, dict(meta, error=f"{e}: {(r.stderr or r.stdout)[-300:]}")


# ---------- HTML ----------
E = html.escape


def sign(x, d=1, unit="%"):
    if x is None:
        return '<span class="mute">—</span>'
    cls = "up" if x > 0 else ("dn" if x < 0 else "mute")
    return f'<span class="{cls}">{x:+.{d}f}{unit}</span>'


def bar(x, scale):
    """居中的正负条形：x 为百分比，scale 为满格对应的绝对值"""
    if x is None:
        return '<div class="bar"></div>'
    w = min(abs(x) / scale, 1) * 50
    side = f"left:50%;width:{w:.1f}%" if x >= 0 else f"left:{50 - w:.1f}%;width:{w:.1f}%"
    return f'<div class="bar"><i class="{"up" if x >= 0 else "dn"}" style="{side}"></i></div>'


def news_list(picks, pool):
    idx = {n["id"]: n for n in pool}
    out = []
    for p in picks or []:
        n = idx.get(p.get("id"))
        if not n:
            continue
        link = f'<a href="{E(n["url"] or "#")}" target="_blank">{E(n["headline"])}</a>'
        out.append(f'<li>{link} <span class="mute">{E(n.get("source") or "")} · {E(n.get("time") or "")}</span>'
                   f'<div class="why">{E(p.get("why", ""))}</div></li>')
    return "<ul class='news'>" + "".join(out) + "</ul>" if out else ""


def earnings_rows():
    rows = []
    for line in read("report_macro.txt").splitlines():
        m = re.match(r"\s*(★)?(✔)?\s*(\d{4}-\d{2}-\d{2})（(\d+) 天后）(\S+)\s*(盘前|盘后|盘中)?\s*(?:预期EPS\s*([-\d.]+))?(.*)$", line)
        if m:
            mine, ok, date, days, t, when, eps, note = m.groups()
            rows.append(f'<tr class="{"mine" if mine else ""}"><td>{date[5:]}{" ✔" if ok else ""}</td><td>{days} 天</td>'
                        f'<td><b>{E(t)}</b>{" ★" if mine else ""}</td><td>{when or "—"}</td><td>{E(eps or "—")}</td>'
                        f'<td class="small mute">{E(note.strip())}</td></tr>')
    return "".join(rows)


def event_rows():
    """report_events.json（event_watch.py）：每类事件的热度倍数 + 升温时的标题"""
    ev = read_json("report_events.json", [])
    if not ev:
        return "<p class='mute small'>（没有事件数据：event_watch.py 未运行或失败）</p>"
    out = []
    for r in ev:
        if r.get("error"):
            out.append(f"<tr><td>{E(r['topic'])}</td><td colspan='3' class='mute small'>❌ {E(r['error'][:80])}</td></tr>")
            continue
        ry, rt = r.get("ratio_yesterday") or 0, r.get("ratio_today") or 0
        hs = "".join(f'<div class="small"><a href="{E(h.get("url") or "#")}" target="_blank">{E(h["title"])}</a>'
                     f' <span class="mute">{E(h.get("domain") or "")}</span></div>' for h in r.get("headlines", [])[:3])
        out.append(f"<tr><td>{E(r['topic'])}</td><td>{E(r.get('level', ''))}</td><td class='small'>昨 {ry:.1f}× · 今 {rt:.1f}×</td>"
                   f"<td class='small'>{E(r.get('impact', ''))}{hs}</td></tr>")
    return "<div class='scroll'><table>" + "".join(out) + "</table></div>"


def odds_rows():
    """report_odds.json（macro_odds.py）：Polymarket 概率 + 经济数据日程"""
    js = read_json("report_odds.json", {}) or {}
    out = []
    if js.get("fomc"):
        out.append(f"<tr><td>下次 FOMC</td><td colspan='2'>{E(js['fomc']['date'])}（{js['fomc']['days']} 天后）</td></tr>")
    for t in js.get("polymarket", []):
        for e in t.get("events", []):
            mk = " · ".join(f"{E(m['label'])} <b>{m['prob']:.0%}</b>" for m in e["markets"][:4])
            out.append(f"<tr><td>{E(t['topic'])}</td><td class='small'>{E(e['title'])}<br><span class='mute'>截止 {E(e['end'])}"
                       f" · 量 ${e['volume']:,.0f}</span></td><td class='small'>{mk}</td></tr>")
    cal = " · ".join(f"{E(c['date'][5:])} {E(c['name'])}" for c in js.get("calendar", []))
    if cal:
        out.append(f"<tr><td>数据日程</td><td colspan='2' class='small'>{cal}</td></tr>")
    return "<div class='scroll'><table>" + "".join(out) + "</table></div>" if out else \
        "<p class='mute small'>（没有概率数据：macro_odds.py 未运行或失败）</p>"


def sec_filing_rows():
    """report_sec.json（sec_filings.py）：只列真实持仓的 8-K/重要公告 + 内部人买卖"""
    js = read_json("report_sec.json", {}) or {}
    if js.get("error"):
        return f"<p class='mute small'>{E(js['error'])}</p>"
    hold = set(HOLDINGS)
    rows = [f"<tr><td>{E(f['date'][5:])}</td><td><b>{E(f['ticker'])}</b></td><td>{'⚠️ ' if f.get('alert') else ''}"
            f"<a href='{E(f.get('url') or '#')}' target='_blank'>{E(f['form'])}</a></td><td class='small'>{E(f['what'])}</td></tr>"
            for f in js.get("filings", []) if f["ticker"] in hold]
    for t, v in (js.get("insider") or {}).items():
        if t in hold:
            rows.append(f"<tr><td></td><td><b>{E(t)}</b></td><td>内部人</td><td class='small'>"
                        f"{'🟢 ' if v['buy_usd'] else ''}买 ${v['buy_usd']:,.0f} · 卖 ${v['sell_usd']:,.0f}</td></tr>")
    return "<table>" + "".join(rows) + "</table>" if rows else \
        f"<p class='mute small'>最近 {js.get('days', 7)} 天持仓没有新的 SEC 公告。</p>"


def macro_chips():
    chips = []
    for line in read("report_macro.txt").splitlines():
        m = re.match(r"- (.+?)：([\d.]+%?)（(.+?)）", line)
        if m:
            chips.append(f'<div class="chip"><span class="mute">{E(m.group(1))}</span><b>{E(m.group(2))}</b>'
                         f'<span class="mute small">{E(m.group(3).split("，")[0])}</span></div>')
    return "".join(chips)


def scan_rows():
    rows, sec = [], ""
    for line in read("report_scan.txt").splitlines():
        if line.startswith("▶"):
            sec = "强势" if "强势" in line else "回踩"
        m = re.match(r"- (\S+)\s+现价 ([\d.]+) \| 近3月 (\S+)（.*?近6月 (\S+) \| 距高点 (\S+) \| 距50日线 (\S+) \|.*?(?:\| (.*))?$", line)
        if m and sec:
            t, px, r3, r6, hi, d50, tags = m.groups()
            rows.append(f"<tr><td>{sec}</td><td><b>{E(t)}</b></td><td>{px}</td><td>{r3}</td><td>{r6}</td>"
                        f"<td>{hi}</td><td>{d50}</td><td class='small'>{E(tags or '')}</td></tr>")
    return "".join(rows)


def render(ai, mk, real, hnews, meta):
    ai = ai or {}
    m_ai, h_ai = ai.get("market") or {}, ai.get("holdings") or {}
    notes = {i.get("code", "").replace("US.", ""): i for i in h_ai.get("items") or []}

    idx_cards = "".join(
        f'<div class="card"><div class="mute small">{E(r["label"])} {E(r["t"])}</div><div class="big">{r["last"]}</div>'
        f'<div class="small">昨日 {sign(r["day"])} · 盘后 {sign(r["after"])} · 盘前 {sign(r["pre"])}</div></div>'
        for r in mk.get("index", []))
    sectors = sorted(mk.get("sectors", []), key=lambda r: -(r["day"] or 0))
    sec_scale = max([abs(r["day"] or 0) for r in sectors] + [1])
    sec_rows = "".join(f'<tr><td>{E(r["label"])} <span class="mute small">{r["t"]}</span></td>'
                       f'<td class="w50">{bar(r["day"], sec_scale)}</td><td>{sign(r["day"])}</td>'
                       f'<td>{sign(r["pre"])}</td></tr>' for r in sectors)

    def movers(lst, key):
        sc = max([abs(x[key] or 0) for x in lst] + [1])
        def extra(x):
            if key == "day":
                return f'<td class="small">量比 {x.get("vol_ratio")}</td><td class="small">盘前 {sign(x.get("pre"))}</td>'
            return (f'<td class="small">昨日 {sign(x["day"])}</td>'
                    f'<td class="small mute">${(x.get("pre_turnover") or 0) / 1e6:.0f}M</td>')
        return "".join(f'<tr><td><b>{E(x["t"])}</b></td><td class="w50">{bar(x[key], sc)}</td><td>{sign(x[key])}</td>'
                       + extra(x) + '</tr>' for x in lst)

    # 真实持仓（赠股不显示）
    pos = [p for p in (real or {}).get("positions", []) if p["cost"] > 0]
    pl_scale = max([abs(p["pl"] * 100) for p in pos] + [1])
    hq = mk.get("holdings", {})
    hold_rows = ""
    for p in sorted(pos, key=lambda p: -p["weight"]):
        t = p["code"].replace("US.", "")
        q = hq.get(t) or {}
        n = notes.get(t, {})
        lvl = n.get("level", "")
        hold_rows += (f'<tr class="lv-{E(lvl)}"><td><b>{E(t)}</b></td>'
                      f'<td><div class="wbar"><i style="width:{min(p["weight"] / 0.35, 1) * 100:.0f}%"></i></div>'
                      f'<span class="small">{p["weight"]:.1%}</span></td>'
                      f'<td>{p["cost"]:.2f}</td><td>{p["price"]:.2f}</td>'
                      f'<td>{sign(q.get("day"))}</td><td>{sign(q.get("pre"))}</td>'
                      f'<td class="w30">{bar(p["pl"] * 100, pl_scale)}</td><td>{sign(p["pl"] * 100)}</td>'
                      f'<td class="small">{E("、".join(p["flags"]) or "—")}</td></tr>'
                      + (f'<tr class="note"><td></td><td colspan="8">{E(n.get("note", ""))}</td></tr>' if n.get("note") else ""))
    total, cash = (real or {}).get("total", 0), (real or {}).get("cash", 0)
    pl_sum = sum(p["pl_val"] for p in pos)

    def ul(items, cls=""):
        return "<ul class='%s'>" % cls + "".join(f"<li>{E(str(x))}</li>" for x in items or []) + "</ul>" if items else ""

    opps = "".join(f'<tr><td><b>{E(o.get("code", ""))}</b></td><td><span class="tag">{E(o.get("type", ""))}</span></td>'
                   f'<td>{E(o.get("why", ""))}</td><td class="mute">{E(o.get("risk", ""))}</td></tr>'
                   for o in ai.get("opportunities") or [])
    decisions = list(ai.get("decisions") or [])
    for p in pos:   #用户的止盈线（2026-10-26）：程序直接判断，不靠 Claude
        if p["code"] in TAKE_PROFIT:
            th, plan, *base = TAKE_PROFIT[p["code"]]
            cost = base[0] if base else p["cost"]
            t, line, pl = p["code"].split(".")[-1], cost * (1 + th), p["price"] / cost - 1
            if pl >= th:
                decisions.insert(0, f"🔔 已触发：{t} 浮盈 {pl:.1%}（成本 {cost:.2f}，现价 {p['price']:.2f}），到了你定的 {th:.0%} 线，"
                                    f"可以考虑{plan}，单由你自己下。")
            else:
                decisions.append(f"{t} 止盈线：浮盈 {th:.0%}（{line:.2f}）时{plan}；现在 {pl:+.2%}（{p['price']:.2f}），"
                                 f"还差 ${line - p['price']:.2f}（{line / p['price'] - 1:.2%}），未触发。")
    warn = (f'<div class="warn">⚠️ AI 解读没有生成：{E(str(meta.get("error", "未调用 Claude")))}。下面只有数据部分。</div>'
            if not ai else "")

    return TEMPLATE.format(
        title=f"美股简报 {NOW:%m-%d}", date=f"{NOW:%Y-%m-%d %H:%M}", warn=warn,
        headline=E(ai.get("headline", "")),
        recap=E(m_ai.get("recap", "")), premarket=E(m_ai.get("premarket", "")), macro_ai=E(m_ai.get("macro", "")),
        idx_cards=idx_cards, macro=macro_chips(), sec_rows=sec_rows, odds_rows=odds_rows(),
        filings_ai=E(ai.get("filings") or ""), filing_rows=sec_filing_rows(),
        mnews=news_list(m_ai.get("news"), mk.get("news", [])),
        total=f"{total:,.0f}", cash=f"{cash:,.0f}", cash_pct=f"{cash / total:.1%}" if total else "—",
        pl_sum=sign(pl_sum, 0, ""), top2=f"{(real or {}).get('top2', 0):.1%}",
        h_summary=E(h_ai.get("summary", "")), hold_rows=hold_rows,
        hnews=news_list(h_ai.get("news"), hnews or []),
        alerts=ul(h_ai.get("alerts"), "alert"), suggestions=ul(h_ai.get("suggestions")),
        earnings_ai=E(ai.get("earnings", "")), earn_rows=earnings_rows(),
        events_ai=E(ai.get("events") or "（无升温事件或未生成解读）"), events_rows=event_rows(),
        opps=opps, gainers=movers(mk.get("gainers", []), "pre"), losers=movers(mk.get("losers", []), "pre"),
        day_movers=movers(mk.get("day_movers", []), "day"), scan_rows=scan_rows(),
        paper_ai=E(ai.get("paper", "")), paper_raw=E(read(os.path.join("agent", "report_paper.txt"), "（还没有模拟盘日志）")),
        decisions=ul(decisions, "decide") if decisions else "<p class='mute'>今天没有需要你决定的事。</p>",
        footer=f"数据：moomoo OpenD、Finnhub、FRED、Alpha Vantage、SEC EDGAR、Polymarket、GDELT · 解读：Claude（{meta.get('seconds', '—')} 秒）"
               f" · 只读分析，不构成投资建议")


TEMPLATE = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>
:root{{--bg:#f6f7f9;--card:#fff;--fg:#1d2330;--mute:#7a8394;--line:#e6e8ec;--up:#14a05a;--dn:#e0443e;--acc:#3867d6;--warnbg:#fff5e6}}
@media (prefers-color-scheme:dark){{:root{{--bg:#12151b;--card:#1b2029;--fg:#e6e9ef;--mute:#8b94a5;--line:#2a313d;--up:#2ecc71;--dn:#ff6b6b;--acc:#6c8cff;--warnbg:#3a2e17}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}}
main{{max-width:1000px;margin:0 auto;padding:16px}}h1{{font-size:22px;margin:8px 0 2px}}h2{{font-size:18px;margin:0 0 10px;padding-left:8px;border-left:4px solid var(--acc)}}
h3{{font-size:15px;margin:14px 0 6px}}section{{background:var(--card);border-radius:12px;padding:16px;margin:14px 0;box-shadow:0 1px 2px rgba(0,0,0,.06)}}
.headline{{font-size:17px;font-weight:600;margin:6px 0 0}}.mute{{color:var(--mute)}}.small{{font-size:12.5px}}.up{{color:var(--up)}}.dn{{color:var(--dn)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px}}.card{{border:1px solid var(--line);border-radius:10px;padding:10px}}
.big{{font-size:20px;font-weight:600}}.chips{{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}}
.chip{{border:1px solid var(--line);border-radius:8px;padding:4px 10px;display:flex;gap:6px;align-items:baseline}}
table{{width:100%;border-collapse:collapse;font-size:14px}}td,th{{padding:6px 6px;border-bottom:1px solid var(--line);text-align:left;vertical-align:middle}}
th{{color:var(--mute);font-weight:500;font-size:12.5px}}.w50{{width:38%}}.w30{{width:18%}}
.bar{{position:relative;height:10px;background:var(--line);border-radius:5px;overflow:hidden}}.bar i{{position:absolute;top:0;bottom:0;border-radius:5px}}
.bar i.up{{background:var(--up)}}.bar i.dn{{background:var(--dn)}}.wbar{{height:6px;background:var(--line);border-radius:3px;width:70px;display:inline-block;margin-right:6px}}
.wbar i{{display:block;height:6px;background:var(--acc);border-radius:3px}}tr.note td{{border-bottom:1px solid var(--line);color:var(--mute);font-size:13px;padding-top:0}}
tr.lv-alert td:first-child{{box-shadow:inset 3px 0 var(--dn)}}tr.lv-watch td:first-child{{box-shadow:inset 3px 0 #f0a020}}tr.mine{{font-weight:600}}
ul.news{{padding-left:18px}}ul.news li{{margin:6px 0}}.why{{color:var(--mute);font-size:13.5px}}a{{color:var(--acc);text-decoration:none}}
ul.alert li::marker{{content:"⚠️ "}}ul.decide li{{font-weight:600;margin:4px 0}}.tag{{background:var(--line);border-radius:6px;padding:1px 6px;font-size:12px;white-space:nowrap}}
.two{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}@media (max-width:720px){{.two{{grid-template-columns:1fr}}.hide-s{{display:none}}}}
.scroll{{overflow-x:auto}}pre{{white-space:pre-wrap;font-size:12.5px;background:var(--bg);padding:10px;border-radius:8px}}
.warn{{background:var(--warnbg);padding:10px;border-radius:8px;margin:10px 0}}footer{{color:var(--mute);font-size:12px;text-align:center;margin:20px 0}}
</style></head><body><main>
<h1>{title}</h1><div class="mute small">墨尔本时间 {date}</div><div class="headline">{headline}</div>{warn}

<section><h2>① 今日市场</h2>
<p><b>昨夜复盘：</b>{recap}</p><p><b>盘前展望：</b>{premarket}</p>
<div class="grid">{idx_cards}</div>
<div class="chips">{macro}</div><p class="mute">{macro_ai}</p>
<h3>联储概率与数据日程</h3>{odds_rows}
<h3>板块（昨日涨跌 · 盘前）</h3><table>{sec_rows}</table>
<h3>要闻</h3>{mnews}
<h3>全球事件预警</h3><p>{events_ai}</p>{events_rows}
</section>

<section><h2>② 我的真实持仓</h2>
<div class="chips"><div class="chip"><span class="mute">总资产</span><b>${total}</b></div>
<div class="chip"><span class="mute">现金</span><b>${cash}</b><span class="mute small">{cash_pct}</span></div>
<div class="chip"><span class="mute">浮动盈亏</span><b>{pl_sum}</b></div><div class="chip"><span class="mute">前两大</span><b>{top2}</b></div></div>
<p>{h_summary}</p>
<div class="scroll"><table><tr><th>代码</th><th>占比</th><th>成本</th><th>现价</th><th>昨日</th><th>盘前</th><th colspan="2">浮盈亏</th><th>提示</th></tr>{hold_rows}</table></div>
<div class="two"><div><h3>提醒</h3>{alerts}</div><div><h3>可以考虑</h3>{suggestions}</div></div>
<h3>持仓新闻</h3>{hnews}
<h3>SEC 公告（8-K · 内部人买卖）</h3><p class="mute">{filings_ai}</p>{filing_rows}
<h3>财报日程</h3><p class="mute">{earnings_ai}</p><table><tr><th>日期（✔官方）</th><th>距今</th><th>代码</th><th>时段</th><th>预期 EPS</th><th></th></tr>{earn_rows}</table>
</section>

<section><h2>③ 机会雷达</h2><p class="mute small">研究候选，不是买入建议。</p>
<table><tr><th>代码</th><th>类型</th><th>为什么</th><th>风险</th></tr>{opps}</table>
<div class="two"><div><h3>盘前领涨</h3><table>{gainers}</table></div><div><h3>盘前领跌</h3><table>{losers}</table></div></div>
<h3>昨日放量异动</h3><table>{day_movers}</table>
<h3>扫描榜</h3><div class="scroll"><table><tr><th>榜</th><th>代码</th><th>现价</th><th>3月</th><th>6月</th><th>距高点</th><th>距50日线</th><th>备注</th></tr>{scan_rows}</table></div>
</section>

<section><h2>④ 模拟盘日志</h2><p>{paper_ai}</p><details><summary class="mute">展开原始日志</summary><pre>{paper_raw}</pre></details></section>

<section><h2>⑤ 需要你决定的事</h2>{decisions}</section>
<footer>{footer}</footer></main></body></html>"""


def notify(path):
    """Windows 通知，点击打开简报；失败就直接打开文件"""
    uri = "file:///" + path.replace("\\", "/")
    ps = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml('<toast activationType="protocol" launch="{uri}" duration="long"><visual><binding template="ToastGeneric"><text>美股简报已生成</text><text>{NOW:%m-%d %H:%M} · 点击查看</text></binding></visual></toast>')
$id = '{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
    if r.returncode != 0:
        os.startfile(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-data", action="store_true")
    ap.add_argument("--no-claude", action="store_true")
    ap.add_argument("--notify", action="store_true")
    args = ap.parse_args()

    if not args.skip_data:
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        subprocess.run([sys.executable, "daily_brief.py"], env=env, cwd=ROOT, timeout=2400,
                       stdin=subprocess.DEVNULL)

    data = "\n\n".join(f"######## {name} ########\n{read(p, '（缺失）')}" for name, p in REPORTS)
    ai, meta = (None, {"error": "--no-claude 测试模式"}) if args.no_claude else \
        call_claude(PROMPT.format(now=f"{NOW:%Y-%m-%d %H:%M}", rules=holding_rules(), data=data))

    page = render(ai, read_json("report_market.json", {}), read_json("report_real.json", {}),
                  read_json("report_news.json", []), meta)
    os.makedirs("briefs", exist_ok=True)
    out = os.path.join(ROOT, "briefs", f"brief_{STAMP}.html")
    for p in (out, os.path.join(ROOT, "brief_latest.html")):
        with open(p, "w", encoding="utf-8") as f:
            f.write(page)
    with open(os.path.join("briefs", "make_brief.log"), "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(at=STAMP, ok=bool(ai), **meta), ensure_ascii=False) + "\n")
    print(f"{'✅' if ai else '⚠️'} {out}  {meta}")
    if args.notify:
        notify(os.path.join(ROOT, "brief_latest.html"))


if __name__ == "__main__":
    main()
