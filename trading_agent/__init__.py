"""trading-agent: an unattended LLM agent for US-equities research and paper trading.

The package is split by responsibility:

    llm/        talk to the model (headless Claude Code, or recorded replays)
    paper/      signals -> LLM decision -> risk gate -> simulated broker -> journal
    brief/      collect market data -> LLM analysis -> HTML daily brief
    advisor/    read-only portfolio advice with a policy linter (no order path)
    evals/      scenario suite: does the model behave, and is it contained if not; fuzzer; replay of real history
    ops/        self-healing scheduler, failure alerts, performance report, public scorecard page
    collectors/ one small script per data source (each writes a report file)

Start with `python -m trading_agent demo` (no account, keys or network needed).
"""
__version__ = "0.3.0"
