# Trading Agent — LLM-assisted paper-trading system (Python)

An unattended US-equities research and **paper-trading** agent. Every weekday it pulls data from several public APIs, has an LLM (Claude) propose trades as structured JSON, validates every proposal against hard-coded risk rules in Python, places orders on a **simulated** brokerage account only, and publishes an HTML daily brief.

> Safety first: the order path is locked to `TrdEnv.SIMULATE` with an `assert`. Real-money accounts are read-only by design. No API keys live in this repo (`.env` is git-ignored).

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

## Results (backtest, 2018-03 → 2026-10, 2,156 trading days)

| Strategy | Total return | CAGR | Max drawdown | Sharpe |
|---|---|---|---|---|
| QQQ buy & hold | +372% | 19.8% | -35.1% | 0.88 |
| SPY buy & hold | +231% | 15.0% | -33.7% | 0.83 |
| v0.1 (core + satellite) | +471% | 22.5% | -33.0% | 1.00 |
| **v0.2b (live config: + 15% defensive, tech ≤75%)** | +475% | 22.6% | **-26.8%** | 1.06 |

Main lesson: adding a 15% defensive sleeve and a 75% tech cap cut the maximum drawdown by about 6 percentage points for almost the same return, and the 2022 loss from -29% to -23%.

**Honest caveat:** the satellite stock list was picked with hindsight (today's AI winners), so absolute returns are inflated. The useful signal is the *relative* difference between versions and the drawdown change. The paper account has been trading the strategy automatically since October 2026; that track record is still too short to judge.

## Setup

1. Python 3.13, then `pip install -r requirements.txt`.
2. Install and log in to moomoo OpenD (`127.0.0.1:11111`).
3. Copy `.env.example` to `.env` and add your API keys.
4. Copy `config.example.json` to `config.json`; set your watchlist and paper account id.
5. Try `python test_finnhub.py`, then `python run_agent.py --no-claude` (data and signals only, no orders).

`python run_agent.py --dry-run` asks Claude for a decision without placing orders.

## Stack

Python 3.13 · pandas · numpy · moomoo OpenAPI · REST APIs (Finnhub, FRED, Alpha Vantage, SEC EDGAR, GDELT, Polymarket) · Claude Code (headless `claude -p`) · MCP · Windows Task Scheduler

## Notes

Built with heavy use of AI coding tools (Claude Code). I designed the system, the rules and the risk limits, and I am working through each module so I can read, change and debug it myself. Code comments are partly in Chinese. Not financial advice.

## License

MIT
