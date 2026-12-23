"""Backtest behind strategy v0.2 (local CSV files only; no OpenD, no account).

Compares QQQ and SPY buy-and-hold, the v0.1 rules, and several "diversify and rebalance" candidates.
Data: data_long/ (from fetch_history_long.py: 2018 onward, defensives included), else data/.
Run: python backtests/backtest_v02.py  -> report_backtest_v02.txt

Limits, stated up front: the stock universe was chosen with hindsight (AI winners), slippage and fees are
ignored, and the yield on cash is a rough per-year assumption.
"""
import os
import sys
import numpy as np
import pandas as pd

DATA = "data_long" if os.path.isdir("data_long") else "data"
if len(sys.argv) > 1:
    DATA = sys.argv[1]
SAT = ["GOOG", "AVGO", "NVDA", "AMD", "ORCL", "MU", "TSM", "META"]
TECH = {"QQQ", "SMH", "MSFT", "AAPL", *SAT}
CASH_RATE = {2018: .018, 2019: .02, 2020: .005, 2021: .0005, 2022: .02, 2023: .05, 2024: .05, 2025: .042, 2026: .038}

px = {}
for f in os.listdir(DATA):
    if f.endswith(".csv"):
        d = pd.read_csv(os.path.join(DATA, f))
        d.index = pd.to_datetime(d["time_key"])
        px[f[:-4]] = d[["open", "close", "volume"]]
C = pd.DataFrame({t: d["close"] for t, d in px.items()}).sort_index().ffill()
O = pd.DataFrame({t: d["open"] for t, d in px.items()}).sort_index().ffill()
V = pd.DataFrame({t: d["volume"] for t, d in px.items()}).sort_index()
WARM = 60                                   # 预热：60 日高点、50 日线
DATES = C.index[WARM:]


def sat_trades(t, vol=1.0, stop=-0.08):
    """卫星规则：收盘站上 50 日线（前一日在下方）且量 ≥ 前 20 日均量×vol → 次日开盘买；
    收盘跌破 50 日线或亏 8% → 次日开盘卖。返回 {日期: [(动作, 代码)]}"""
    if t not in C:
        return {}
    c, o = C[t].dropna(), O[t].dropna()
    ma = c.rolling(50).mean()
    v = V[t].reindex(c.index)
    v20 = v.shift(1).rolling(20).mean()
    sig = (c > ma) & (c.shift(1) <= ma.shift(1)) & (v >= vol * v20)
    ev, i, n, idx = {}, WARM, len(c), c.index
    while i < n - 1:
        if sig.iloc[i]:
            e = o.iloc[i + 1]; j = i + 1
            while j < n - 1 and not (c.iloc[j] < ma.iloc[j] or c.iloc[j] / e - 1 <= stop):
                j += 1
            ev.setdefault(idx[i + 1], []).append(("buy", t))
            if j < n - 1:
                ev.setdefault(idx[j + 1], []).append(("sell", t))
            i = j + 1
        else:
            i += 1
    return ev


