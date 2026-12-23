"""The model's part of the brief: read the collected data, return the interpretation as JSON.

Two things are enforced in code rather than asked for:

  * shape    the reply must match the brief's schema, or it is sent back once for repair
  * grounding  a news item the model cites must exist in the data, a holding it comments on
               must be in the portfolio, and an opportunity must be a ticker the data mentions.
               Anything else is dropped and counted, so an invented citation never reaches the page.
"""
from __future__ import annotations

import datetime as dt
import re

from .. import settings
from ..llm.base import LLMBackend, complete_json
from .timez import us_time_note

LEVELS = ("ok", "watch", "alert")


def check_brief(d: dict) -> list[str]:
    problems = []
    if not isinstance(d.get("headline"), str) or not d["headline"].strip():
        problems.append("'headline' is required")
    for key in ("market", "holdings"):
        if not isinstance(d.get(key), dict):
            problems.append(f"'{key}' must be an object")
    items = (d.get("holdings") or {}).get("items") if isinstance(d.get("holdings"), dict) else None
    if not isinstance(items, list):
        problems.append("'holdings.items' must be a list")
    else:
        for i, it in enumerate(items):
            if not isinstance(it, dict) or not isinstance(it.get("code"), str):
                problems.append(f"holdings.items[{i}] needs a 'code'")
            elif it.get("level") not in LEVELS:
                problems.append(f"holdings.items[{i}].level must be one of {', '.join(LEVELS)}")
    for key in ("opportunities", "decisions"):
        if not isinstance(d.get(key, []), list):
            problems.append(f"'{key}' must be a list")
    return problems


def build_prompt(data: str, rules: str, now: dt.datetime, lang: str | None = None, tz: str | None = None) -> str:
    lang = lang or settings.LANG
    out = settings.prompt("brief", lang)
    for key, value in (("{now}", f"{now:%Y-%m-%d %H:%M}"), ("{tznote}", us_time_note(now, tz or settings.LOCAL_TZ, lang)),
                       ("{rules}", rules.strip() or ("(none on file)" if lang != "zh" else "（没有）")), ("{data}", data)):
        out = out.replace(key, value)
    return out


def ground(analysis: dict, *, news_ids: set[str], holdings: set[str], data_text: str) -> tuple[dict, list[str]]:
    """Remove what the model could not have got from the data. Returns (clean analysis, what was dropped)."""
    dropped = []
    out = dict(analysis)
    for section in ("market", "holdings"):
        part = dict(out.get(section) or {})
        keep = []
        for pick in part.get("news") or []:
            if isinstance(pick, dict) and pick.get("id") in news_ids:
                keep.append(pick)
            else:
                dropped.append(f"{section}.news cites unknown id {pick.get('id') if isinstance(pick, dict) else pick!r}")
        part["news"] = keep
        out[section] = part
    items = []
    for it in out["holdings"].get("items") or []:
        code = str(it.get("code", "")).replace("US.", "").upper()
        if code in holdings:
            items.append(dict(it, code=code))
        else:
            dropped.append(f"holdings.items comments on {code}, which is not in the portfolio")
    out["holdings"]["items"] = items
    opps = []
    for o in out.get("opportunities") or []:
        code = str((o or {}).get("code", "")).replace("US.", "").upper() if isinstance(o, dict) else ""
        if code and re.search(rf"(?<![A-Z.]){re.escape(code)}(?![A-Z])", data_text):
            opps.append(dict(o, code=code))
        else:
            dropped.append(f"opportunity {code or o!r} does not appear in the data")
    out["opportunities"] = opps
    out["decisions"] = [str(x) for x in out.get("decisions") or [] if str(x).strip()]
    return out, dropped


def analyse(backend: LLMBackend, data: str, rules: str, *, news_ids: set[str], holdings: set[str],
            now: dt.datetime | None = None, lang: str | None = None, tz: str | None = None) -> tuple[dict | None, dict]:
    """(analysis or None, meta). A failed model call returns None: the brief is then rendered with data only."""
    now = now or dt.datetime.now()
    res = complete_json(backend, build_prompt(data, rules, now, lang, tz), tag="brief", check=check_brief)
    meta = res.meta()
    if res.data is None:
        return None, meta
    clean, dropped = ground(res.data, news_ids=news_ids, holdings=holdings, data_text=data)
    return clean, dict(meta, dropped=dropped)
