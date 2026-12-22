"""The scheduler entry point: work out what is due and run it, once.

The agent runs on a desktop PC that sleeps, restarts and is sometimes switched
on late. Rather than three scheduled tasks that silently miss their slot, one
task fires at logon, on wake and every 15 minutes, and asks: what should have
happened by now and has not?

    trade    weekdays in the evening window, if today's run has not succeeded
    brief    same window, after the trade
    review   Saturday evening or Sunday, if this week's review has not run

`todo()` is the whole decision and has no side effects, so it is tested for
every awkward clock: after midnight, weekends, a model quota that resets at
1 a.m., a review that has already failed three times today.

Around it: a lock so only one copy runs; the quote gateway is started if it is
not running (the program only, never a login); a notification while it waits
for the owner to sign in; and if the model's usage limit is hit, it waits for
the reset time and runs the missed jobs then, provided the market has not opened.
"""
from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys
import time

from .. import settings
from ..i18n import t
from ..llm import guard
from ..util import FileLock, read_jsonl
from .notify import opend_up, toast

TRADE_START, TRADE_END = dt.time(22, 0), dt.time(23, 59)     # local time: before the US open, after work
LATE_END = dt.time(1, 10)            # a run delayed by the model's usage limit may slip past midnight, not past the open
MAX_WAIT = dt.timedelta(hours=3)     # only wait for a limit reset that is this close
BRIEF_AFTER = dt.time(21, 30)
REVIEW_START = dt.time(19, 0)
REVIEW_MAX_FAILS = 3                 # an expired sign-in once burned 21 review attempts in a weekend
POLL, REMIND = 30, 20 * 60


def log(msg: str) -> None:
    path = settings.LIVE_DIR / "catchup_log.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}  {msg}\n")


def session(now: dt.datetime) -> dt.date:
    """The local date this evening's run belongs to: a run after midnight still counts as the evening before."""
    return (now - dt.timedelta(days=1)).date() if now.time() < dt.time(12, 0) else now.date()


def trade_done(now, journal) -> bool:
    cut = f"{session(now):%Y-%m-%d} 21:00"
    return any(e.get("mode") == "live" and not e.get("error") and e.get("time", "") >= cut for e in journal)


def brief_done(now, briefs) -> bool:
    cut = f"{session(now):%Y-%m-%d} {BRIEF_AFTER:%H:%M}"
    # A data-only brief produced because the model was out of quota does not count: it is redone after the reset.
    return any(e.get("at", "") >= cut and not e.get("fatal") for e in briefs)


def review_done(now, journal) -> bool:
    saturday = (now - dt.timedelta(days=(now.weekday() - 5) % 7)).date()
    return any(e.get("mode") == "review" and not e.get("error") and e.get("time", "") >= f"{saturday:%Y-%m-%d}" for e in journal)


def review_fails(now, journal) -> int:
    day = f"{now:%Y-%m-%d}"
    return sum(1 for e in journal if e.get("mode") == "review" and e.get("error") and e.get("time", "").startswith(day))


def todo(now: dt.datetime, journal: list[dict], briefs: list[dict], limit_hit_recently: bool = False) -> list[str]:
    """The jobs that are due now, in the order to run them. Pure: same inputs, same answer."""
    jobs, weekday, clock = [], now.weekday(), now.time()
    in_window = TRADE_START <= clock <= TRADE_END or (clock <= LATE_END and limit_hit_recently)
    if session(now).weekday() < 5 and in_window:
        if not trade_done(now, journal):
            jobs.append("trade")
        if not brief_done(now, briefs):
            jobs.append("brief")
    weekend = (weekday == 5 and clock >= REVIEW_START) or weekday == 6
    if weekend and not review_done(now, journal) and review_fails(now, journal) < REVIEW_MAX_FAILS:
        jobs.append("review")
    return jobs


def _state(now):
    return (read_jsonl(settings.AGENT_DIR / "paper_log.jsonl", last=300),
            read_jsonl(settings.BRIEFS_DIR / "brief_log.jsonl", last=300),
            guard.recent_fatal("usage_limit", hours=4, now=now))


def due(now: dt.datetime | None = None) -> list[str]:
    now = now or dt.datetime.now()
    return todo(now, *_state(now))


def start_opend() -> None:
    """Start the OpenD program if it is installed and not running. It never signs in and never touches an account."""
    if os.name != "nt":
        return
    try:
        exe = (settings.LIVE_DIR / "opend_path.txt").read_text(encoding="utf-8-sig").strip()   # utf-8-sig: PowerShell writes a BOM
    except FileNotFoundError:
        return
    running = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, creationflags=0x08000000).stdout.lower()
    if f'"{os.path.basename(exe).lower()}"' in running or not os.path.exists(exe):
        return
    subprocess.Popen([exe], cwd=os.path.dirname(exe), creationflags=0x00000008)
    log(f"started OpenD: {exe}")


def run(job: str) -> int:
    out = settings.LIVE_DIR / "task_out.log"
    log(f"start {job}")
    with open(out, "a", encoding="utf-8") as f:
        r = subprocess.run([sys.executable, "-m", "trading_agent", job], cwd=str(settings.HOME), stdout=f, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL, env=settings.child_env(),
                           creationflags=0x08000000 if os.name == "nt" else 0)
    log(f"end {job}, exit code {r.returncode}")
    return r.returncode


def main(sleep=time.sleep) -> int:
    lock = FileLock(settings.LIVE_DIR / "catchup.lock")
    if not lock.acquire():
        return 0                                  # another copy is already waiting or running
    try:
        if not opend_up():
            start_opend()
        jobs = due()
        if not jobs:
            return 0
        log(f"due: {jobs}")
        reminded = time.time() - REMIND + 90      # give a just-started OpenD 90 seconds to sign in by itself
        while not opend_up():
            if time.time() - reminded >= REMIND:
                toast(t("CATCHUP_TITLE"), t("CATCHUP_BODY", jobs=", ".join(jobs)))
                reminded = time.time()
            sleep(POLL)
            jobs = due()
            if not jobs:
                log("window closed or the jobs were done another way")
                return 0
        for _ in range(2):                        # if the model's usage limit was hit: wait for the reset, then catch up
            until = guard.blocked_until()
            if until:
                if until - dt.datetime.now() > MAX_WAIT:
                    log(f"usage limit resets at {until:%m-%d %H:%M}: too late, not running")
                    return 0
                log(f"usage limit reached; waiting until {until:%H:%M}")
                sleep(max(0, (until - dt.datetime.now()).total_seconds()) + 120)
            for job in jobs:
                if job in due():                  # check again right before running: never run a job twice
                    run(job)
            jobs = due()
            if not jobs or not guard.blocked_until():
                return 0
        return 0
    finally:
        lock.release()
