"""Data collectors: one small program per source, each writing a report file into the workspace.

    python -m trading_agent.collectors.<name>

They are run as separate processes with a timeout (brief/collect.py, paper/agent.py), so a slow or failing
API costs one section of context and nothing else. Each writes `report_<name>.txt` for the prompt and, where
the page needs numbers, `report_<name>.json`. Keys are read from `.env` in the workspace.

These are the oldest files in the project and are kept close to how they run in production: the text reports
are written in Chinese, the owner's language. They are compile-checked in CI but not unit-tested, because all
they do is call third-party APIs.
"""
