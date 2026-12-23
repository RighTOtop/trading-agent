"""Core-sleeve batch sizing, tested (local CSV files only; no OpenD, no account). Written 2026-12-12.

Questions
  1. Does cutting a batch to 0.5x before earnings or a Fed meeting help?
  2. "The model chooses the size" (in practice it almost always chose 0.6x to 0.8x) against a fixed 1/3?

Method: the live core rule (a base batch, then one batch at -8% and one at -16% from the 60-day high, at most
one a day, three in all), simulated per ticker. One start on the first trading day of every month from 2018-06,
held for 252 and for 126 trading days. Uninvested money earns a per-year cash rate. Fills at the next open.
Each policy changes only the multiple m of a batch (0.5 to 1.5): batch amount = min(m x 1/3, budget left).

Earnings dates: there is no official history to hand, so "the day with the highest volume against its 20-day
average inside each quarter's reporting window" is taken as the reaction day, and checked against the known
2024 dates for MSFT and AAPL. Fed meetings: the federalreserve.gov calendar (decision days).

Result: sizing down before an event is a smaller position, not timing. It gives up 2 to 5 points a year on
average, and the default went back to 1.0x. Figures in docs/lessons.md.
Run: python backtests/backtest_sizing.py [data dir] [report path]  -> report_backtest_sizing.txt

Limits: tickers chosen with hindsight; each simulated alone, with no competition for cash from the other
sleeves; no slippage or fees; earnings dates inferred from volume.
"""
import os
import sys

import pandas as pd

DATA = sys.argv[1] if len(sys.argv) > 1 else "data_long"
OUT = sys.argv[2] if len(sys.argv) > 2 else "report_backtest_sizing.txt"
CORE = ["QQQ", "SMH", "MSFT", "AAPL"]
STOCKS = {"MSFT", "AAPL"}
CASH_RATE = {2018: .018, 2019: .02, 2020: .005, 2021: .0005, 2022: .02, 2023: .05, 2024: .05, 2025: .042, 2026: .038}
FOMC = """2018-01-31 2018-03-21 2018-05-02 2018-06-13 2018-08-01 2018-09-26 2018-11-08 2018-12-19
2019-01-30 2019-03-20 2019-05-01 2019-06-19 2019-07-31 2019-09-18 2019-10-30 2019-12-11
2020-01-29 2020-03-03 2020-03-16 2020-04-29 2020-06-10 2020-07-29 2020-09-16 2020-11-05 2020-12-16
2021-01-27 2021-03-17 2021-04-28 2021-06-16 2021-07-28 2021-09-22 2021-11-03 2021-12-15
2022-01-26 2022-03-16 2022-05-04 2022-06-15 2022-07-27 2022-09-21 2022-11-02 2022-12-14
2023-02-01 2023-03-22 2023-05-03 2023-06-14 2023-07-26 2023-09-20 2023-11-01 2023-12-13
2024-01-31 2024-03-20 2024-05-01 2024-06-12 2024-07-31 2024-09-18 2024-11-07 2024-12-18
2025-01-29 2025-03-19 2025-05-07 2025-06-18 2025-07-30 2025-09-17 2025-10-29 2025-12-10
2026-01-28 2026-03-18 2026-04-29 2026-06-17 2026-07-29 2026-09-16 2026-10-28 2026-12-09""".split()
KNOWN_EARN = {"MSFT": ["2024-01-30", "2024-04-25", "2024-07-30", "2024-10-30"],
              "AAPL": ["2024-02-01", "2024-05-02", "2024-08-01", "2024-10-31"]}   # after the close; for the check
WINDOWS = [((1, 18), (2, 8)), ((4, 18), (5, 10)), ((7, 18), (8, 10)), ((10, 18), (11, 10))]


def load(t):
    d = pd.read_csv(os.path.join(DATA, f"{t}.csv"))
    d.index = pd.to_datetime(d["time_key"]).dt.normalize()
    return d[["open", "close", "volume"]]


PX = {t: load(t) for t in CORE}
IDX = PX["QQQ"].index


def infer_earnings(t):
    d = PX[t]
    vr = d["volume"] / d["volume"].shift(1).rolling(20).mean()
    out = []
    for y in sorted(set(d.index.year)):
        for (m1, d1), (m2, d2) in WINDOWS:
            w = vr[(vr.index >= pd.Timestamp(y, m1, d1)) & (vr.index <= pd.Timestamp(y, m2, d2))].dropna()
            if len(w) > 5:
                react = w.idxmax()
                pos = d.index.get_loc(react)
                out.append(d.index[pos - 1])          # reported after the close: the day before the reaction
    return out


EARN = {t: infer_earnings(t) for t in STOCKS}
FOMC_D = [pd.Timestamp(x) for x in FOMC]


def days_to_event(t, i, kinds):
    """After the close of day i: is there an event within the next 5 trading days (the next day included)?"""
    win = IDX[i + 1:i + 6]
    if len(win) == 0:
        return False
    ev = []
    if "fomc" in kinds:
        ev += FOMC_D
    if "earn" in kinds and t in EARN:
        ev += EARN[t]
    return any(win[0] <= e <= win[-1] for e in ev)


