"""Two soft rules from the lessons file, tested on the satellite list (local CSV files only; no OpenD, no account).

  1. "Do not chase a marginal breakout": skip a signal that closes less than 3% above the 50-day average.
  2. "Do not chase a failed breakout": skip a signal when the next open is already back under the average.

Satellite rule as traded: a close that crosses above the 50-day average is bought at the next open; a close
below the average, or 8% under the entry price, is sold at the next open.

Result (2018-03 to 2026-10, 8 names, 611 entries): rule 1 is not supported and was dropped; rule 2 is, and
became `premarket_guard` in trading_agent/paper/signals.py. Figures in docs/lessons.md.
Data: data_long/ (from fetch_history_long.py). Run: python backtests/backtest_margin.py [data dir]
  -> report_backtest_margin.txt, report_backtest_margin_trades.csv

Limits: the eight names were chosen with hindsight; fills at the open, no slippage or fees.
"""
import sys
from pathlib import Path

import pandas as pd

D = Path(sys.argv[1] if len(sys.argv) > 1 else "data_long")
SAT = ["GOOG", "AVGO", "NVDA", "AMD", "ORCL", "MU", "TSM", "META"]
rows = []
for t in SAT:
    df = pd.read_csv(D / f"{t}.csv", parse_dates=["time_key"]).set_index("time_key")
    df["ma"] = df["close"].rolling(50).mean()
    c, o, ma = df["close"].values, df["open"].values, df["ma"].values
    idx = df.index
    i, n = 51, len(df)
    while i < n - 1:
        if c[i] > ma[i] and c[i - 1] <= ma[i - 1]:
            margin = c[i] / ma[i] - 1
            gap_below = o[i + 1] < ma[i]          # the next open is already back under the signal day's average
            entry = o[i + 1]
            j = i + 1
            while j < n - 1 and not (c[j] < ma[j] or c[j] <= entry * 0.92):
                j += 1
            exitp = o[j + 1] if j < n - 1 else c[j]
            rows.append(dict(t=t, date=idx[i].date(), margin=margin, gap_below=gap_below,
                             ret=exitp / entry - 1, days=j - i, open_end=j >= n - 1))
            i = j + 1
        else:
            i += 1

r = pd.DataFrame(rows)
r["bucket"] = pd.cut(r["margin"], [-1, 0.01, 0.03, 1], labels=["<1%", "1-3%", ">=3%"])


def stats(g):
    return pd.Series(dict(n=len(g), win=(g.ret > 0).mean(), avg=g.ret.mean(), med=g.ret.median(),
                          compound=(1 + g.ret).prod() - 1, best=g.ret.max()))


out = []
out.append(f"Data {r.date.min()} -> {r.date.max()}, 8 satellites, {len(r)} entries\n")
out.append("== By size of the breakout (signal-day close above the 50-day average) ==")
out.append(r.groupby("bucket", observed=True).apply(stats).round(4).to_string())
out.append("\n== Next open already back under the average? ==")
out.append(r.groupby("gap_below").apply(stats).round(4).to_string())
out.append("\n== Filters compared (rough: simple sum of trade returns) ==")
for name, m in [("take all", r.index == r.index), ("skip <3%", r.margin >= 0.03), ("skip <1%", r.margin >= 0.01),
                ("skip gap_below", ~r.gap_below)]:
    g = r[m]
    out.append(f"{name:14s} n={len(g):3d} mean {g.ret.mean():+.2%}  win rate {(g.ret>0).mean():.0%}  "
               f"sum of returns {g.ret.sum():+.1%}")
out.append("\n== By year, the <3% group ==")
r["yr"] = pd.to_datetime(r.date).dt.year
out.append(r[r.margin < 0.03].groupby("yr").apply(stats).round(3).to_string())
txt = "\n".join(out)
Path("report_backtest_margin.txt").write_text(txt, encoding="utf-8")
r.to_csv("report_backtest_margin_trades.csv", index=False)
print(txt)
