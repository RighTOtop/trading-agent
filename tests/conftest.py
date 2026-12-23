"""Test setup. Every test runs offline: no broker, no network, no model, no API keys.

The workspace (where the agent would keep config.json, .env and its run output) is
pointed at a throwaway folder before the package is imported.
"""
import os
import sys
import tempfile
from pathlib import Path

_WORKSPACE = tempfile.mkdtemp(prefix="trading_agent_tests_")
os.environ["TRADING_AGENT_HOME"] = _WORKSPACE
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from trading_agent import settings  # noqa: E402


@pytest.fixture(autouse=True)
def _english(monkeypatch):
    monkeypatch.setattr(settings, "LANG", "en")


@pytest.fixture(autouse=True)
def _no_installed_cli(monkeypatch):
    """Tests never ask the machine which Claude CLI it has; a test that cares sets its own answer."""
    from trading_agent.llm import claude_cli
    monkeypatch.setattr(claude_cli, "cli_info", lambda binary: (None, False))


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """A fresh workspace per test: settings paths point into tmp_path."""
    monkeypatch.setattr(settings, "HOME", tmp_path)
    monkeypatch.setattr(settings, "AGENT_DIR", tmp_path / "agent")
    monkeypatch.setattr(settings, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(settings, "LIVE_DIR", tmp_path / "live")
    monkeypatch.setattr(settings, "BRIEFS_DIR", tmp_path / "briefs")
    monkeypatch.setattr(settings, "ENV_FILE", tmp_path / ".env")
    return tmp_path
