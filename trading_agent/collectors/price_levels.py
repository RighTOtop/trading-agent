"""Key price levels for the watchlist (quotes only): moving averages, recent highs and lows, daily range.

Output: report_levels.txt
"""
import datetime as dt
import pandas as pd
from moomoo import OpenQuoteContext, KLType, AuType, RET_OK

from trading_agent.settings import HOLDINGS
CODES = ["US." + t for t in HOLDINGS]
start = (dt.date.today() - dt.timedelta(days=420)).isoformat()
rows = []
q = OpenQuoteContext(host="127.0.0.1", port=11111)
try:
    for code in CODES:
        ret, k, _ = q.request_history_kline(code, start=start, end=dt.date.today().isoformat(), ktype=KLType.K_DAY,
                                            autype=AuType.QFQ, max_count=1000)
        if ret != RET_OK or k.empty:
            rows.append(dict(code=code, 错误=str(k))); continue
        c, h, l = k["close"], k["high"], k["low"]
        tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
        rows.append(dict(
            code=code,
            现价=round(c.iloc[-1], 2),
            MA50=round(c.tail(50).mean(), 2),
            MA200=round(c.tail(200).mean(), 2) if len(c) >= 200 else None,
            近20日低=round(l.tail(20).min(), 2),
            近60日低=round(l.tail(60).min(), 2),
            近60日高=round(h.tail(60).max(), 2),
            年内低=round(l.tail(252).min(), 2),
            年内高=round(h.tail(252).max(), 2),
            ATR14=round(tr.ewm(alpha=1/14, adjust=False).mean().iloc[-1], 2),  # Wilder 平滑
            数据截至=str(k["time_key"].iloc[-1])[:10],
        ))
finally:
    q.close()

out = pd.DataFrame(rows).to_string(index=False)
print(out)
with open("report_levels.txt", "w", encoding="utf-8") as f:
    f.write(out + f"\n\n生成时间：{dt.datetime.now():%Y-%m-%d %H:%M}\n")
