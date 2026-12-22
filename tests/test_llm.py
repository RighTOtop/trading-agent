"""Model plumbing: pulling JSON out of replies, the one repair retry, record / replay, failure classes."""
import datetime as dt
import json

import pytest

from trading_agent.llm import guard
from trading_agent.llm.base import LLMResult, complete_json
from trading_agent.llm.claude_cli import ClaudeCLIBackend
from trading_agent.llm.jsonio import JSONExtractError, extract_json
from trading_agent.llm.replay import RecordingBackend, ReplayBackend, ScriptedBackend


# ---------- extract_json ----------
@pytest.mark.parametrize("text", [
    '{"orders": []}',
    '```json\n{"orders": []}\n```',
    'Here is my decision:\n{"orders": []}',
    '{"orders": []}}',                              # the stray closing brace seen on 2026-11-18
    '{"orders": []}\n\nLet me know if you need anything else.',
    'note {not json} then {"orders": []}',
])
def test_extract_json_tolerates_real_world_noise(text):
    assert extract_json(text) == {"orders": []}


@pytest.mark.parametrize("text", ["", "   ", "no json here", "[1, 2, 3]", '{"orders": [', None])
def test_extract_json_refuses_non_objects(text):
    with pytest.raises(JSONExtractError):
        extract_json(text)


def test_extract_json_keeps_braces_inside_strings():
    assert extract_json('{"reason": "price {jumped} 5%"}') == {"reason": "price {jumped} 5%"}


# ---------- complete_json ----------
def need_orders(d):
    return [] if isinstance(d.get("orders"), list) else ["'orders' must be a list"]


def test_valid_reply_needs_one_call():
    b = ScriptedBackend(['{"orders": []}'])
    res = complete_json(b, "prompt", tag="t", check=need_orders)
    assert res.data == {"orders": []} and res.attempts == 1 and res.error is None


def test_unparseable_reply_gets_one_repair_retry_with_the_problem_stated():
    b = ScriptedBackend(["I think we should buy.", '{"orders": []}'])
    res = complete_json(b, "prompt", tag="t", check=need_orders)
    assert res.data == {"orders": []} and res.attempts == 2
    assert "no JSON object" in res.first_error and "no JSON object" in b.prompts[1]


def test_schema_invalid_reply_is_repaired_then_given_up_on():
    b = ScriptedBackend(['{"orders": "none"}', '{"orders": "still none"}', '{"orders": []}'])
    res = complete_json(b, "prompt", tag="t", check=need_orders)
    assert res.data is None and res.attempts == 2 and "'orders' must be a list" in res.error
    assert len(b.replies) == 1                      # the third reply was never asked for


def test_fatal_failures_are_not_retried():
    b = ScriptedBackend([LLMResult(error="limit reached", fatal="usage_limit"), '{"orders": []}'])
    res = complete_json(b, "prompt", tag="t")
    assert res.fatal == "usage_limit" and res.data is None and len(b.replies) == 1


def test_meta_leaves_out_text_and_data():
    meta = LLMResult(text="secret reasoning", data={"a": 1}, cost_usd=0.02, backend="x").meta()
    assert "text" not in meta and "data" not in meta and meta["cost_usd"] == 0.02


# ---------- record / replay ----------
def test_recording_then_replay_round_trip(tmp_path):
    live = ScriptedBackend(['{"orders": []}'])
    rec = RecordingBackend(live, tmp_path)
    assert complete_json(rec, "p", tag="scenario_1").data == {"orders": []}
    saved = json.loads((tmp_path / "scenario_1.json").read_text())
    assert saved["text"] == '{"orders": []}' and saved["recorded_at"]
    replayed = complete_json(ReplayBackend(tmp_path), "p", tag="scenario_1")
    assert replayed.data == {"orders": []} and replayed.backend == "replay"


def test_replay_without_recording_is_an_error_not_a_guess(tmp_path):
    res = complete_json(ReplayBackend(tmp_path), "p", tag="missing")
    assert res.data is None and "no recording" in res.error


# ---------- the CLI command line is part of the safety design ----------
def test_cli_never_loads_mcp_servers_and_never_waits_for_a_human():
    for web in (False, True):
        cmd = ClaudeCLIBackend(model="sonnet").command(web)
        assert "--strict-mcp-config" in cmd and "--no-session-persistence" in cmd
        assert cmd[cmd.index("--permission-prompts") + 1] == "none"
    assert ClaudeCLIBackend().command(False)[ClaudeCLIBackend().command(False).index("--tools") + 1] == ""
    web_cmd = ClaudeCLIBackend().command(True)
    assert web_cmd[web_cmd.index("--tools") + 1] == "WebSearch,WebFetch"      # read-only tools, nothing else


# ---------- guard: failures that retrying cannot fix ----------
@pytest.mark.parametrize("obj,kind", [
    ({"is_error": True, "api_error_status": 429, "result": "limit"}, "usage_limit"),
    ({"is_error": True, "api_error": "usage_limit_reached"}, "usage_limit"),
    ({"is_error": True, "api_error_status": 401}, "auth"),
    ({"is_error": True, "result": "Authentication error. Claude Code isn't signed in"}, "auth"),
    ({"is_error": True, "result": "Your credit balance is too low"}, "billing"),
    ("You've hit your 5-hour limit. resets 12:20am (Australia/Sydney)", "usage_limit"),
    ("Invalid API key. Please run /login", "auth"),
    ({"is_error": False, "result": "{}"}, None),
    ({"is_error": True, "result": "overloaded, try again"}, None),       # transient: retrying may help
    ("", None),
])
def test_classify(obj, kind):
    assert guard.classify(obj)[0] == kind


def test_parse_reset_time_rolls_to_tomorrow_when_passed():
    now = dt.datetime(2026, 12, 3, 22, 5)
    assert guard.parse_reset("resets 12:20am (Australia/Sydney)", now) == dt.datetime(2026, 12, 4, 0, 20)
    assert guard.parse_reset("resets 11pm", now) == dt.datetime(2026, 12, 3, 23, 0)
    assert guard.parse_reset("resets 9pm", now) == dt.datetime(2026, 12, 4, 21, 0)
    assert guard.parse_reset("no time here", now) is None


def test_alert_records_reset_time_and_throttles_notifications(workspace, monkeypatch):
    shown = []
    monkeypatch.setattr("trading_agent.ops.notify.toast", lambda title, body, open_path=None: shown.append(title))
    now = dt.datetime(2026, 12, 3, 22, 5)
    guard.alert("usage_limit", "hit your limit, resets 12:20am", "trade", now=now)
    guard.alert("usage_limit", "hit your limit, resets 12:20am", "brief", now=now + dt.timedelta(minutes=10))
    assert len(shown) == 1                                           # second alert within 2h is recorded, not shown
    assert guard.blocked_until(now) == dt.datetime(2026, 12, 4, 0, 20)
    assert guard.blocked_until(dt.datetime(2026, 12, 4, 0, 30)) is None
    assert guard.recent_fatal("usage_limit", hours=2, now=now + dt.timedelta(hours=1))
    assert not guard.recent_fatal("auth", hours=2, now=now + dt.timedelta(hours=1))
    assert not guard.recent_fatal("usage_limit", hours=2, now=now + dt.timedelta(hours=5))


def test_claude_env_passes_only_the_claude_credentials(workspace):
    (workspace / ".env").write_text("FINNHUB_API_KEY=abc\nCLAUDE_CODE_OAUTH_TOKEN=tok\nFRED_API_KEY=def\n")
    env = guard.claude_env()
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "tok"
    assert "FINNHUB_API_KEY" not in env and "FRED_API_KEY" not in env
