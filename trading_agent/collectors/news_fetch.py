"""Company news for the watchlist from Finnhub, last few days -> report_news.txt / report_news.json
"""
import json
import time
import datetime as dt
import urllib.request
import urllib.parse
import urllib.error

from trading_agent.settings import HOLDINGS, KEYWORDS
TICKERS = HOLDINGS
# 标题或摘要里出现这些词才算相关（Finnhub 会混进很多无关文章）
DAYS = 3
PER_TICKER = 12


def load_key(name):
    with open(".env", encoding="utf-8") as f:
        for line in f:
            if line.strip().startswith(name + "="):
                k = line.split("=", 1)[1].strip()
                if k and "粘贴" not in k:
                    return k
    raise SystemExit(f"❌ .env 里没找到 {name}")


key = load_key("FINNHUB_API_KEY")
today = dt.date.today()
lines = [f"新闻范围：最近 {DAYS} 天（截至 {today}）"]
js = []
for t in TICKERS:
    url = "https://finnhub.io/api/v1/company-news?" + urllib.parse.urlencode({
        "symbol": t, "from": (today - dt.timedelta(days=DAYS)).isoformat(),
        "to": today.isoformat(), "token": key})
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        lines.append(f"\n=== {t} === ❌ HTTP {e.code}")
        continue
    if not isinstance(data, list):
        lines.append(f"\n=== {t} === ⚠️ {data}")
        continue
    seen, items = set(), []
    kw = KEYWORDS.get(t, [t.lower()])
    for a in sorted(data, key=lambda x: x["datetime"], reverse=True):
        h = a["headline"].strip()
        if h.lower() in seen:
            continue
        if not any(k in (h + " " + (a.get("summary") or "")).lower() for k in kw):
            continue
        seen.add(h.lower())
        items.append(a)
    lines.append(f"\n=== {t} ===（相关 {len(items)} 条，显示前 {PER_TICKER}）")
    for i, a in enumerate(items[:PER_TICKER]):
        when = dt.datetime.fromtimestamp(a["datetime"]).strftime("%m-%d %H:%M")
        summ = (a.get("summary") or "").replace("\n", " ")[:220]
        nid = f"{t}{i + 1}"
        js.append(dict(id=nid, ticker=t, time=when, headline=a["headline"], source=a["source"],
                       summary=summ, url=a.get("url")))
        lines.append(f"- [{nid} {when}] {a['headline']} ({a['source']})")
        if summ:
            lines.append(f"    {summ}")
    time.sleep(1.1)

out = "\n".join(lines) + f"\n\n生成时间：{dt.datetime.now():%Y-%m-%d %H:%M}\n"
with open("report_news.txt", "w", encoding="utf-8") as f:
    f.write(out)
with open("report_news.json", "w", encoding="utf-8") as f:
    json.dump(js, f, ensure_ascii=False, indent=1)
print(f"✅ 完成，已保存 report_news.txt（{len(out)} 字）")
