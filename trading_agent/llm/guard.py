"""Tell a model failure that will fix itself from one that will not.

An unattended agent meets three failures where retrying is useless: the usage
limit is exhausted, the API balance is empty, or the sign-in has expired. In
November 2026 an expired sign-in made the weekly review fail 21 times in a row
before anyone noticed. Since then every model response passes through here:

    classify(response) -> ("usage_limit" | "billing" | "auth" | None, explanation)

A fatal class stops retries, raises one local notification (at most one per
class every two hours) and, for usage limits, records when the limit resets so
the scheduler can wait and re-run before the market opens.
"""
from __future__ import annotations

import datetime as dt
import os
import re

from .. import settings
from ..i18n import t
from ..util import rjson, wjson

TOKEN_KEY = "CLAUDE_CODE_OAUTH_TOKEN"        # long-lived token from `claude setup-token`, kept in .env
API_KEY = "TRADING_AGENT_ANTHROPIC_KEY"      # optional: a separate API key for scheduled runs
REMIND_GAP = dt.timedelta(hours=2)
EXPIRY_WARN_DAYS = 7
_AUTH_HINTS = ("auth login", "/login", "setup-token", "invalid api key", "oauth token", "not logged in",
               "authentication", "unauthorized", "expired")


def _status_path():
    return settings.LIVE_DIR / "claude_status.json"


def _load() -> dict:
    return rjson(_status_path(), {}) or {}


def claude_env() -> dict:
    """Environment for the `claude` subprocess: the two credentials above and nothing else from .env."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    token, key = settings.env_key(TOKEN_KEY), settings.env_key(API_KEY)
    if token:
        env[TOKEN_KEY] = token
    if key:
        env["ANTHROPIC_API_KEY"] = key
    return env


def classify(obj) -> tuple[str | None, str | None]:
    """obj is the JSON envelope from `claude -p` (dict), or raw text when it could not be parsed."""
    if isinstance(obj, dict):
        if not obj.get("is_error"):
            return None, None
        status, code = obj.get("api_error_status"), str(obj.get("api_error") or "")
        detail = obj.get("result") or code
        text = " ".join(str(obj.get(k) or "") for k in ("result", "api_error", "api_error_type", "terminal_reason"))
        if status == 429 or "usage_limit" in code or "rate_limit" in code:
            return "usage_limit", f"{t('FIX_USAGE_LIMIT')} ({detail})"
        if status in (401, 403):
            return "auth", f"{t('FIX_AUTH')} ({detail})"
    else:
        text = str(obj or "")
    low = text.lower()
    short = text.strip()[:120]
    if "credit balance" in low or "billing" in low:
        return "billing", f"{t('FIX_BILLING')} ({short})"
    if "hit your" in low and "limit" in low:
        return "usage_limit", f"{t('FIX_USAGE_LIMIT')} ({short})"
    if any(h in low for h in _AUTH_HINTS):
        return "auth", f"{t('FIX_AUTH')} ({short})"
    return None, None


def parse_reset(msg: str, now: dt.datetime | None = None) -> dt.datetime | None:
    """Next reset time from text like "resets 12:20am (Australia/Sydney)", in local wall-clock time."""
    now = now or dt.datetime.now()
    m = re.search(r"resets\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)", msg or "", re.I)
    if not m:
        return None
    hour, minute = int(m.group(1)) % 12, int(m.group(2) or 0)
    if m.group(3).lower() == "pm":
        hour += 12
    at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return at if at > now else at + dt.timedelta(days=1)


def alert(kind: str, msg: str, source: str = "", now: dt.datetime | None = None) -> None:
    """Record the failure and notify the owner, at most once per class every two hours."""
    now = now or dt.datetime.now()
    st = _load()
    st.setdefault("errors", []).append(dict(time=f"{now:%Y-%m-%d %H:%M}", kind=kind, source=source, msg=msg[:300]))
    st["errors"] = st["errors"][-30:]
    if kind == "usage_limit":
        reset = parse_reset(msg, now)
        st["reset_at"] = reset.isoformat(timespec="minutes") if reset else None
    last = st.get("last_alert", {}).get(kind)
    if not last or now - dt.datetime.fromisoformat(last) >= REMIND_GAP:
        try:
            from ..ops.notify import toast
            toast(f"trading-agent: Claude {kind.replace('_', ' ')}", msg[:200])
        except Exception:
            pass                                   # a failed notification must never break a run
        st.setdefault("last_alert", {})[kind] = now.isoformat(timespec="seconds")
    wjson(_status_path(), st, indent=1)


def blocked_until(now: dt.datetime | None = None) -> dt.datetime | None:
    """When the usage limit resets, if it has not yet; else None."""
    reset = _load().get("reset_at")
    if not reset:
        return None
    at = dt.datetime.fromisoformat(reset)
    return at if at > (now or dt.datetime.now()) else None


def recent_fatal(kind: str | None = None, hours: float = 2, now: dt.datetime | None = None) -> bool:
    """Was there a fatal failure (of this class) in the last `hours`? The scheduler uses it to stop pointless retries."""
    cut = f"{(now or dt.datetime.now()) - dt.timedelta(hours=hours):%Y-%m-%d %H:%M}"
    return any(e["time"] >= cut and (kind is None or e["kind"] == kind) for e in _load().get("errors", []))


def note_expiry(envelope) -> None:
    """Track when the credential expires; warn once a day in the last week."""
    if not isinstance(envelope, dict) or not envelope.get("credential_expires_at"):
        return
    now = dt.datetime.now()
    st = _load()
    st["credential_expires_at"] = envelope["credential_expires_at"]
    env = claude_env()
    st["using_env_token"], st["using_api_key"] = bool(env.get(TOKEN_KEY)), bool(env.get("ANTHROPIC_API_KEY"))
    try:
        exp = dt.datetime.fromisoformat(envelope["credential_expires_at"].replace("Z", "+00:00"))
        days = (exp - dt.datetime.now(dt.UTC)).days
    except ValueError:
        wjson(_status_path(), st, indent=1)
        return
    st["days_left"] = days
    if days <= EXPIRY_WARN_DAYS and st.get("expiry_warned") != f"{now:%Y-%m-%d}":
        try:
            from ..ops.notify import toast
            toast(f"trading-agent: Claude credential expires in {days} days", t("FIX_AUTH"))
        except Exception:
            pass
        st["expiry_warned"] = f"{now:%Y-%m-%d}"
    wjson(_status_path(), st, indent=1)
