"""Download daily bars (forward-adjusted) for the backtests into data/. Quotes only; needs OpenD.
"""
import os
import time
import pandas as pd
from moomoo import OpenQuoteContext, KLType, AuType, RET_OK

START, END = "2022-06-01", "2026-10-19"
CODES = [
    # 基准
    "US.SPY",
    # 核心仓
    "US.QQQ", "US.SMH", "US.MSFT", "US.AAPL",
    # 卫星仓
    "US.GOOG", "US.AVGO", "US.NVDA", "US.AMD", "US.ORCL", "US.MU", "US.TSM", "US.META",
]

os.makedirs("data", exist_ok=True)
q = OpenQuoteContext(host="127.0.0.1", port=11111)
try:
    for code in CODES:
        frames, page = [], None
        while True:
            ret, df, page = q.request_history_kline(
                code, start=START, end=END, ktype=KLType.K_DAY,
                autype=AuType.QFQ, max_count=1000, page_req_key=page)
            if ret != RET_OK:
                print(f"❌ {code} 失败：{df}")
                break
            frames.append(df)
            if page is None:
                break
        if frames:
            out = pd.concat(frames)[["time_key", "open", "high", "low", "close", "volume"]]
            out.to_csv(f"data/{code.replace('US.', '')}.csv", index=False)
            print(f"✅ {code}: {len(out)} 根日线")
        time.sleep(0.6)  # 避免触发频率限制
finally:
    q.close()
print("完成")
