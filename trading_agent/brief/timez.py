"""US market times in the reader's time zone, computed in code.

On 2026-12-22 the brief told its reader that an 8:30 a.m. Eastern data release
was "tonight at 23:30" in Melbourne; it was 00:30 the following night. The model
had done the conversion itself. Since then the conversion is done here and
handed to the model as fact, with the date attached.
"""
from __future__ import annotations

import datetime as dt

try:
    from zoneinfo import ZoneInfo
    ZoneInfo("America/New_York")
    _HAVE_TZ = True
except Exception:                       # Windows without the tzdata package
    _HAVE_TZ = False

EVENTS = (("data_0830", 8, 30), ("open", 9, 30), ("data_1000", 10, 0), ("fomc", 14, 0), ("close", 16, 0))
LABELS = {
    "en": {"data_0830": "8:30 ET data (CPI, PPI, PCE, GDP, retail sales, jobless claims)", "open": "9:30 ET open",
           "data_1000": "10:00 ET data (consumer sentiment, ISM)", "fomc": "14:00 ET FOMC decision", "close": "16:00 ET close"},
    "zh": {"data_0830": "美东 8:30 数据（CPI、PPI、PCE、GDP、零售、初请）", "open": "美东 9:30 开盘",
           "data_1000": "美东 10:00 数据（密歇根信心、ISM）", "fomc": "美东 14:00 FOMC 决议", "close": "美东 16:00 收盘"},
}


def _nth_sunday(y: int, m: int, n: int) -> dt.date:
    d = dt.date(y, m, 1)
    d += dt.timedelta(days=(6 - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def _fallback_offset(tz: str, d: dt.date) -> int:
    """UTC offset in hours by rule, for the two zones the project runs in, when no tz database is installed."""
    if tz == "America/New_York":
        return -4 if _nth_sunday(d.year, 3, 2) <= d < _nth_sunday(d.year, 11, 1) else -5
    if tz in ("Australia/Melbourne", "Australia/Sydney"):
        return 11 if (d < _nth_sunday(d.year, 4, 1) or d >= _nth_sunday(d.year, 10, 1)) else 10
    raise RuntimeError(f"no time-zone data for {tz}: pip install tzdata")


def et_to_local(day_et: dt.date, hour: int, minute: int, tz: str) -> dt.datetime:
    """A wall-clock time in New York on `day_et`, as naive local time in `tz`."""
    if _HAVE_TZ:
        t = dt.datetime(day_et.year, day_et.month, day_et.day, hour, minute, tzinfo=ZoneInfo("America/New_York"))
        return t.astimezone(ZoneInfo(tz)).replace(tzinfo=None)
    gap = _fallback_offset(tz, day_et) - _fallback_offset("America/New_York", day_et)
    return dt.datetime.combine(day_et, dt.time(hour, minute)) + dt.timedelta(hours=gap)


def us_session_date(now_local: dt.datetime, tz: str) -> dt.date:
    """The New York calendar date at this local moment."""
    if _HAVE_TZ:
        return now_local.replace(tzinfo=ZoneInfo(tz)).astimezone(ZoneInfo("America/New_York")).date()
    gap = _fallback_offset(tz, now_local.date()) - _fallback_offset("America/New_York", now_local.date())
    return (now_local - dt.timedelta(hours=gap)).date()


def us_time_note(now_local: dt.datetime, tz: str, lang: str = "en") -> str:
    """A paragraph for the prompt: today's US session times in local time, with dates."""
    day = us_session_date(now_local, tz)
    labels = LABELS.get(lang, LABELS["en"])
    rows = "; ".join(f"{labels[k]} = {et_to_local(day, h, m, tz):%m-%d %H:%M}" for k, h, m in EVENTS)
    if lang == "zh":
        return (f"时区换算（程序算好，直接用，不要自己换算）：现在是当地时间 {now_local:%Y-%m-%d %H:%M}（{tz}），对应美东日期 {day}。"
                f"美东 {day:%m-%d} 这个交易日的时刻换成当地时间：{rows}。数据日程里的日期都是美东日期；写时间一律用当地时间并带日期。")
    return (f"Time zones (computed by the program: use these, do not convert yourself). It is {now_local:%Y-%m-%d %H:%M} local "
            f"({tz}); the US Eastern date is {day}. For the {day:%m-%d} US session, in local time: {rows}. Dates in the "
            f"calendar are US Eastern dates. Always write times in local time, with the date.")
