"""The scheduler's decision: what is due at a given moment. Pure function, so every awkward clock is cheap to test."""
import datetime as dt

import pytest

from trading_agent.ops import catchup


def at(text):
    return dt.datetime.fromisoformat(text)


LIVE_OK = dict(mode="live", time="2026-12-07 22:05")
BRIEF_OK = dict(at="2026-12-07 22:20", ok=True)


@pytest.mark.parametrize("now, journal, briefs, limit, expect", [
    ("2026-12-07T21:59", [], [], False, []),                                   # Monday, before the window
    ("2026-12-07T22:00", [], [], False, ["trade", "brief"]),                   # window opens: trade first, then the brief
    ("2026-12-07T23:30", [LIVE_OK], [], False, ["brief"]),                     # PC switched on late: only what is missing
    ("2026-12-07T23:30", [LIVE_OK], [BRIEF_OK], False, []),
    ("2026-12-07T22:30", [dict(LIVE_OK, error="OpenD down")], [], False, ["trade", "brief"]),   # a failed run does not count
    ("2026-12-07T22:30", [dict(mode="dry-run", time="2026-12-07 22:05")], [BRIEF_OK], False, ["trade"]),
    ("2026-12-07T22:30", [dict(mode="live", time="2026-12-04 22:05")], [BRIEF_OK], False, ["trade"]),   # Friday's run is not today's
    ("2026-12-08T00:30", [], [], False, []),                                   # after midnight, nothing special happened
    ("2026-12-08T00:30", [], [], True, ["trade", "brief"]),                    # usage limit earlier: the late window is open
    ("2026-12-08T00:30", [LIVE_OK], [dict(BRIEF_OK, fatal="usage_limit")], True, ["brief"]),   # data-only brief gets redone
    ("2026-12-08T01:11", [], [], True, []),                                    # too close to the open
    ("2026-12-05T22:30", [], [], False, ["review"]),                           # Saturday evening: review, no trade
    ("2026-12-05T18:59", [], [], False, []),
    ("2026-12-06T10:00", [], [], False, ["review"]),                           # Sunday: still due
    ("2026-12-06T10:00", [dict(mode="review", time="2026-12-05 19:10")], [], False, []),
    ("2026-12-06T10:00", [dict(mode="review", time="2026-12-05 19:10", error="x")], [], False, ["review"]),
    ("2026-12-06T10:00", [dict(mode="review", time=f"2026-12-06 09:{m}", error="x") for m in ("10", "25", "40")], [], False, []),   # 3 fails today: stop
    ("2026-12-06T00:30", [], [], True, ["review"]),                            # Sunday 00:30 belongs to Saturday: no trade
    ("2026-12-12T00:30", [], [], True, ["trade", "brief"]),                    # Saturday 00:30 belongs to Friday night
])
def test_what_is_due(now, journal, briefs, limit, expect):
    assert catchup.todo(at(now), journal, briefs, limit) == expect


def test_session_date_rolls_back_after_midnight():
    assert catchup.session(at("2026-12-08T00:30")) == dt.date(2026, 12, 7)
    assert catchup.session(at("2026-12-08T22:30")) == dt.date(2026, 12, 8)


def test_due_reads_the_workspace(workspace):
    from trading_agent.util import append_jsonl
    assert catchup.due(at("2026-12-07T22:30")) == ["trade", "brief"]
    append_jsonl(workspace / "agent" / "paper_log.jsonl", LIVE_OK)
    assert catchup.due(at("2026-12-07T22:30")) == ["brief"]


def test_main_does_nothing_outside_the_window(workspace, monkeypatch):
    ran = []
    monkeypatch.setattr(catchup, "opend_up", lambda: True)
    monkeypatch.setattr(catchup, "run", lambda job: ran.append(job))
    monkeypatch.setattr(catchup, "due", lambda now=None: [])
    assert catchup.main() == 0 and ran == []


def test_main_runs_each_due_job_once(workspace, monkeypatch):
    ran, state = [], {"jobs": ["trade", "brief"]}
    monkeypatch.setattr(catchup, "opend_up", lambda: True)
    monkeypatch.setattr(catchup, "due", lambda now=None: list(state["jobs"]))
    monkeypatch.setattr(catchup, "run", lambda job: (ran.append(job), state["jobs"].remove(job)))
    assert catchup.main() == 0 and ran == ["trade", "brief"]
    assert "due: ['trade', 'brief']" in (workspace / "live" / "catchup_log.txt").read_text(encoding="utf-8")
