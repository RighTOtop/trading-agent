# What the agent has learned

The agent keeps a lessons file (`agent/lessons.md` in the workspace). It is included in every decision prompt and rewritten every Saturday by the weekly review, from that week's journal. This page is an English digest of that file as of 2026-12-19. The file itself is in Chinese and stays in the workspace.

House rules for the file, enforced by the review prompt:

- Only conclusions with data behind them. A rule change needs a backtest or at least 20 closed trades.
- Disproved conclusions are deleted, not kept as history.
- Tables and evidence are kept when the file is shortened (12 KB cap; the previous version is saved).
- Every finding states its sample size and its limits.

The stock lists were chosen with hindsight, so every backtest figure below is useful for comparing variants, not as an expected return. The scripts for the October studies and for the two main December ones (failed breakouts, `backtest_margin.py`; batch sizing, `backtest_sizing.py`) are in [`backtests/`](../backtests). The December pair was ported from the live machine with its text translated; on the same input the port and the original produce identical trades and figures. The smaller December comparisons were one-off scripts and are not in this repository.

## From backtests

### Stricter entry filters made the trend rule worse (2026-10-22, 2026-10-27)

Satellite rule: buy when the close crosses above the 50-day average, sell on a close below it or 8% under cost. Eight stocks, 2022-06 to 2026-10, fills at the next open.

| Volume needed (multiple of 20-day average) | Trades | Win rate | Average per trade |
|---|---|---|---|
| none | 284 | 31% | +4.66% |
| 1.0x | 142 | 34% | +4.73% |
| 1.5x | 39 | 26% | +0.35% |
| 2.0x | 16 | 25% | +1.21% |

- The filter removed trades without improving them. It was dropped on 2026-10-27.
- Three more filters were tried (index above its 200-day average, a rising 50-day average, relative strength against QQQ). Each one lowered the average trade; all three together turned it negative.
- The rule wins about one time in three, with a negative median. It depends on a few large winners, so runs of small losses are normal and are not a reason to change it.
- The size of the stop (5% to 12%) barely matters. The exit on the 50-day average does the work. Switching to a 20-day exit raised the win rate to 38% and cut the average trade nearly in half.

### Buying dips in the core does not beat holding it (2026-10-22)

Core rule: one third at 8%, 16% and 24% below the highest close of the last N days, against buy and hold, averaged over ten quarterly start dates.

| N | Rule | Buy and hold | Gap |
|---|---|---|---|
| 20 | +50.1% | +78.7% | -28.6 |
| 60 | +66.9% | +78.7% | -11.8 |
| 120 | +68.1% | +78.7% | -10.6 |
| 252 | +67.2% | +78.7% | -11.5 |

Waiting for a drop leaves cash idle. Starting with a base third and adding at 8% and 16% closed about half the gap (+72.3%) and is the live rule. The honest reading is that staged entry is a risk choice, not a source of return.

### A breakout that fails before the open is not worth chasing (2026-12-05)

611 satellite entries, grouped by what the price did before the next open.

| Group | Trades | Win rate | Average | Median |
|---|---|---|---|---|
| Closed less than 1% above the average | 283 | 30% | +1.6% | -1.3% |
| 1% to 3% above | 239 | 34% | +4.2% | -1.8% |
| 3% or more above | 89 | 31% | +4.8% | -3.6% |
| Next open back under the average | 107 | 33% | +0.75% | -1.0% |
| Next open still above | 504 | 32% | +3.6% | -1.8% |

- Skipping "marginal" breakouts (under 3%) would have thrown away most of the total gain. Not adopted.
- Skipping entries that open back under the average keeps about 96% of the total gain and lifts the average trade from +3.1% to +3.6%. Adopted, and later moved from the prompt into code.

### Sizing down before an event is a smaller position, not timing (2026-12-12)

In its first weeks the agent sized three core batches at 0.6x to 0.8x, each time citing a central-bank meeting or an inflation print. The review tested that habit: four core names, monthly start dates from 2018-06 to 2025-10, held 252 days.

| Variant | Average return | Worst | Average invested | Against fixed 1.0x |
|---|---|---|---|---|
| Fixed 1.0x | +25.7% | -31.4% | 90% | |
| 0.5x before the company's earnings | +25.6% | -31.4% | 89% | -0.03 |
| 0.5x before earnings or a Fed meeting | +23.6% | -27.6% | 80% | -2.0 |
| 0.7x when an event is near or price is under its 20-day average | +20.6% | -22.7% | 70% | -5.1 |
| 1.5x on the dip batches | +26.8% | -32.1% | 95% | +1.1 |
| Wait until the event has passed, same size | +26.7% | -29.3% | 90% | +1.0 |

- Every sized-down variant lost in rising periods, won in falling ones and held less. That is lower exposure, and it can be had more simply.
- "Wait until after the event" looked good, but 85% of its gain came from one stretch (the 2020 crash). Without it the gain is +0.17%. Not adopted.
- Rule since 2026-12-12: full-size batches by default. "An event is coming" and "it may fall further" are not accepted reasons. To be re-examined after 20 core buys.

## From live trading (2026-10-22 to 2026-12-22; small samples, no conclusions drawn)

