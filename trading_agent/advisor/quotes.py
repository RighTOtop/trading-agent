"""Market quotes for the advisor.

`from_file` reads a saved quote snapshot (demo, tests, replays). `from_opend`
pulls quotes through moomoo OpenD's *quote* connection, which can only read
market data. The advisor never opens a trade connection, with any account.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

from .. import settings
from ..util import num


def from_file(path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data.get("quotes", data)


def from_opend(tickers: list[str]) -> dict:
    """ticker -> {last, pre, ma50, ma200, high_52w, low_52w}. Needs OpenD running; market data only."""
    from moomoo import RET_OK, AuType, KLType, OpenQuoteContext
    out: dict[str, dict] = {}
    q = OpenQuoteContext(host=settings.OPEND_HOST, port=settings.OPEND_PORT)
    try:
        codes = [f"US.{t}" for t in tickers]
        ret, snap = q.get_market_snapshot(codes)
        if ret == RET_OK:
            for _, r in snap.iterrows():
                out[r["code"][3:]] = dict(last=num(r.get("last_price"), None), pre=num(r.get("pre_price"), None) or None,
                                          high_52w=num(r.get("highest52weeks_price"), None),
                                          low_52w=num(r.get("lowest52weeks_price"), None))
        start = (dt.date.today() - dt.timedelta(days=420)).isoformat()
        for code in codes:
            ret, k, _ = q.request_history_kline(code, start=start, end=dt.date.today().isoformat(),
                                                ktype=KLType.K_DAY, autype=AuType.QFQ, max_count=1000)
            time.sleep(0.55)
            if ret != RET_OK or len(k) < 50:
                continue
            close = k["close"]
            row = out.setdefault(code[3:], {})
            row["ma50"] = round(float(close.tail(50).mean()), 2)
            row["ma200"] = round(float(close.tail(200).mean()), 2) if len(close) >= 200 else None
    finally:
        q.close()
    return out
