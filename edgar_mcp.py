"""
EdgarTools MCP 启动器（由 .mcp.json 调用，只读 SEC 数据，不涉及交易）
从 .env 的 SEC_USER_AGENT 读取身份，设为 EDGAR_IDENTITY（SEC 要求），身份不写进配置文件。
"""
import os
from pathlib import Path

ENV = Path(__file__).with_name(".env")
if not os.environ.get("EDGAR_IDENTITY") and ENV.exists():
    for line in ENV.read_text(encoding="utf-8").splitlines():
        k, _, v = line.partition("=")
        if k.strip() == "SEC_USER_AGENT" and v.strip():
            os.environ["EDGAR_IDENTITY"] = v.strip().strip('"').strip("'")
            break

from edgar.ai.mcp import main

main()
