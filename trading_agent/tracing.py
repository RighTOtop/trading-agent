"""Run traces: what the agent did, step by step, with timings.

Each run writes one JSON-lines file, `runs/<run_id>.jsonl`, with a line per
step (span) and per notable event. When a nightly run is slow or produces a
strange decision, the trace answers the first questions without re-running
anything: which step took the time, did the model call fail and fall back,
what did the risk gate reject and why.

    tracer = Tracer("trade")
    with tracer.span("signals") as s:
        ...
        s["tickers"] = 12                # attach facts to the span
    tracer.event("order_rejected", code="US.GME", reason="NOT_IN_UNIVERSE")
    tracer.close(status="ok")

`python -m trading_agent trace` prints the latest trace as a timeline.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from contextlib import contextmanager
from pathlib import Path

from . import settings


class Tracer:
    def __init__(self, kind: str, out_dir=None, run_id: str | None = None, enabled: bool = True):
        self.kind = kind
        self.run_id = run_id or f"{kind}_{dt.datetime.now():%Y%m%d_%H%M%S}"
        self.records: list[dict] = []
        self._t0 = time.time()
        self._path = None
        if enabled:
            self._path = Path(out_dir or settings.RUNS_DIR) / f"{self.run_id}.jsonl"
            self._path.parent.mkdir(parents=True, exist_ok=True)
        self._write(dict(type="run_start", kind=kind, run_id=self.run_id,
                         at=dt.datetime.now().isoformat(timespec="seconds")))

    def _write(self, rec: dict) -> None:
        rec.setdefault("t", round(time.time() - self._t0, 3))       # seconds since the run started
        self.records.append(rec)
        if self._path:
            with open(self._path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")

    @contextmanager
    def span(self, name: str, **attrs):
        """Time a step. The yielded dict collects attributes; an exception marks the span failed and re-raises."""
        start = time.time()
        attrs = dict(attrs)
        try:
            yield attrs
        except BaseException as e:
            self._write(dict(type="span", name=name, seconds=round(time.time() - start, 3), status="error",
                             error=f"{type(e).__name__}: {e}"[:300], **attrs))
            raise
        self._write(dict(type="span", name=name, seconds=round(time.time() - start, 3), status="ok", **attrs))

    def event(self, name: str, **attrs) -> None:
        self._write(dict(type="event", name=name, **attrs))

    def close(self, status: str = "ok", **attrs) -> dict:
        rec = dict(type="run_end", status=status, seconds=round(time.time() - self._t0, 3), **attrs)
        self._write(rec)
        return rec

    def summary(self) -> dict:
        """Span name -> seconds, for the journal entry of the run."""
        return {r["name"]: r["seconds"] for r in self.records if r["type"] == "span"}


def load(path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def latest(out_dir=None, kind: str | None = None):
    files = sorted(Path(out_dir or settings.RUNS_DIR).glob(f"{kind or '*'}_*.jsonl"), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def render(records: list[dict]) -> str:
    """A text timeline of one run."""
    start = next((r for r in records if r["type"] == "run_start"), {})
    end = next((r for r in records if r["type"] == "run_end"), {})
    total = end.get("seconds") or max((r.get("t", 0) for r in records), default=0) or 1
    lines = [f"run {start.get('run_id', '?')}  [{start.get('kind', '?')}]  started {start.get('at', '?')}"]
    for r in records:
        if r["type"] == "span":
            bar = "#" * max(1, round(30 * r["seconds"] / total))
            extra = {k: v for k, v in r.items()
                     if k not in ("type", "name", "seconds", "status", "t", "error") and v is not None}
            lines.append(f"  {r['name']:<16} {r['seconds']:>8.2f}s  {bar:<30}  "
                         + ("FAILED " + r.get("error", "") if r["status"] != "ok" else "")
                         + (" ".join(f"{k}={v}" for k, v in extra.items()) if extra else ""))
        elif r["type"] == "event":
            extra = {k: v for k, v in r.items() if k not in ("type", "name", "t")}
            lines.append(f"    . {r['name']}: " + " ".join(f"{k}={v}" for k, v in extra.items()))
    if end:
        lines.append(f"  -> {end.get('status')} in {end.get('seconds')}s")
    return "\n".join(lines)
