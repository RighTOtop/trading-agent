"""Market scan: candidates from about 100 liquid large caps and ETFs -> report_scan.txt

- Strength: trending up and beating the index by the most
- Pullback: long-term uptrend, back near the 50-day average

Research candidates, not buy recommendations. Needs OpenD signed in (quotes only).
"""
import csv
import io
import json
import time
import datetime as dt
import urllib.request
import urllib.parse
import pandas as pd
from moomoo import OpenQuoteContext, KLType, AuType, RET_OK

ETFS = ["SPY", "QQQ", "IWM", "DIA", "SMH", "SOXX", "IGV", "XLK", "XLF", "XLE", "XLV", "XLI",
        "XLY", "XLP", "XLU", "XLB", "XLC", "ITA", "URA", "GLD", "SLV", "TLT", "EEM", "KWEB", "ARKK", "IBIT"]
STOCKS = ["AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "AVGO", "ORCL", "AMD", "MU", "TSM",
          "ASML", "QCOM", "INTC", "ARM", "MRVL", "ANET", "CRM", "ADBE", "NOW", "PLTR", "SNOW", "CRWD",
          "PANW", "NET", "DDOG", "SHOP", "UBER", "ABNB", "NFLX", "DIS", "COST", "WMT", "HD", "MCD",
          "SBUX", "NKE", "KO", "PEP", "PG", "JNJ", "LLY", "UNH", "MRK", "ABBV", "ISRG", "JPM", "BAC",
          "GS", "MS", "V", "MA", "AXP", "XOM", "CVX", "COP", "CAT", "DE", "GE", "RTX", "LMT", "NOC",
          "BA", "HON", "VST", "CEG", "NEE", "GEV", "ETN", "COIN", "HOOD", "MSTR", "RKLB", "SOFI",
          "DELL", "APP", "KTOS", "CRCL", "MPC", "VRT", "SMCI", "WULF", "ALAB"]
from trading_agent.settings import HOLDINGS
HOLD = set(HOLDINGS)
UNIVERSE = ETFS + STOCKS


