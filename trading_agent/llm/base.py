"""The model interface the rest of the package talks to.

A backend takes a prompt and returns text. Everything else (parsing, schema
checks, the one repair retry, timing, cost) is done here, the same way for
every backend, so the live Claude Code backend and the recorded replay backend
are interchangeable.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Protocol
from collections.abc import Callable

from .jsonio import JSONExtractError, extract_json

REPAIR_HINT = "\n\n(Your previous reply could not be used: {problem}. Reply again with one valid JSON object only.)"


@dataclass
class LLMResult:
    """One model call. `data` is the parsed JSON object, or None with `error` set."""
    text: str | None = None
    data: dict | None = None
    error: str | None = None
    fatal: str | None = None            # "usage_limit" / "auth" / "billing": retrying cannot help (see guard.py)
    seconds: float = 0.0
    cost_usd: float | None = None
    usage: dict | None = None
    model: str | None = None
    backend: str = ""
    attempts: int = 1
    first_error: str | None = None      # what went wrong before a successful repair retry
    extra: dict = field(default_factory=dict)

    def meta(self) -> dict:
        """What goes in the journal: everything except the raw text and parsed data."""
        d = asdict(self)
        d.pop("text"), d.pop("data")
        return {k: v for k, v in d.items() if v not in (None, {}, "")}


class LLMBackend(Protocol):
    name: str

    def complete(self, prompt: str, *, tag: str, web: bool = False) -> LLMResult:
        """Send `prompt`, return the raw text in LLMResult.text (or error / fatal)."""
        ...


def complete_json(backend: LLMBackend, prompt: str, *, tag: str, web: bool = False,
                  check: Callable[[dict], list[str]] | None = None, repair_retries: int = 1) -> LLMResult:
    """Call the model and return a parsed, schema-checked JSON object.

    check(data) returns a list of problems (empty = fine). On unparseable or
    schema-invalid output the model gets `repair_retries` more tries with the
    problem appended to the prompt. Fatal errors (quota, sign-in) are never retried.
    """
    t0 = time.time()
    problem, first_error, res = None, None, LLMResult(backend=backend.name)
    for attempt in range(1, repair_retries + 2):
        res = backend.complete(prompt if problem is None else prompt + REPAIR_HINT.format(problem=problem),
                               tag=tag if attempt == 1 else f"{tag}_retry{attempt - 1}", web=web)
        res.attempts = attempt
        res.first_error = first_error
        if res.fatal or (res.error and res.text is None):
            break                                      # backend-level failure: nothing to parse or repair
        try:
            data = extract_json(res.text or "")
        except JSONExtractError as e:
            problem = str(e)
        else:
            problems = check(data) if check else []
            if not problems:
                res.data, res.error = data, None
                break
            problem = "; ".join(problems[:5])
        res.error = f"invalid model output: {problem}"
        first_error = first_error or res.error
    res.seconds = round(time.time() - t0, 1)
    return res
