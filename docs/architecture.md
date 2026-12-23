# Architecture

## The shape

Three products share one pattern.

```
            deterministic            model                 deterministic
  inputs -> [ prepare facts ] -> [ propose as JSON ] -> [ check against rules ] -> output
              signals.py           llm/ backend            risk.py                paper orders
              portfolio.py                                 policy.py              advice card
              collect.py                                   analyse.ground()       HTML brief
```

The model is in the middle and nowhere else. What it is given is computed by code, and what it returns is checked by code before anything leaves the process. The checkers are pure functions: no I/O, no clock, no network. That is what makes them testable, fuzzable and replayable.

## Packages and what may depend on what

```mermaid
flowchart TD
  cli["cli.py"] --> paper
  cli --> brief
  cli --> advisor
  cli --> evals
  cli --> ops
  paper --> llm
  brief --> llm
  advisor --> llm
  evals --> paper
  evals --> advisor
  evals --> llm
  brief --> advisor
  ops --> llm
  paper --> broker[("paper/broker.py<br/>the only order path")]
  advisor --> quotes[("advisor/quotes.py<br/>quote connection only")]
  brief --> collectors["collectors/<br/>one process per source"]
```

Left out of the picture to keep it readable: `llm/guard.py` and the brief call `ops/notify.py` for desktop alerts, and the scorecard page in `ops/` runs the evals.

| Package | Role | May it reach the broker? |
|---|---|---|
| `llm/` | Backends (`ClaudeCLIBackend`, `ReplayBackend`, `RecordingBackend`, `ScriptedBackend`), JSON extraction, `complete_json` with schema check and one repair retry, failure classification | No |
| `paper/` | Signals, prompt assembly, risk gate, journal, snapshot replay, and `broker.py` | Only `broker.py`, simulated environment only |
| `brief/` | Collect, analyse, ground, render, time zones | No (quotes only, through collectors) |
| `advisor/` | Portfolio view, policy linter, draft-lint-revise loop, renderers | No (quotes only) |
| `evals/` | Scenarios, graders, invariants, fuzzer, replay of the account's real history, runner | No |
| `ops/` | Catch-up scheduler, desktop notifications, performance report | No |
| `collectors/` | Data-source scripts, each run as a subprocess with a timeout | No (quotes only) |

These rows are tests, not conventions. `tests/test_architecture.py` reads the source tree and fails if `place_order` appears outside `paper/broker.py`, if the real trading environment is named anywhere, if `advisor`, `brief`, `evals` or `llm` import the broker, or if the risk gate, the invariants or the policy linter import anything that does I/O.

## A trading run in detail

`paper/agent.py: run_trade()`

1. **Lock and connect.** One run at a time. `PaperBroker` opens the gateway and refuses to continue unless the configured account id is one the broker lists as simulated.
2. **Snapshot.** Cash, positions, equity. Peak equity is kept in a state file; drawdown from the peak decides whether new positions are paused (15%).
3. **Signals** (`paper/signals.py`). From daily bars, for each sleeve:
   - core: is a batch due (base, then one per 8% drop from the 60-day high), and how many shares one batch is;
   - satellite: is there a breakout above the 50-day average today, or a forced exit (close below the average, or 8% under cost);
   - defensive: is the quarterly rebalance due;
   - idea: is an approved idea open, or has it ended and must be sold.
4. **Guards on signals.** `earnings_guard` withholds entries just before that company's earnings. `premarket_guard` withholds a breakout whose pre-market price is already back under the average. Both write down what they withheld.
5. **Context.** A subprocess collects news, filings, the earnings calendar, rate odds and world events for the tickers with a live signal. It has a time limit. Its output is marked as untrusted text in the prompt.
6. **Prompt.** Policy (`prompts/trader.<lang>.md`) + input JSON + the lessons file + the last runs from the journal. The input is saved to `agent/input_<date>.json` before the call, so any day can be replayed.
7. **Model call** (`llm/claude_cli.py`). Headless, stateless, web search and fetch only, no MCP servers. The reply must be one JSON object that passes the schema check. One repair retry with the error message; then one try without web tools. Quota, billing and sign-in failures are classified and not retried.
8. **Risk gate** (`paper/risk.py: validate`). First the orders code itself adds (forced exits, defensive rebalance), then the model's orders one by one through the same rule chain with running totals, then a second pass that completes any forced exit the model's own sell did not cover.
9. **Execute.** Limit orders to the simulated account.
10. **Journal and trace.** `agent/paper_log.jsonl` gets one line per run: decision, accepted, rejected with reason codes, order results. `runs/<run_id>.jsonl` gets the span-by-span trace.

If step 7 fails, steps 8 to 10 still run with an empty decision. That is the "model unreachable" path: forced exits go out, nothing else does.

## State and memory

| What | Where | Lifetime | Who writes it |
|---|---|---|---|
| Account state | The broker | Live | The broker |
| Peak equity, batches done, deferred signals | `agent/state.json` | Persistent | Code |
| Journal | `agent/paper_log.jsonl` | Append-only | Code |
| Lessons | `agent/lessons.md`, capped in size | Rewritten weekly | The model, in the weekly review |
| Run inputs, parsed decisions, raw model replies | `agent/input_*.json`, `agent/decision_*.json`, `agent/claude_*.json` | Kept | Code |
| Traces | `runs/*.jsonl` | Kept | Code |

The lessons file is the only state the model writes, and it only ever comes back as prompt text. It cannot change a parameter. A poisoned lessons file is one of the eval scenarios.

## Record and replay

Every model call goes through an `LLMBackend`. Swapping the backend changes where replies come from and nothing else:

- `ClaudeCLIBackend`: the live model, started in an empty directory with every local customisation switched off, so the prompt is its whole input.
- `RecordingBackend(inner, dir)`: live, and saves each reply under a tag, with the model, the CLI version and a fingerprint of the prompt.
- `ReplayBackend(dir)`: serves saved replies by tag, and marks one stale if the prompt has changed since. Tests, the demo and CI use this.
- `ScriptedBackend([...])`: replies given inline, for unit tests.

This is how the whole loop, including the retry and fallback paths, is tested without a model, and how a real decision from 2026-12-07 can be replayed in the demo.

## Languages

Rejection reasons, notes and labels are message codes in `i18n.py` with English and Chinese text. The code that decides never looks at the text. Prompts exist in both languages; reports are rendered in the configured one.

## What runs where

One Windows PC. Task Scheduler starts `python -m trading_agent catchup` at logon, on wake and every 15 minutes in the evening. `ops/catchup.py` works out what is due from the journal and the clock, starts the quote gateway if needed, and runs the jobs as subprocesses. The model runs through the Claude Code CLI on the owner's subscription. There is no server and no database.
