"""Download longer daily history (2018 onward: the 2020 crash and the 2022 bear market) plus non-tech and
defensive tickers into data_long/, for backtest_v02.py. Quotes only; needs OpenD signed in (1-2 minutes).

moomoo meters historical bars (each new ticker uses one unit of a 30-day quota); this script uses about 33.
"""
import os
import time
import datetime as dt
import pandas as pd
from moomoo import OpenQuoteContext, KLType, AuType, RET_OK

START, END = "2018-01-01", dt.date.today().isoformat()
CODES = [
    "SPY", "QQQ", "SMH", "MSFT", "AAPL",                                   # 基准 + 核心
    "GOOG", "AVGO", "NVDA", "AMD", "ORCL", "MU", "TSM", "META",            # 卫星
    "XLE", "XLV", "XLP", "XLU", "XLF", "XLI", "GLD", "TLT", "BRK.B",       # 分散化候选（ETF / 伯克希尔）
    "KO", "PG", "JNJ", "MRK", "LMT", "MPC", "XOM", "CVX", "COST", "WMT",   # 防御个股
]
OUT = "data_long"
os.makedirs(OUT, exist_ok=True)
q = OpenQuoteContext(host="127.0.0.1", port=11111)
ok, bad = [], []
try:
    for t in CODES:
        frames, page = [], None
        while True:
            ret, df, page = q.request_history_kline(
                f"US.{t}", start=START, end=END, ktype=KLType.K_DAY,
                autype=AuType.QFQ, max_count=1000, page_req_key=page)
            if ret != RET_OK:
                bad.append(f"{t}: {df}"); frames = []
                break
            frames.append(df)
            if page is None:
                break
        if frames:
            out = pd.concat(frames)[["time_key", "open", "high", "low", "close", "volume"]]
            out.to_csv(os.path.join(OUT, f"{t}.csv"), index=False)
            ok.append(f"{t}:{len(out)}")
            print(f"✅ {t}: {len(out)} 根日线（{str(out['time_key'].iloc[0])[:10]} 起）")
        time.sleep(0.6)
finally:
    q.close()
with open(os.path.join(OUT, "_fetch_log.txt"), "w", encoding="utf-8") as f:
    f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M}\n成功 {len(ok)}：{' '.join(ok)}\n失败 {len(bad)}：\n" + "\n".join(bad))
print(f"完成：成功 {len(ok)}，失败 {len(bad)}。下一步：python backtest_v02.py")