def load_key(name):
    try:
        with open(".env", encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith(name + "="):
                    return line.split("=", 1)[1].strip()
    except FileNotFoundError:
        pass
    return None


today = dt.date.today()
start = (today - dt.timedelta(days=400)).isoformat()
q = OpenQuoteContext(host="127.0.0.1", port=11111)
rows, fails = [], []
try:
    for t in UNIVERSE:
        ret, k, _ = q.request_history_kline(f"US.{t}", start=start, end=today.isoformat(),
                                            ktype=KLType.K_DAY, autype=AuType.QFQ, max_count=1000)
        time.sleep(0.55)   # 避免触发 moomoo 频率限制
        if ret != RET_OK or len(k) < 200:
            fails.append(t); continue
        c, v = k["close"], k["volume"]
        last = c.iloc[-1]
        ma50, ma200 = c.tail(50).mean(), c.tail(200).mean()
        rows.append(dict(
            t=t, etf=t in ETFS, last=last, ma50=ma50, ma200=ma200,
            r21=last / c.iloc[-22] - 1, r63=last / c.iloc[-64] - 1, r126=last / c.iloc[-127] - 1,
            hi=k["high"].tail(252).max(), d50=last / ma50 - 1,
            vol=c.pct_change().tail(20).std() * (252 ** 0.5),
            dollar_vol=(c.tail(20) * v.tail(20)).mean(),
            asof=str(k["time_key"].iloc[-1])[:10],
        ))
finally:
    q.close()

df = pd.DataFrame(rows).set_index("t")
spy = df.loc["SPY"]
df["rs63"] = df["r63"] - spy["r63"]
df["rs126"] = df["r126"] - spy["r126"]
df["from_hi"] = df["last"] / df["hi"] - 1
df["trend"] = ((df["last"] > df["ma50"]).astype(int) + (df["ma50"] > df["ma200"]).astype(int)
               + (df["last"] > df["ma200"]).astype(int))
df = df[df["dollar_vol"] > 50e6]   # 日均成交额 > 5000 万美元

# 强势榜：趋势 3/3，按相对强弱 + 离高点距离综合排名
strong = df[(df["trend"] == 3) & (df.index != "SPY")].copy()
strong["score"] = (strong["rs63"].rank(pct=True) * 0.4 + strong["rs126"].rank(pct=True) * 0.3
                   + strong["from_hi"].rank(pct=True) * 0.3)
strong = strong.sort_values("score", ascending=False).head(8)

# 回踩榜：50 日线在 200 日线上方（长期向上），现价在 50 日线 -4% ~ +1.5%，且半年跑赢大盘
pull = df[(df["ma50"] > df["ma200"]) & (df["d50"].between(-0.04, 0.015)) & (df["rs126"] > 0)].copy()
pull = pull.sort_values("rs126", ascending=False).head(6)

# 财报日期（Alpha Vantage，1 次调用）
earn = {}
av = load_key("ALPHAVANTAGE_API_KEY")
if av:
    try:
        url = "https://www.alphavantage.co/query?" + urllib.parse.urlencode(
            {"function": "EARNINGS_CALENDAR", "horizon": "3month", "apikey": av})
        with urllib.request.urlopen(url, timeout=60) as r:
            text = r.read().decode("utf-8")
        if text.startswith("symbol"):
            for r in csv.DictReader(io.StringIO(text)):
                earn.setdefault(r["symbol"], r["reportDate"])
    except Exception:
        pass

# 分析师看多比例（Finnhub，只查入选的）
fh = load_key("FINNHUB_API_KEY")
analyst = {}
if fh:
    for t in list(dict.fromkeys(list(strong.index) + list(pull.index))):
        if t in ETFS: continue
        try:
            url = "https://finnhub.io/api/v1/stock/recommendation?" + urllib.parse.urlencode({"symbol": t, "token": fh})
            with urllib.request.urlopen(url, timeout=30) as r:
                d = json.load(r)
            if d:
                x = d[0]; tot = sum(x[k] for k in ["strongBuy", "buy", "hold", "sell", "strongSell"]) or 1
                analyst[t] = (x["strongBuy"] + x["buy"]) / tot
        except Exception:
            pass
        time.sleep(1.1)


def line(t, r):
    tags = []
    if t in HOLD: tags.append("你已持有")
    if r["etf"]: tags.append("ETF")
    e = earn.get(t)
    if e:
        days = (dt.date.fromisoformat(e) - today).days
        if 0 <= days <= 14: tags.append(f"⚠️{days}天后财报")
    if t in analyst: tags.append(f"分析师看多{analyst[t]:.0%}")
    return (f"- {t:5s} 现价 {r['last']:.2f} | 近3月 {r['r63']:+.1%}（比大盘 {r['rs63']:+.1%}）"
            f" 近6月 {r['r126']:+.1%} | 距高点 {r['from_hi']:+.1%} | 距50日线 {r['d50']:+.1%}"
            f" | 年化波动 {r['vol']:.0%}" + (f" | {'，'.join(tags)}" if tags else ""))


out = [f"【市场扫描】共 {len(df)} 只（数据截至 {spy['asof']}），SPY 近3月 {spy['r63']:+.1%}",
       "\n▶ 强势榜（趋势全面向上，跑赢大盘最多）"]
out += [line(t, r) for t, r in strong.iterrows()]
out.append("\n▶ 回踩榜（长期向上，短期回到 50 日线附近）")
out += [line(t, r) for t, r in pull.iterrows()] or ["- 今天没有符合条件的"]
if fails:
    out.append(f"\n（未取到数据：{', '.join(fails)}）")
out.append(f"\n生成时间：{dt.datetime.now():%Y-%m-%d %H:%M}")
text = "\n".join(out)
with open("report_scan.txt", "w", encoding="utf-8") as f:
    f.write(text)
print(text)
