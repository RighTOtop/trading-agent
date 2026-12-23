"""Test doubles: a broker that needs no OpenD, and bar data built from plain lists."""
import pandas as pd

from trading_agent.paper.params import CORE, DEFENSIVE, IDEAS, SAT


def bars(closes, volumes=None, end="2026-12-04"):
    """A daily-bar frame like the broker returns (close, volume, time_key)."""
    n = len(closes)
    days = pd.bdate_range(end=end, periods=n)
    return pd.DataFrame({"close": [float(c) for c in closes], "volume": volumes or [1_000_000] * n,
                         "time_key": [f"{d:%Y-%m-%d} 00:00:00" for d in days]})


def flat(px, n=80):
    return bars([px] * n)


def crossing_up(base=100.0, n=80, jump=1.05):
    """Flat below the 50-day average, then a close above it on the last bar: a breakout."""
    return bars([base] * (n - 1) + [base * jump])


class FakeBroker:
    """In-memory stand-in for PaperBroker. Records every order it is asked to send."""

    def __init__(self, cash=1_000_000, positions=None, klines=None, premarket=None, market="CLOSED", options=None):
        self.cash, self.positions = cash, positions or {}
        universe = list(CORE) + SAT + list(DEFENSIVE) + list(IDEAS)
        self.klines = {f"US.{t}": flat(100) for t in universe}
        self.klines.update(klines or {})
        self._premarket, self._market, self._options = premarket or {}, market, options or []
        self.sent, self.closed, self.connected = [], False, []

    def connect_quote(self):
        self.connected.append("quote")
        return self

    def connect_trade(self):
        self.connected.append("trade")
        return self

    def close(self):
        self.closed = True

    def market_state(self):
        return self._market

    def kline(self, code):
        return self.klines.get(code)

    def premarket(self, codes):
        return {c: v for c, v in self._premarket.items() if c in codes}

    def option_candidates(self, sat):
        return list(self._options)

    def snapshot(self):
        mv = sum(p["value"] for p in self.positions.values())
        return dict(equity=self.cash + mv, cash=self.cash, market_val=mv, positions=self.positions)

    def reconcile(self, state):
        return []

    def execute(self, orders, dry):
        if dry:
            return [dict(o, status="DRY_RUN") for o in orders]
        self.sent += orders
        return [dict(o, status="SUBMITTED", order_id=str(1000 + i)) for i, o in enumerate(orders)]


def held(qty, cost, price):
    return dict(qty=qty, cost=cost, price=price, value=qty * price, pl=price / cost - 1, option=False)