def run(core, core_mode="dip", sat_vol=1.0, sat_slot=0.06, defensive=None, rebalance=False,
        tech_cap=None, start=None):
    defensive = {t: w for t, w in (defensive or {}).items() if t in C}
    core = {t: w for t, w in core.items() if t in C}
    dates = DATES if start is None else DATES[DATES >= start]
    sched = {}
    if sat_slot:
        for t in SAT:
            for d, acts in sat_trades(t, sat_vol).items():
                sched.setdefault(d, []).extend(acts)
    cash, sh = 1.0, {t: 0.0 for t in C}
    batches = {t: 0 for t in core}
    hi60 = C.rolling(60).max()
    eq = []
    for k, d in enumerate(dates):
        o, c = O.loc[d], C.loc[d]
        val = cash + sum(sh[t] * o[t] for t in sh if sh[t])

        def tech_w():
            return sum(sh[t] * o[t] for t in TECH if t in sh) / val

        def buy(t, amt):
            nonlocal cash
            amt = min(amt, cash - 0.05 * val)
            if amt > 0 and o[t] > 0 and not np.isnan(o[t]):
                sh[t] += amt / o[t]; cash -= amt

        if k == 0:
            for t, w in defensive.items():
                buy(t, val * w)
            if core_mode == "bh":
                for t, w in core.items():
                    buy(t, val * w)
        for a, t in sched.get(d, []):
            if a == "sell" and sh[t] > 0:
                cash += sh[t] * o[t]; sh[t] = 0
        for a, t in sched.get(d, []):
            if a == "buy" and sh[t] == 0 and (tech_cap is None or tech_w() + sat_slot <= tech_cap):
                buy(t, val * sat_slot)
        if core_mode == "dip" and k > 0:
            p = dates[k - 1]
            for t, w in core.items():
                dd = C.loc[p, t] / hi60.loc[p, t] - 1
                crossed = min(3, 1 + (int(-dd // 0.08) if dd < 0 else 0))
                if crossed > batches[t]:          # 每天最多一批
                    buy(t, val * w / 3); batches[t] += 1
        if rebalance and k > 0 and d.quarter != dates[k - 1].quarter:
            tw = dict(defensive)
            if core_mode == "bh":
                tw.update(core)
            for t, w in tw.items():
                cur = sh[t] * o[t]; tgt = val * w
                sh[t] = tgt / o[t]; cash += cur - tgt
        cash *= 1 + CASH_RATE.get(d.year, .03) / 252
        eq.append(cash + sum(sh[t] * c[t] for t in sh if sh[t]))
    return pd.Series(eq, index=dates)


def stats(e):
    yrs = (e.index[-1] - e.index[0]).days / 365.25
    r = e.pct_change().dropna()
    yearly = e.groupby(e.index.year).last() / e.groupby(e.index.year).first() - 1
    return dict(total=e.iloc[-1] / e.iloc[0] - 1, cagr=(e.iloc[-1] / e.iloc[0]) ** (1 / yrs) - 1,
                mdd=(e / e.cummax() - 1).min(), sharpe=r.mean() / r.std() * np.sqrt(252), yearly=yearly)


CORE = {"QQQ": .20, "SMH": .20, "MSFT": .10, "AAPL": .10}
CORE50 = {"QQQ": .20, "SMH": .15, "MSFT": .075, "AAPL": .075}
DEF15 = {"XLE": .05, "XLV": .05, "XLP": .05}
DEF20 = {"XLE": .05, "XLV": .05, "BRK.B": .05, "GLD": .05}
STRATS = {
    "QQQ 买入持有": None,
    "SPY 买入持有": None,
    "v0.1 现行": dict(core=CORE),
    "v0.1 + 卫星去放量过滤": dict(core=CORE, sat_vol=0),
    "v0.2a 核心持有+季度再平衡+防御15%+科技≤75%": dict(core=CORE, core_mode="bh", defensive=DEF15, rebalance=True, tech_cap=.75),
    "v0.2b 核心左侧+防御15%(再平衡)+科技≤75%": dict(core=CORE, defensive=DEF15, rebalance=True, tech_cap=.75),
    "v0.2c 核心50%持有+防御20%+卫星+再平衡": dict(core=CORE50, core_mode="bh", defensive=DEF20, rebalance=True, tech_cap=.70),
}


def main():
    missing = sorted({t for s in (DEF15, DEF20) for t in s} - set(C))
    lines = [f"【v0.2 候选回测】数据目录 {DATA}，{DATES[0].date()} → {DATES[-1].date()}，共 {len(DATES)} 个交易日",
             "缺数据（相关仓位当现金处理）：" + (", ".join(missing) if missing else "无"), ""]
    res = {}
    for name, kw in STRATS.items():
        if kw is None:
            t = "QQQ" if name.startswith("QQQ") else "SPY"
            res[name] = C[t].loc[DATES] / C[t].loc[DATES[0]]
        else:
            res[name] = run(**kw)
    lines.append(f"{'方案':40s} {'总收益':>7s} {'年化':>6s} {'最大回撤':>7s} {'夏普':>5s}")
    for name, e in res.items():
        s = stats(e)
        lines.append(f"{name:40s} {s['total']:+7.0%} {s['cagr']:+6.1%} {s['mdd']:7.1%} {s['sharpe']:5.2f}")
    lines.append("\n逐年收益：")
    yrs = sorted({y for e in res.values() for y in e.index.year})
    lines.append(f"{'方案':40s} " + " ".join(f"{y:>6d}" for y in yrs))
    for name, e in res.items():
        y = stats(e)["yearly"]
        lines.append(f"{name:40s} " + " ".join(f"{y.get(k, np.nan):+6.0%}" for k in yrs))
    # 起点敏感性：每年 1 月起跑
    lines.append("\n起点敏感性（不同年份 1 月起跑到最后，年化 / 最大回撤）：")
    for name, kw in STRATS.items():
        if kw is None:
            continue
        cells = []
        for y in yrs[:-1]:
            st = pd.Timestamp(f"{y}-01-01")
            if st < DATES[0]:
                continue
            s = stats(run(**kw, start=st))
            cells.append(f"{y}:{s['cagr']:+.0%}/{s['mdd']:.0%}")
        lines.append(f"  {name}: " + "  ".join(cells))
    lines.append("\n说明：现金按年份假设利率；卫星 8 只是事后选的 AI 赢家，绝对收益偏高，主要看方案之间的相对差异和回撤。")
    out = "\n".join(lines)
    with open("report_backtest_v02.txt", "w", encoding="utf-8") as f:
        f.write(out + "\n")
    print(out)


if __name__ == "__main__":
    main()
