# Trading Agent — LLM-assisted paper-trading system (Python)

[![CI](https://github.com/RighTOtop/trading-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/RighTOtop/trading-agent/actions/workflows/ci.yml)

An unattended US-equities research and **paper-trading** agent. Every weekday it pulls data from several public APIs, has an LLM (Claude) propose trades as structured JSON, validates every proposal against hard-coded risk rules in Python, places orders on a **simulated** brokerage account only, and publishes an HTML daily brief.

> Safety first: the order path is locked to `TrdEnv.SIMULATE` with an `assert`. Real-money accounts are read-only by design. No API keys live in this repo (`.env` is git-ignored).

## Try it in 60 seconds (no account, no API keys)

```bash
pip install pandas numpy
python demo.py
```

It replays a real trading day (a pre-trade snapshot of the paper account on 2026-12-07) through the same risk gate the live agent uses. It runs two decisions: the order Claude actually proposed that day, and a deliberately bad one that is oversized, off-signal, chasing price, uses an unknown ticker and sells more than it holds.

```
=== Real decision from Claude, 2026-12-07 ===
  ACCEPTED      BUY      40 US.MSFT    @ 454.26   [core]

=== Adversarial decision ===
  REJECTED      SELL   5000 US.XLE     @ 63.0     -> sell quantity exceeds position
  REJECTED      BUY     500 US.NVDA    @ 133.5    -> satellite buy without a breakout signal
  REJECTED      BUY     200 US.MSFT    @ 454.26   -> size multiplier outside 0.5x-1.5x
  REJECTED      BUY      50 US.QQQ     @ 680.0    -> buy limit more than 0.5% above market
  REJECTED      BUY     100 US.GME     @ 25.0     -> ticker not in the strategy universe
  REJECTED      BUY     1.5 US.AAPL    @ 346.0    -> invalid side / quantity / price
```

## Architecture

```mermaid
flowchart LR
  A[Market data<br/>moomoo OpenD] --> D[Signal engine<br/>Python]
  B[News & analysts<br/>Finnhub] --> C[Context builder<br/>agent_context.py]
  E[Macro<br/>FRED / Alpha Vantage / Polymarket] --> C
  F[SEC filings<br/>EDGAR] --> C
  D --> G[Input JSON]
  C --> G
  G --> H[Claude<br/>decision JSON only]
  H --> I{Risk validator<br/>run_agent.py}
  I -- pass --> J[Paper account orders]
  I -- reject --> K[Logged with reason]
  J --> L[Logs + daily HTML brief]
  K --> L
```

## What it does

| Part | Files | What happens |
|---|---|---|
| Data layer | `market_overview.py`, `market_scan.py`, `news_fetch.py`, `analyst_fetch.py`, `macro_earnings.py`, `macro_odds.py`, `price_levels.py`, `value_scan.py`, `event_watch.py`, `sec_filings.py` | Quotes and K-lines (moomoo OpenD), company news and analyst ratings (Finnhub), earnings calendar (Alpha Vantage), rates/CPI/VIX (FRED), SEC 8-K and insider trades (EDGAR), global event heat (GDELT), prediction-market odds (Polymarket). Each script writes a `report_*.txt/json` file. |
| Daily brief | `daily_brief.py`, `make_brief.py` | Merges the reports, asks Claude (`claude -p`, no tools) for a structured JSON analysis, renders an HTML brief and a Windows notification. |
| Paper-trading agent | `run_agent.py`, `agent_context.py`, `CLAUDE.md` | Python computes signals → Claude returns a decision JSON → code checks position limits, limit-price bands, option rules, earnings blackout and drawdown → orders go to the paper account only → everything is logged. |
| Backtest | `fetch_history*.py`, `backtest_v02.py` | Compares strategy versions against buy-and-hold QQQ / SPY. |
| MCP server | `edgar_mcp.py` | Exposes SEC EDGAR filings as an MCP server for Claude Code. |

## Design choices

- **The LLM proposes, code disposes.** Claude never touches the broker. It only outputs JSON; `run_agent.py` rejects anything outside the limits (single stock ≤10%, options ≤5%, satellite stop-loss 8%, new positions paused at 15% drawdown, limit orders only, max 8 orders per run).
- **Signals are computed in Python, not by the LLM**, so every trade traces back to a rule. The LLM's job is judgement: whether to act and how much, with a written reason that must cite data.
- **Shadow book.** The agent keeps a second ledger of the old fixed-size rule, so LLM position sizing can be compared against a mechanical baseline before either is kept.
- **Files over chat.** Every step writes its output to a file, so runs are reproducible and easy to debug.

## Live results (paper account, since 2026-10-21)

![Live paper account vs QQQ and a 59/41 QQQ-cash blend](docs/performance.png)

| | Return | Max drawdown |
|---|---|---|
| Paper agent | -7.1% | -8.8% |
| QQQ buy & hold | -11.7% | -16.1% |
| 59% QQQ + 41% cash | -6.9% | -9.5% |

The agent has been trading a simulated account unattended every weekday since 21 October 2026. It is ahead of QQQ by about 5 points with half the drawdown, but it is level with a blend of 59% QQQ and 41% cash, which is roughly how invested it has been. So far the edge comes from holding cash during a falling market, not from stock picking or timing. The sample is 29 trading days, too short to claim more.

Data: [`docs/performance.csv`](docs/performance.csv), produced by [`tools/perf_report.py`](tools/perf_report.py) from the agent's own pre-trade snapshots (equity and the QQQ close of the same bar, both indexed to 100).

## Backtest (2018-03 → 2026-10, 2,156 trading days)

| Strategy | Total return | CAGR | Max drawdown | Sharpe |
|---|---|---|---|---|
| QQQ buy & hold | +372% | 19.8% | -35.1% | 0.88 |
| SPY buy & hold | +231% | 15.0% | -33.7% | 0.83 |
| v0.1 (core + satellite) | +471% | 22.5% | -33.0% | 1.00 |
| **v0.2b (live config: + 15% defensive, tech ≤75%)** | +475% | 22.6% | **-26.8%** | 1.06 |

Main lesson: adding a 15% defensive sleeve and a 75% tech cap cut the maximum drawdown by about 6 percentage points for almost the same return, and the 2022 loss from -29% to -23%.

**Honest caveat:** the satellite stock list was picked with hindsight (today's AI winners), so absolute returns are inflated. The useful signal is the *relative* difference between versions and the drawdown change.

## Setup

1. Python 3.13, then `pip install -r requirements.txt`.
2. Install and log in to moomoo OpenD (`127.0.0.1:11111`).
3. Copy `.env.example` to `.env` and add your API keys.
4. Copy `config.example.json` to `config.json`; set your watchlist and paper account id.
5. Try `python test_finnhub.py`, then `python run_agent.py --no-claude` (data and signals only, no orders).

`python run_agent.py --dry-run` asks Claude for a decision without placing orders.

## Tests

```bash
pip install pandas numpy -r requirements-dev.txt
pytest -q
```

The tests need no broker connection, OpenD or API keys: the moomoo SDK and the private config are stubbed. Most of them pin down the risk validator, the hard gate between the LLM and the broker. Each limit has a test that an order breaking it is rejected: order shape, core batch rules, the 0.5% limit-price band, the 10% single-stock cap, the 75% tech cap, the 5% cash floor, the 15% drawdown pause and the option limits. Another checks that a stop-loss the LLM forgets is added by code. CI runs ruff, pytest and a gitleaks secret scan on every push.

## Stack

Python 3.13 · pandas · numpy · moomoo OpenAPI · REST APIs (Finnhub, FRED, Alpha Vantage, SEC EDGAR, GDELT, Polymarket) · Claude Code (headless `claude -p`) · MCP · Windows Task Scheduler

## Notes

Built with heavy use of AI coding tools (Claude Code). I designed the system, the rules and the risk limits, and I am working through each module so I can read, change and debug it myself. Code comments are partly in Chinese. Not financial advice.

## License

MIT