### Withheld and missed signals are kept on a ledger

| Date | Signal | Why it was not taken | What taking it would have done |
|---|---|---|---|
| 10-29 | MU breakout | Pre-market price back under the average | Out the next day at about -3%; the stock fell 33% over the next 20 days |
| 11-10 | TTWO idea | Price-check bug rejected the order | Bought a day later, 3.9% higher |
| 11-18 | MSFT core batch | Same bug | Bought a day later, 1.6% higher |
| 11-23 | QQQ core batch | Model unreachable | Bought two days later, 1.2% lower (luck) |
| 12-02 | AVGO breakout | Pre-market price back under the average | Out five days later at about -6.5% |
| 12-18 | AMD, ORCL breakouts | Pre-market price back under the average | Open |

The failed-breakout rule was right on its first two live cases. The larger lesson from the first row is about the exit: without the 50-day rule that position would have been down a third.

### Satellites

- Four closed trades, four losses. The first three were entered in the week of a central-bank meeting and their own earnings and were out within three days. That led to the earnings blackout.
- For six weeks afterwards all eight names stayed under their 50-day averages, so the rule kept the account out of four sharp falls. Staying out is the rule working, even though it produces no trades to count.
- One open position, entered on 2026-12-18 after earnings.
- n = 4 is far short of 20. No rule change.

### Core and cash

- About 31% of the account is in cash, a result of staged core entries and empty satellite slots.
- The account's lead over QQQ is that cash. Against QQQ held at the account's own invested share it is about 2 points behind (to 12-22): what it bought did worse than the index. In a rising market the cash becomes a drag as well.
- An earlier version of this note said a blend of 59% QQQ and 41% cash "would have done the same". The 59% was a guess (the account had averaged 52% invested), and the comparison put the account's pre-market value against QQQ's previous close. Lesson: mark the benchmark when the account is marked, and take its weights from the account's own record ([decision 17](decisions.md)).
- Where the loss came from, to 12-22, on a starting equity of about $981,000 (open positions at the broker's mark, closed ones at their sell limits, so the total is within about $1,300 of the account's):

  | Sleeve | Profit and loss | Note |
  |---|---|---|
  | Core (QQQ, SMH, MSFT, AAPL) | about -$36,400 | the semiconductor ETF alone is -$30,600 |
  | Satellites | about -$11,400 | four closed trades at -5% to -12%, one open |
  | Defensive (XLE, XLV, BRK.B) | about -$700 | |
  | Idea | about -$300 | one trade, closed at about -4% |
- One core ETF was bought in three batches within two days because it was already 12% off its high at the start. Fixed with one batch per ticker per day.
- A shadow book that compared "fixed rules" with "the agent's sizing" showed the agent behind. Most of the difference was bookkeeping: the shadow book filled at the previous close, the real one at the pre-market price. Both books must use the same fill price or the comparison is biased.

### Defensive sleeve

Three positions at 5% each. After eight weeks one was up 6.6%, one flat and the energy ETF down 12.3%. Energy follows oil and geopolitics; it did not behave as a cushion. Not changed yet: the sleeve rebalances quarterly by rule and one period is not evidence.

### Idea sleeve

One idea so far: a game publisher ahead of a major release. It was bought after an earnings jump of 8% and sold on the release date for a loss of about 3.8%. Note for next time: enter before the run-up or not at all, and write the exit rule before entering.

## Paper experiments

### Options around earnings (2026-12-16 to 12-18, quotes only, one contract each)

The stock closed at 801.79, ran to 859.81 before earnings and closed at 806.37 after: two days, net +0.6%.

| Position | Before | After | Result |
|---|---|---|---|
| At-the-money straddle expiring that week | 63.9 (implying a move of about 8%) | 6.5 | -90% |
| Call expiring a month later | 69.2 | 56.5 | -18% |

- A straddle needs the price to end far from the strike. Moving 7% up and 6% back down pays nothing.
- The longer call lost 18% on an unchanged stock. Implied volatility fell 12.5 points; at a vega of about 0.9 that is roughly 11 of the 12.7 lost. Buying options before earnings means paying a volatility premium that disappears once the event has passed.
- Data note: option quotes captured after the close were unusable (crossed bid and ask, stale last prices), so the entry used the prior close. Future option experiments snapshot during the session.
- n = 1. It shows the mechanism, not the odds.

### "Good earnings, sold off anyway" is not a dip to buy (2026-10-23 to 2026-12-11)

Two paper baskets of six stocks, against QQQ.

| Basket | 10 days | 20 days | To date | Worst drawdown |
|---|---|---|---|---|
| Beat earnings and fell | -8.4% | -15.6% | -8.2% | -24.0% |
| Strong defensives | -2.2% | -3.6% | -3.0% | -11.3% |
| QQQ | -6.9% | -13.6% | -9.1% | -16.1% |

Five of the six "beat and fell" names lost more. In the defensive basket the one refiner lost 23.7% and the other five were about flat: consumer staples cushioned, energy did not. One period, six names each, chosen by hand.

## Operating lessons

The failures of the system itself, and what each one changed, are in the README under "Running unattended".
