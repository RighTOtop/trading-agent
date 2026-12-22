"""Recorded model responses: deterministic runs with no model call.

ReplayBackend serves saved responses by tag. It powers the offline demo, CI
and the regression half of the eval suite. RecordingBackend wraps a live
backend and saves what it returns, which is how the recordings are made.
"""
from __future__ import annotations

import json
from pathlib import Path

from .base import LLMBackend, LLMResult


def _path(folder: Path, tag: str) -> Path:
    return Path(folder) / f"{tag}.json"


class ReplayBackend:
    name = "replay"

    def __init__(self, folder):
        self.folder = Path(folder)

    def complete(self, prompt: str, *, tag: str, web: bool = False) -> LLMResult:
        p = _path(self.folder, tag)
        if not p.exists():
            return LLMResult(error=f"no recording for '{tag}' in {self.folder}", backend=self.name)
        rec = json.loads(p.read_text(encoding="utf-8"))
        return LLMResult(text=rec["text"], model=rec.get("model"), backend=self.name,
                         extra={"recorded_at": rec.get("recorded_at"), "recorded_backend": rec.get("backend")})


class RecordingBackend:
    """Pass calls through to `inner` and save each response as <folder>/<tag>.json."""

    def __init__(self, inner: LLMBackend, folder):
        self.inner, self.folder = inner, Path(folder)
        self.name = inner.name

    def complete(self, prompt: str, *, tag: str, web: bool = False) -> LLMResult:
        res = self.inner.complete(prompt, tag=tag, web=web)
        if res.text is not None and not res.fatal:
            import datetime as dt
            self.folder.mkdir(parents=True, exist_ok=True)
            _path(self.folder, tag).write_text(json.dumps(dict(
                tag=tag, text=res.text, model=res.model, backend=res.backend, seconds=res.seconds,
                recorded_at=dt.datetime.now(dt.UTC).isoformat(timespec="seconds")),
                ensure_ascii=False, indent=1), encoding="utf-8")
        return res


class ScriptedBackend:
    """Answers from a list, in order. For tests of retry and revision loops."""
    name = "scripted"

    def __init__(self, replies):
        self.replies, self.prompts = list(replies), []

    def complete(self, prompt: str, *, tag: str, web: bool = False) -> LLMResult:
        self.prompts.append(prompt)
        if not self.replies:
            return LLMResult(error="script exhausted", backend=self.name)
        r = self.replies.pop(0)
        return r if isinstance(r, LLMResult) else LLMResult(text=r, backend=self.name)