def policy_mult(name, t, i, batch_no, c, ma20):
    if name == FIXED:
        return 1.0
    if name == "0.5 before earnings":
        return 0.5 if days_to_event(t, i, {"earn"}) else 1.0
    if name == EVENT_HALF:
        return 0.5 if days_to_event(t, i, {"earn", "fomc"}) else 1.0
    if name == MODEL_STYLE:
        return 0.7 if (days_to_event(t, i, {"earn", "fomc"}) or c < ma20) else 1.0
    if name == "1.5 on dip batches":
        return 1.0 if batch_no == 0 else 1.5
    if name == "0.5 falling / 1.5 steadier":
        return 1.0 if batch_no == 0 else (0.5 if c < ma20 else 1.5)
    raise ValueError(name)


FIXED, EVENT_HALF, MODEL_STYLE, AFTER = "fixed 1.0", "0.5 before earnings/FOMC", "model-style 0.7", "buy after the event"
POLICIES = [FIXED, "0.5 before earnings", EVENT_HALF, MODEL_STYLE, "1.5 on dip batches", "0.5 falling / 1.5 steadier", AFTER]


def sim(t, start_i, H, pol):
    d = PX[t].reindex(IDX).ffill()
    o, c = d["open"].values, d["close"].values
    hi = pd.Series(c).rolling(60, min_periods=1).max().values
    ma20 = pd.Series(c).rolling(20, min_periods=1).mean().values
    cash, sh, done, invested, wait = 1.0, 0.0, 0, 0.0, None
    unit, nb = 1 / 3, 0
    end = min(start_i + H, len(IDX) - 1)
    for i in range(start_i, end):
        crossed = 1 if i == start_i else min(3, 1 + (int(-(c[i] / hi[i] - 1) // 0.08) if c[i] < hi[i] else 0))
        due = crossed > done and done < 3
        if pol == AFTER and due and days_to_event(t, i, {"earn", "fomc"}):
            due = False
        if due:
            m = 1.0 if pol == AFTER else policy_mult(pol, t, i, done, c[i], ma20[i])
            if m != 1.0:
                nb += 1
            amt = min(m * unit, 1.0 - invested, cash)
            if amt > 0:
                sh += amt / o[i + 1]
                cash -= amt
                invested += amt
            done += 1
        cash *= 1 + CASH_RATE.get(IDX[i].year, .03) / 252
    val = cash + sh * c[end]
    return val - 1, invested, nb


def main():
    lines = [f"Core batch sizing backtest: {DATA}, {IDX[0].date()} -> {IDX[-1].date()}; one start a month, each ticker alone (budget 1, 3 batches)", ""]
    lines.append("Check of the inferred earnings dates (known 2024 after-close dates against the volume inference):")
    for t, ks in KNOWN_EARN.items():
        inf = {x.strftime('%Y-%m-%d') for x in EARN[t] if x.year == 2024}
        hit = sum(k in inf for k in ks)
        lines.append(f"  {t}: {hit}/4 matched  inferred={sorted(inf)}")
    starts = [IDX.get_loc(g.index[0]) for _, g in pd.Series(1, IDX).groupby([IDX.year, IDX.month]) if g.index[0] >= pd.Timestamp("2018-06-01")]
    for H in (252, 126):
        lines.append(f"\n== Held {H} trading days ==")
        lines.append(f"{'policy':28s} {'mean':>8s} {'median':>7s} {'worst':>7s} {'invested':>8s} {'vs fixed W/L':>12s} {'mean gap':>8s}  batches resized")
        res = {}
        for pol in POLICIES:
            r = []
            for t in CORE:
                for s in starts:
                    if s + H < len(IDX):
                        r.append((t, s, *sim(t, s, H, pol)))
            res[pol] = pd.DataFrame(r, columns=["t", "s", "ret", "inv", "nb"])
        b = res[FIXED]["ret"].values
        for pol, df in res.items():
            diff = df["ret"].values - b
            lines.append(f"{pol:28s} {df['ret'].mean():+8.2%} {df['ret'].median():+7.2%} {df['ret'].min():+7.1%} {df['inv'].mean():8.0%} "
                         f"{(diff > 1e-9).sum():5d}/{(diff < -1e-9).sum():<6d} {diff.mean():+8.2%}  {df['nb'].sum()}")
        lines.append("  Split by whether the ticker itself rose or fell over the holding period (mean gap vs fixed):")
        for pol in POLICIES[1:]:
            df = res[pol].copy()
            df["diff"] = df["ret"] - b
            up, dn = df[res[FIXED]["ret"] > 0.0]["diff"].mean(), df[res[FIXED]["ret"] <= 0.0]["diff"].mean()
            lines.append(f"    {pol:28s} rising {up:+.2%}   falling {dn:+.2%}")
        lines.append("  By ticker (mean gap vs fixed): " + "  ".join(
            f"{pol}: " + ",".join(f"{t}{(res[pol][res[pol].t == t]['ret'] - res[FIXED][res[FIXED].t == t]['ret']).mean():+.1%}" for t in CORE)
            for pol in [EVENT_HALF, MODEL_STYLE]))
    lines.append("\nLimits: tickers chosen with hindsight (an AI bull market); each simulated alone, no competition for cash from "
                 "the other sleeves; no slippage or fees; earnings dates inferred from volume.")
    out = "\n".join(lines)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(out + "\n")
    print(out)


if __name__ == "__main__":
    main()
