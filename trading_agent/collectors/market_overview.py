"""Market and pre-market: index and sector ETFs (last session, after hours, pre-market),
pre-market movers in the scan universe, and market headlines.

Needs OpenD signed in (quotes only). Output: report_market.txt and report_market.json (the brief's charts).
"""
import ast
import os
import json
import time
import datetime as dt
import urllib.request
import urllib.parse
import pandas as pd
from moomoo import OpenQuoteContext, RET_OK

INDEX = {"SPY": "标普500", "QQQ": "纳指100", "DIA": "道指", "IWM": "罗素2000", "SMH": "半导体",
         "TLT": "20年美债", "GLD": "黄金", "IBIT": "比特币"}
SECTORS = {"XLK": "科技", "XLC": "通信", "XLY": "可选消费", "XLF": "金融", "XLV": "医疗", "XLI": "工业",
           "XLE": "能源", "XLP": "必需消费", "XLU": "公用事业", "XLB": "材料", "ITA": "军工", "IGV": "软件"}
EXTRA = ["TSLA", "AMZN", "META", "NFLX", "INTC", "SMCI", "MARA", "RIOT", "IONQ", "RGTI", "OKLO", "HIMS", "UNH"]
NEWS_N = 25


def load_key(name):
    try:
        with open(".env", encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith(name + "="):
                    return line.split("=", 1)[1].strip()
    except FileNotFoundError:
        pass
    return None


def scan_universe():
    """复用 market_scan.py 里的股票池（只解析常量，不运行它）"""
    tree = ast.parse(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "market_scan.py"), encoding="utf-8").read())
    lists = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in ("ETFS", "STOCKS"):
            lists[n.targets[0].id] = ast.literal_eval(n.value)
    return lists.get("STOCKS", [])


def holdings():
    """The owner's tickers: portfolio.json in the workspace (the file the advisor reads), else the watchlist."""
    try:
        with open("portfolio.json", encoding="utf-8-sig") as f:
            return ["US." + p["ticker"] for p in json.load(f)["positions"]]
    except (FileNotFoundError, KeyError, json.JSONDecodeError):
        from trading_agent.settings import HOLDINGS
        return ["US." + t for t in HOLDINGS]


def num(x):
    try:
        x = float(x)
        return None if x != x else x
    except (TypeError, ValueError):
        return None


def pct(a, b):
    return None if not a or not b else (a / b - 1) * 100


hold = holdings()
stocks = list(dict.fromkeys(scan_universe() + EXTRA))
codes = list(dict.fromkeys([f"US.{t}" for t in list(INDEX) + list(SECTORS) + stocks] + hold))

q = OpenQuoteContext(host="127.0.0.1", port=11111)
frames = []
try:
    for i in range(0, len(codes), 200):
        ret, d = q.get_market_snapshot(codes[i:i + 200])
        if ret == RET_OK:
            frames.append(d)
        time.sleep(0.5)
finally:
    q.close()
snap = pd.concat(frames).set_index("code") if frames else pd.DataFrame()

quotes = {}
for code, r in snap.iterrows():
    last, prev = num(r.get("last_price")), num(r.get("prev_close_price"))
    quotes[code[3:]] = dict(
        name=r.get("name"), last=last, prev=prev, day=pct(last, prev),
        after=num(r.get("after_change_rate")), pre=num(r.get("pre_change_rate")),
        pre_price=num(r.get("pre_price")), pre_turnover=num(r.get("pre_turnover")),
        vol_ratio=num(r.get("volume_ratio")), hi52=num(r.get("highest52weeks_price")),
        turnover=num(r.get("turnover")), update=str(r.get("update_time"))[:16])


def pick(names):
    return [dict(t=t, label=lab, **quotes[t]) for t, lab in names.items() if t in quotes]


index_rows, sector_rows = pick(INDEX), pick(SECTORS)

# 盘前异动：股票池里盘前成交额 ≥ 200 万美元，按盘前涨跌幅排序
movers = [dict(t=t, **v) for t, v in quotes.items()
          if t in stocks and v["pre"] is not None and (v["pre_turnover"] or 0) >= 2e6]
