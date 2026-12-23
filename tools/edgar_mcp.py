"""Launcher for the EdgarTools MCP server (read-only SEC data; nothing to do with trading).

Used from an interactive Claude Code session via .mcp.json. Reads SEC_USER_AGENT from the workspace .env and
passes it on as EDGAR_IDENTITY, so the identity the SEC asks for never sits in a config file.
"""
import os
from pathlib import Path

ENV = Path(os.environ.get("TRADING_AGENT_HOME") or Path.cwd()) / ".env"
if not os.environ.get("EDGAR_IDENTITY") and ENV.exists():
    for line in ENV.read_text(encoding="utf-8").splitlines():
        k, _, v = line.partition("=")
        if k.strip() == "SEC_USER_AGENT" and v.strip():
            os.environ["EDGAR_IDENTITY"] = v.strip().strip('"').strip("'")
            break

from edgar.ai.mcp import main

main()
