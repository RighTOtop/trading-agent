"""Analyst rating trends from Finnhub -> report_analyst.txt. A failure is recorded in the report, not raised.
"""
import json
import time
import datetime as dt
import urllib.request
import urllib.parse
import urllib.error

from trading_agent.settings import HOLDINGS
TICKERS = HOLDINGS


def load_key(name):
    with open(".env", encoding="utf-8") as f:
        for line in f:
            if line.strip().startswith(name + "="):
                return line.split("=", 1)[1].strip()
    return None


key = load_key("FINNHUB_API_KEY")
lines = ["【分析师评级】（强买/买/持有/卖/强卖，最近两期对比）"]
for t in TICKERS:
    url = "https://finnhub.io/api/v1/stock/recommendation?" + urllib.parse.urlencode({"symbol": t, "token": key})
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        lines.append(f"- {t}：❌ HTTP {e.code}（可能是付费功能）")
        continue
    if not isinstance(data, list) or not data:
        lines.append(f"- {t}：无数据 {str(data)[:120]}")
        continue
    def fmt(d):
        return f"{d['strongBuy']}/{d['buy']}/{d['hold']}/{d['sell']}/{d['strongSell']}"
    cur = data[0]
    prev = data[1] if len(data) > 1 else None
    tot = sum(cur[k] for k in ["strongBuy", "buy", "hold", "sell", "strongSell"]) or 1
    bull = (cur["strongBuy"] + cur["buy"]) / tot
    lines.append(f"- {t}（{cur['period'][:7]}）：{fmt(cur)}，看多占比 {bull:.0%}"
                 + (f"；上期 {prev['period'][:7]}：{fmt(prev)}" if prev else ""))
    time.sleep(1.1)

out = "\n".join(lines) + f"\n\n生成时间：{dt.datetime.now():%Y-%m-%d %H:%M}\n"
with open("report_analyst.txt", "w", encoding="utf-8") as f:
    f.write(out)
print(out)