movers.sort(key=lambda x: x["pre"], reverse=True)
gainers = [m for m in movers if m["pre"] > 0][:8]
losers = [m for m in movers[::-1] if m["pre"] < 0][:8]
# 昨日放量异动：涨跌 ≥ 4% 且量比 ≥ 1.5
day_movers = sorted([dict(t=t, **v) for t, v in quotes.items() if t in stocks and v["day"] is not None
                     and abs(v["day"]) >= 4 and (v["vol_ratio"] or 0) >= 1.5],
                    key=lambda x: -abs(x["day"]))[:8]

# 市场要闻（Finnhub /news，免费）
news, news_err = [], None
fh = load_key("FINNHUB_API_KEY")
if fh:
    for cat in ("general", "merger"):
        try:
            url = "https://finnhub.io/api/v1/news?" + urllib.parse.urlencode({"category": cat, "token": fh})
            with urllib.request.urlopen(url, timeout=30) as r:
                for a in json.load(r):
                    news.append(dict(cat=cat, ts=a["datetime"], source=a.get("source"),
                                     headline=a["headline"].strip(), summary=(a.get("summary") or "")[:300],
                                     url=a.get("url"), related=a.get("related")))
        except Exception as e:
            news_err = str(e)[:200]
        time.sleep(1.1)
cut = time.time() - 36 * 3600
seen, items = set(), []
for a in sorted(news, key=lambda x: -x["ts"]):
    if a["ts"] < cut or a["headline"].lower() in seen:
        continue
    seen.add(a["headline"].lower())
    items.append(a)
items = items[:NEWS_N]
for i, a in enumerate(items):
    a["id"] = f"M{i + 1}"
    a["time"] = dt.datetime.fromtimestamp(a["ts"]).strftime("%m-%d %H:%M")

data = dict(generated=f"{dt.datetime.now():%Y-%m-%d %H:%M}", index=index_rows, sectors=sector_rows,
            gainers=gainers, losers=losers, day_movers=day_movers,
            holdings={c[3:]: quotes.get(c[3:]) for c in hold}, news=items, news_err=news_err)
with open("report_market.json", "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=1)


def f(x, d=1):
    return "—" if x is None else f"{x:+.{d}f}%"


out = ["【大盘】昨收涨跌 | 盘后 | 盘前（墨尔本时间 " + data["generated"] + "）"]
out += [f"- {r['label']}({r['t']}) {r['last']} 昨日 {f(r['day'])} | 盘后 {f(r['after'])} | 盘前 {f(r['pre'])}"
        for r in index_rows]
out.append("\n【板块（昨日）】" + "  ".join(f"{r['label']} {f(r['day'])}" for r in
                                         sorted(sector_rows, key=lambda x: -(x['day'] or 0))))
out.append("\n【盘前领涨】（股票池，盘前成交额 ≥ $2M）")
out += [f"- {m['t']} 盘前 {f(m['pre'])}（{m['pre_price']}），昨日 {f(m['day'])}，盘前成交 ${m['pre_turnover']/1e6:.0f}M"
        for m in gainers] or ["- 无"]
out.append("\n【盘前领跌】")
out += [f"- {m['t']} 盘前 {f(m['pre'])}（{m['pre_price']}），昨日 {f(m['day'])}，盘前成交 ${m['pre_turnover']/1e6:.0f}M"
        for m in losers] or ["- 无"]
out.append("\n【昨日放量异动】（涨跌 ≥ 4% 且量比 ≥ 1.5）")
out += [f"- {m['t']} 昨日 {f(m['day'])}，量比 {m['vol_ratio']}，盘前 {f(m['pre'])}" for m in day_movers] or ["- 无"]
out.append("\n【持仓盘前】" + "  ".join(f"{t} 昨日 {f(v['day'])} 盘前 {f(v['pre'])}"
                                      for t, v in data["holdings"].items() if v))
out.append(f"\n【市场要闻】（Finnhub，最近 36 小时，{len(items)} 条）" + (f" ⚠️{news_err}" if news_err else ""))
out += [f"- [{a['id']} {a['time']}] {a['headline']} ({a['source']})" for a in items]
out.append(f"\n生成时间：{data['generated']}")
text = "\n".join(out)
with open("report_market.txt", "w", encoding="utf-8") as fo:
    fo.write(text)
print(text)
