"""Recorded model responses: deterministic runs with no model call.

ReplayBackend serves saved responses by tag. It powers the offline demo, CI
and the regression half of the eval suite. RecordingBackend wraps a live
backend and saves what it returns, which is how the recordings are made.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .base import LLMBackend, LLMResult


HOW = ("cli", "isolation")      # how a reply was produced: CLI version, and what the model process could read


def fingerprint(prompt: str) -> str:
    """Identifies the exact prompt a reply answered. A recording is evidence about that prompt and no other."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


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
        extra = {"recorded_at": rec.get("recorded_at"), "recorded_backend": rec.get("backend")}
        extra.update({k: rec[k] for k in HOW if rec.get(k)})
        if rec.get("prompt_sha256") and rec["prompt_sha256"] != fingerprint(prompt):
            extra["stale"] = True                  # the prompt has changed since: still replayed, and reported as stale
        return LLMResult(text=rec["text"], model=rec.get("model"), backend=self.name, extra=extra)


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
            rec = dict(tag=tag, text=res.text, model=res.model, backend=res.backend, seconds=res.seconds,
                       recorded_at=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), prompt_sha256=fingerprint(prompt))
            rec.update({k: res.extra[k] for k in HOW if res.extra.get(k)})
            _path(self.folder, tag).write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
                                               newline="\n")           # the same bytes whichever machine records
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
