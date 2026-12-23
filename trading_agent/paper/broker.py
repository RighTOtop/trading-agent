"""The only module that talks to the broker (moomoo OpenD), locked to the simulated environment.

Safety is structural here, not a matter of prompt wording:

  * `ENV` is hard-wired to TrdEnv.SIMULATE and every trade call passes it.
  * `connect()` refuses to continue unless the broker itself lists the configured
    account as a simulated account.
  * Account ids come from the git-ignored config.json; ids in `forbidden_acc_ids`
    are rejected before any connection is made.
  * `place_order` appears in this file and nowhere else (tests/test_architecture.py
    enforces that), and there is no code path that unlocks real trading.

The moomoo SDK is imported lazily so the rest of the package (risk gate, demo,
evals, tests) runs on machines that do not have it.
"""
from __future__ import annotations

import datetime as dt
import time

from .. import settings
from ..util import num
from .params import OPT_MIN_DAYS, OPT_RE


class SafetyLock(RuntimeError):
    """Raised when the configured account is missing, forbidden or not a simulated account."""


class PaperBroker:
    def __init__(self, acc_id: int | None = None, forbidden: set | None = None):
        import moomoo as mm                              # lazy: only the live trading path needs the SDK
        self.mm = mm
        self.ENV = mm.TrdEnv.SIMULATE                    # never anything else
        self.acc_id = settings.PAPER_ACC_ID if acc_id is None else acc_id
        forbidden = settings.FORBIDDEN_ACC if forbidden is None else forbidden
        if not self.acc_id or self.acc_id in forbidden:
            raise SafetyLock("paper account id is missing or on the forbidden list (config.json)")
        self.quote = self.trade = None

    # ---- connections --------------------------------------------------------
    def connect_quote(self):
        self.quote = self.mm.OpenQuoteContext(host=settings.OPEND_HOST, port=settings.OPEND_PORT)
        return self

    def connect_trade(self):
        mm = self.mm
        trd = mm.OpenSecTradeContext(filter_trdmarket=mm.TrdMarket.US, host=settings.OPEND_HOST,
                                     port=settings.OPEND_PORT, security_firm=mm.SecurityFirm.FUTUAU)
        ret, accs = trd.get_acc_list()
        if ret != mm.RET_OK:
            trd.close()
            raise RuntimeError(f"account list failed: {accs}")
        row = accs[accs["acc_id"].astype(int) == self.acc_id]
        if row.empty or row.iloc[0]["trd_env"] != self.ENV:
            trd.close()
            raise SafetyLock("configured account is not a simulated account at the broker: stopping")
        self.trade = trd
        return self

    def close(self):
        for ctx in (self.quote, self.trade):
            if ctx is not None:
                ctx.close()
        self.quote = self.trade = None

    # ---- market data (read-only) -------------------------------------------
    def market_state(self) -> str:
        ret, gs = self.quote.get_global_state()
        return gs.get("market_us", "") if ret == self.mm.RET_OK else ""

    def kline(self, code: str):
        """About 290 daily bars, forward-adjusted. `end` must be passed explicitly or the API returns stale data."""
        mm = self.mm
        start = (dt.date.today() - dt.timedelta(days=420)).isoformat()
        ret, k, _ = self.quote.request_history_kline(code, start=start, end=dt.date.today().isoformat(),
                                                     ktype=mm.KLType.K_DAY, autype=mm.AuType.QFQ, max_count=1000)
        time.sleep(0.55)                                 # stay under the history-kline rate limit
        return k if ret == mm.RET_OK and len(k) >= 60 else None

    def premarket(self, codes) -> dict:
        """Pre-market / after-hours change for holdings and signal tickers."""
        ret, d = self.quote.get_market_snapshot(list(codes)[:200])
        if ret != self.mm.RET_OK:
            return {"error": str(d)[:100]}
        out = {}
        for _, r in d.iterrows():
            pre, after = num(r.get("pre_change_rate"), None), num(r.get("after_change_rate"), None)
            if pre is not None or after is not None:
                out[r["code"]] = dict(pre_pct=pre, after_pct=after, pre_price=num(r.get("pre_price"), None))
        return out

    def option_candidates(self, sat: dict) -> list[dict]:
        """For each satellite with a breakout: the three calls nearest 2% out of the money, first expiry >= 30 days."""
        mm, q, out = self.mm, self.quote, []
        for tk, s in sat.items():
            if not s.get("breakout"):
                continue
            code = f"US.{tk}"
            ret, ex = q.get_option_expiration_date(code)
            if ret != mm.RET_OK or ex.empty:
                continue
            ex = ex[ex["option_expiry_date_distance"] >= OPT_MIN_DAYS].sort_values("option_expiry_date_distance")
            if ex.empty:
                continue
            exp = str(ex.iloc[0]["strike_time"])[:10]
            ret, ch = q.get_option_chain(code, start=exp, end=exp, option_type=mm.OptionType.CALL)
            time.sleep(0.6)
            if ret != mm.RET_OK or ch.empty:
                continue
            ch = ch.assign(gap=(ch["strike_price"] - s["last"] * 1.02).abs()).nsmallest(3, "gap")
            ret, sn = q.get_market_snapshot(list(ch["code"]))
            if ret != mm.RET_OK:
                continue
            strikes = ch.set_index("code")["strike_price"]
            for _, r in sn.iterrows():
                out.append(dict(code=r["code"], underlying=tk, expiry=exp,
                                days=int(ex.iloc[0]["option_expiry_date_distance"]),
                                strike=num(strikes.loc[r["code"]]), last=num(r.get("last_price")),
                                bid=num(r.get("bid_price")), ask=num(r.get("ask_price")),
                                open_interest=num(r.get("option_open_interest"))))
        return out

    # ---- account (simulated only) -------------------------------------------
    def snapshot(self) -> dict:
        mm, trd = self.mm, self.trade
        ret, f = trd.accinfo_query(trd_env=self.ENV, acc_id=self.acc_id, currency=mm.Currency.USD)
        if ret != mm.RET_OK:
            raise RuntimeError(f"funds query failed: {f}")
        funds = f.iloc[0].to_dict()
        ret, pos = trd.position_list_query(trd_env=self.ENV, acc_id=self.acc_id)
        if ret != mm.RET_OK:
            raise RuntimeError(f"position query failed: {pos}")
        pos = pos[pos["qty"] > 0]
        positions = {}
        for _, r in pos.iterrows():
            positions[r["code"]] = dict(qty=num(r["qty"]), cost=num(r["cost_price"]), price=num(r["nominal_price"]),
                                        value=num(r["market_val"]), pl=num(r["pl_ratio"]) / 100,
                                        option=bool(OPT_RE.match(r["code"])))
        mv = sum(p["value"] for p in positions.values())
        # Fund fields default to HKD; us_cash is the USD cash balance.
        cash = num(funds.get("us_cash"), None) if funds.get("us_cash") not in (None, "N/A") else None
        if cash is None:
            cash = num(funds.get("cash"))
        equity = num(funds.get("total_assets")) or (mv + cash)
        return dict(equity=round(equity, 2), cash=round(cash, 2), market_val=round(mv, 2), positions=positions)

    def reconcile(self, state: dict) -> list[str]:
        """Give a core batch back if its order ended with nothing filled. Returns notes for the journal."""
        mm, trd = self.mm, self.trade
        pending = state.get("pending_core", [])
        if not pending:
            return []
        import pandas as pd
        start = (dt.date.today() - dt.timedelta(days=10)).isoformat()
        ret, hist = trd.history_order_list_query(trd_env=self.ENV, acc_id=self.acc_id, start=start)
        ret2, today = trd.order_list_query(trd_env=self.ENV, acc_id=self.acc_id)
        frames = [d for r, d in ((ret, hist), (ret2, today)) if r == mm.RET_OK and not d.empty]
        if not frames:
            return []
        od = pd.concat(frames).drop_duplicates("order_id", keep="last")
        od = od.assign(order_id=od["order_id"].astype(str)).set_index("order_id")
        final = {"FILLED_ALL", "CANCELLED_ALL", "CANCELLED_PART", "FAILED", "DISABLED", "DELETED", "TIMEOUT"}
        keep, notes = [], []
        for p in pending:
            if p["order_id"] not in od.index:
                keep.append(p)
                continue
            r = od.loc[p["order_id"]]
            status, dealt = str(r["order_status"]), num(r["dealt_qty"])
            if status not in final:
                keep.append(p)
                continue
            if dealt <= 0:
                tk = p["ticker"]
                state["core_batches"][tk] = max(0, state["core_batches"].get(tk, 0) - 1)
                notes.append(f"{tk} batch returned ({status}, 0 filled)")
            else:
                notes.append(f"{p['ticker']} filled {dealt:g}/{num(r['qty']):g}")
        state["pending_core"] = keep
        return notes

    def execute(self, orders: list[dict], dry: bool) -> list[dict]:
        """Send validated orders to the simulated account as limit orders. `dry` sends nothing."""
        mm, out = self.mm, []
        for o in orders:
            if dry:
                out.append(dict(o, status="DRY_RUN"))
                continue
            ret, d = self.trade.place_order(
                price=float(o["limit_price"]), qty=int(o["qty"]), code=o["code"],
                trd_side=mm.TrdSide.BUY if o["side"] == "BUY" else mm.TrdSide.SELL,
                order_type=mm.OrderType.NORMAL, trd_env=self.ENV, acc_id=self.acc_id)
            if ret == mm.RET_OK:
                out.append(dict(o, status=str(d.iloc[0]["order_status"]), order_id=str(d.iloc[0]["order_id"])))
            else:
                out.append(dict(o, status="FAILED", error=str(d)))
            time.sleep(0.5)
        return out
