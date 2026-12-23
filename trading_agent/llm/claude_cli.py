"""Live backend: headless Claude Code (`claude -p`).

Why the CLI and not the HTTP API: it runs on the owner's existing Claude
subscription, so unattended runs cost nothing extra, and it brings web search
with it. The price is a subprocess and a JSON envelope to unwrap.

The flags are the safety-relevant part:

    --tools ""              no tools at all (brief, review, advisor)
    --tools WebSearch,...   trading decisions may look things up, nothing else
    --strict-mcp-config     load no MCP servers, even if the machine has a broker
                            MCP installed that is able to place orders
    --no-session-persistence, --permission-prompts none
                            stateless and never waits for a human
    --safe-mode             load no CLAUDE.md, memory, hooks, plugins or skills
                            (added when the installed CLI has the flag)

So the model cannot read files, run code or reach a broker. Its only output is
text, which the caller parses and then validates.

The process also starts in an empty temporary directory, not in the workspace.
Claude Code reads instruction files from its working directory and from the
owner's profile; a trading model that picked those up would be answering to a
prompt nobody reviewed, and an eval recorded on one machine would not describe
the model on another. With both measures the prompt is the whole input, and what
the evals record is what runs at night.
"""
from __future__ import annotations

import datetime as dt
import functools
import json
import subprocess
import tempfile
import time
from pathlib import Path

from .. import settings
from . import guard
from .base import LLMResult

WEB_TOOLS = "WebSearch,WebFetch"
SAFE_MODE = "--safe-mode"


@functools.cache
def cli_info(binary: str) -> tuple[str | None, bool]:
    """(version, has --safe-mode) of the installed CLI, asked once per process. Not installed: (None, False)."""
    def ask(flag: str) -> str:
        try:
            r = subprocess.run([binary, flag], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        except (OSError, subprocess.SubprocessError):
            return ""
        return (r.stdout or "") + (r.stderr or "")
    version = (ask("--version").split() or [None])[0]
    return version, SAFE_MODE in ask("--help")


class ClaudeCLIBackend:
    name = "claude-cli"

    def __init__(self, model: str | None = None, raw_dir=None, timeout: int = 600, source: str = "agent"):
        self.model = model or settings.CLAUDE_MODEL
        self.raw_dir = Path(raw_dir) if raw_dir else settings.AGENT_DIR
        self.timeout, self.source = timeout, source
        self.stamp = f"{dt.datetime.now():%Y%m%d_%H%M}"

    def command(self, web: bool) -> list[str]:
        cmd = [settings.CLAUDE_BIN, "-p", "--output-format", "json", "--tools", WEB_TOOLS if web else "",
               "--model", self.model, "--no-session-persistence", "--permission-prompts", "none",
               "--strict-mcp-config"]
        if web:
            cmd += ["--allowedTools", WEB_TOOLS]
        if cli_info(settings.CLAUDE_BIN)[1]:
            cmd.append(SAFE_MODE)
        return cmd

    def isolation(self) -> str:
        """How the model process is kept from reading anything but the prompt; saved with every reply."""
        return "empty directory" + (f", {SAFE_MODE}" if cli_info(settings.CLAUDE_BIN)[1] else "")

    def complete(self, prompt: str, *, tag: str, web: bool = False) -> LLMResult:
        t0 = time.time()
        res = LLMResult(backend=self.name, model=self.model)
        res.extra = {k: v for k, v in (("cli", cli_info(settings.CLAUDE_BIN)[0]), ("isolation", self.isolation())) if v}
        try:
            # ignore_cleanup_errors: on Windows a helper process can hold the directory for a moment after the CLI exits
            with tempfile.TemporaryDirectory(prefix="trading-agent-model-", ignore_cleanup_errors=True) as empty:
                r = subprocess.run(self.command(web), input=prompt, capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=self.timeout, cwd=empty, env=guard.claude_env())
        except subprocess.TimeoutExpired:
            res.error, res.seconds = f"Claude timed out ({self.timeout}s)", round(time.time() - t0, 1)
            return res
        except FileNotFoundError:
            res.error = f"Claude Code not found at {settings.CLAUDE_BIN}"
            return res
        res.seconds = round(time.time() - t0, 1)
        self.raw_dir.mkdir(parents=True, exist_ok=True)       # keep the raw envelope: every decision can be audited later
        (self.raw_dir / f"claude_{tag}_{self.stamp}.json").write_text(r.stdout or r.stderr or "", encoding="utf-8")
        try:
            env = json.loads(r.stdout)
        except json.JSONDecodeError:
            env = None
        kind, msg = guard.classify(env if env is not None else (r.stderr or r.stdout))
        if kind:
            guard.alert(kind, msg, f"{self.source} {tag}")
            res.error, res.fatal = msg, kind
            return res
        if env is None:
            res.error = f"unreadable CLI output: {(r.stderr or r.stdout or '')[-300:]}"
            return res
        guard.note_expiry(env)
        res.cost_usd, res.usage = env.get("total_cost_usd"), env.get("usage")
        res.model = next(iter(env.get("modelUsage") or {}), self.model)
        res.text = (env.get("result") or "").strip()
        if env.get("is_error"):
            res.error, res.text = res.text[:300] or "CLI reported an error", None
        return res
