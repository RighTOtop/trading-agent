# Strategy rules

The rules the paper account trades by. They are deliberately simple: the project is about running an agent safely, and a strategy that fits on a page can be checked by code. Parameters live in [`trading_agent/paper/params.py`](../trading_agent/paper/params.py); the evidence for each is in [`lessons.md`](lessons.md).

## Sleeves

| Sleeve | Target | What | Entry | Exit |
|---|---|---|---|---|
| Core | 60% | QQQ 20%, SMH 20%, MSFT 10%, AAPL 10% | Three batches of one third each: a base batch, then one at 8% and one at 16% below the highest close of the last 60 days. One batch per ticker per day | None. Held |
| Satellite | up to 30% | Eight large AI-related stocks, 6% each | A daily close that crosses above the 50-day average | A close below the 50-day average, or 8% under cost. Sold by code |
| Defensive | 15% | XLE, XLV, BRK.B at 5% each | Opened by code | Rebalanced by code on the first run of a quarter, only if more than 20% off target |
| Idea | up to 5% | Single test positions the owner approved by name, each capped (2%) | While the idea is open | When the idea is marked ended. Sold by code |
| Options | up to 5% | Calls on a satellite with a live breakout, from a list the program offers | At most 1% a trade, at least 30 days to expiry, not above the ask | Model's decision, within the limits |

## What the model decides

- Whether to take a signal that is on the table, and for core batches how large (0.5x to 1.5x of the standard batch, with a written reason).
- The limit price, inside a 0.5% band around the pre-market price.
- Whether to use an option instead of shares for a satellite entry.
- Nothing else. It cannot create a signal, change a weight or skip an exit.

## What code decides before the model is asked

- **Earnings blackout** (2026-10-29). No new satellite position within 2 trading days of that company's earnings; the signal is released once afterwards if the price is still above the average. A core base batch waits if earnings are within 5 trading days; the dip batches do not.
- **Failed breakout** (2026-12-05). A breakout whose pre-market price is back under the 50-day average is withdrawn.
- **Drawdown pause.** At 15% below the account's peak equity, no new positions. Sells continue.

## Hard limits (the risk gate)

| Limit | Value |
|---|---|
| Single stock | 10% of equity |
| Single ETF | 25% |
| Technology (core, satellites and their options) | 75%, applied to satellite and option buys |
| Cash | at least 5% after every order |
| Options | 1% a trade, 5% in total, at least 30 days to expiry |
| Ideas | each within its own cap, 5% in total |
| Limit price | within 0.5% of the reference price |
| Orders | at most 8 from the model per run |

## Versions

- **v0.1 (2026-10-21).** Core and satellite. Satellite entries needed above-average volume.
- **2026-10-27.** Volume filter removed: in the backtest every stricter filter made results worse.
- **v0.2 (2026-10-27).** Defensive sleeve and the technology cap: about the same return in the long backtest, worst drawdown 6 to 7 points smaller.
- **2026-10-29.** Earnings blackout, after the first three satellite entries were made into an earnings week and all three were out at a loss within three days.
- **2026-11-19.** Limit checks moved to the pre-market price.
- **2026-12-05.** Failed-breakout rule.
- **2026-12-12.** Core batches default to full size; "an event is coming" is no longer accepted as a reason to size down.

## Known weaknesses

- The stock lists were chosen in 2026 from companies that had already done well. Backtests on them overstate what the rules would have earned.
- The core sleeve has no exit. It is a decision to hold through drawdowns. At the start of December one core ETF accounted for about two thirds of the account's loss: it was already 12% off its high when the account opened, so all three batches were bought within two days. That is why a ticker now gets at most one batch a day.
- A defensive task the model takes up with an order the gate then rejects waits for the next run. Code completes exits on its own; it does not complete buys. Seen once in the history replay (10-28).
- There is no market-holiday calendar. On 2026-11-26 (Thanksgiving) the agent ran, valued the account and placed nothing; had a signal been due, its order would have waited at the broker for the next session.
- Trend entries win about one time in three and rely on a few large winners. Four closed trades, all losses, is inside what the backtest says to expect, and is also not evidence that the rule works live.
