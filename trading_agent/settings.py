"""Workspace and personal configuration.

The *workspace* is the folder the agent runs in. It holds everything that must
never be committed: `config.json` (watchlist, paper account id), `.env` (API
keys), and the run output (`agent/`, `briefs/`, `report_*`). It defaults to the
current directory; set TRADING_AGENT_HOME to point somewhere else.

Nothing here opens a network or broker connection, so importing it is always
safe (tests, demo, CI).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
HOME = Path(os.environ.get("TRADING_AGENT_HOME") or Path.cwd()).resolve()

AGENT_DIR = HOME / "agent"          # paper-trading state, logs, raw LLM envelopes
BRIEFS_DIR = HOME / "briefs"        # dated HTML briefs
RUNS_DIR = HOME / "runs"            # one trace file per run (see tracing.py)
LIVE_DIR = HOME / "live"            # scheduler log, lock files, Claude status
# The secrets file. A second workspace (one kept for eval recordings, say) points here at the first one's
# file instead of holding a copy of the keys.
ENV_FILE = Path(os.environ.get("TRADING_AGENT_ENV_FILE") or HOME / ".env")


def _load_config() -> dict:
    try:
        with open(HOME / "config.json", encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


CFG = _load_config()

LANG = CFG.get("lang", "en")                                        # "en" or "zh": LLM output and UI text
HOLDINGS = CFG.get("holdings", ["AAPL", "MSFT", "NVDA"])            # watchlist for the news/price collectors
KEYWORDS = CFG.get("news_keywords", {})                             # per-ticker relevance filter for news
PAPER_ACC_ID = int(CFG.get("paper_acc_id", 0))                      # simulated account id (never a real one)
FORBIDDEN_ACC = set(CFG.get("forbidden_acc_ids", []))               # accounts the agent must never touch
LOCAL_TZ = CFG.get("timezone", "Australia/Melbourne")               # the owner's clock; schedules use it
CLAUDE_BIN = CFG.get("claude_bin") or str(Path.home() / ".local" / "bin" / ("claude.exe" if os.name == "nt" else "claude"))
CLAUDE_MODEL = CFG.get("claude_model", "sonnet")
OPEND_HOST, OPEND_PORT = CFG.get("opend_host", "127.0.0.1"), int(CFG.get("opend_port", 11111))


def env_key(name: str) -> str | None:
    """Read one key from the environment, else from the secrets file. Values are never logged or returned in errors."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        with open(ENV_FILE, encoding="utf-8-sig") as f:        # utf-8-sig: PowerShell writes a BOM
            for line in f:
                k, _, v = line.strip().partition("=")
                if k.strip() == name and v.strip():
                    return v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return None


def prompt(name: str, lang: str | None = None) -> str:
    """Load a prompt template, e.g. prompt("trader") -> prompts/trader.en.md."""
    lang = lang or LANG
    path = PACKAGE_DIR / "prompts" / f"{name}.{lang}.md"
    if not path.exists():
        path = PACKAGE_DIR / "prompts" / f"{name}.en.md"
    return path.read_text(encoding="utf-8")


def fixture(*parts: str) -> Path:
    """Path of a recorded fixture shipped with the package (demo and evals)."""
    return PACKAGE_DIR.joinpath("fixtures", *parts)


def child_env() -> dict:
    """Environment for the collectors and scheduled jobs this package starts as separate processes:
    UTF-8 output, the same workspace, and the package importable even when it is not pip-installed."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", TRADING_AGENT_HOME=str(HOME))
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(PACKAGE_DIR.parent), env.get("PYTHONPATH")]))
    return env
