"""The owner's standing rules for advice, as code.

Advice is text for a person, so it cannot be "rejected at the broker". Instead
every suggested order ticket is linted against the owner's policy before the
person sees it. A ticket with a blocking finding is removed from the actionable
list and shown separately with the reason, so the model's mistakes are visible
rather than silently dropped.

The policy below is not generic prudence; it encodes one investor's own rules:
never be advised to sell at a loss, keep a cash reserve, buy in tranches,
no leveraged ETFs. Another investor would write a different file.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, fields

LEVERAGED = {"TQQQ", "SQQQ", "QLD", "QID", "SOXL", "SOXS", "UPRO", "SPXU", "SPXL", "SPXS", "SSO", "SDS", "TECL",
             "TECS", "FNGU", "FNGD", "TNA", "TZA", "UVXY", "SVXY", "NVDL", "NVDX", "TSLL", "LABU", "LABD", "USD"}


@dataclass
class Policy:
    cash_target: float = 0.20            # keep 20% in cash; only the excess may fund new buys
    never_sell_below_cost: bool = True   # the owner does not want to be told to cut losses
    max_position: float = 0.25           # one ticker at most 25% of the portfolio after a buy
    max_theme: float = 0.50              # one theme above 50% is flagged (warning, not a block)
    tranche_above: float = 0.03          # a buy plan over 3% of the portfolio must be split into tranches
    max_ticket_share: float = 0.60       # one ticket may use at most 60% of deployable cash
    max_buy_premium: float = 0.01        # a buy limit more than 1% above the market is a block
    banned: set = field(default_factory=lambda: set(LEVERAGED))
    allowed_tif: tuple = ("DAY", "GTC")

    @classmethod
    def from_dict(cls, d: dict | None) -> Policy:
        d = dict(d or {})
        known = {f.name for f in fields(cls)}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"unknown policy keys: {sorted(unknown)}")
        if "banned" in d:
            d["banned"] = set(d["banned"])
        if "allowed_tif" in d:
            d["allowed_tif"] = tuple(d["allowed_tif"])
        return cls(**d)

    def describe(self) -> dict:
        d = asdict(self)
        d["banned"] = "leveraged and inverse ETFs" if self.banned else "none"
        return d


@dataclass
class Finding:
    level: str            # "block" or "warn"
    code: str
    message: str
    ticket: int | None = None     # index into advice["tickets"]; None for portfolio-level findings

    def as_dict(self):
        return asdict(self)


REQUIRED = ("ticker", "side", "qty", "limit", "tif", "trigger", "abandon_if", "rationale")
STANCES = ("hold", "add", "trim", "watch")


def check_advice(d: dict) -> list[str]:
    """Shape problems (sent back to the model once for repair). Policy findings are lint()'s job."""
    problems = []
    if not isinstance(d.get("summary"), str) or not d["summary"].strip():
        problems.append("'summary' is required")
    if not isinstance(d.get("tickets"), list):
        return problems + ["'tickets' must be a list (use [] for no action)"]
    if not isinstance(d.get("positions"), list):
        problems.append("'positions' must be a list")
    for i, tk in enumerate(d["tickets"]):
        if not isinstance(tk, dict):
            problems.append(f"tickets[{i}] must be an object")
    if not d["tickets"] and not (isinstance(d.get("no_action_reason"), str) and d["no_action_reason"].strip()):
        problems.append("'no_action_reason' is required when there are no tickets")
    return problems


def _num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def lint(advice: dict, view: dict, policy: Policy) -> list[Finding]:
    """Check every ticket against the policy and the portfolio. Returns findings, worst first."""
    out: list[Finding] = []
    held = {p["ticker"]: p for p in view["positions"]}
    priced = {**{t: q.get("pre") or q.get("last") for t, q in view.get("watch", {}).items()},
              **{t: p["price"] for t, p in held.items()}}
    equity, deployable = view["equity"], view["deployable_cash"]
    tickets = [t for t in advice.get("tickets") or [] if isinstance(t, dict)]

    buy_total, buys_by_ticker = 0.0, {}
    for i, tk in enumerate(tickets):
        def block(code, msg, i=i):
            out.append(Finding("block", code, msg, i))

        missing = [k for k in REQUIRED if tk.get(k) in (None, "", [])]
        if missing:
            block("INCOMPLETE_TICKET", f"missing {', '.join(missing)}: a ticket must be complete enough to place as written")
            continue
        ticker, side, qty, limit = str(tk["ticker"]).upper(), tk["side"], _num(tk["qty"]), _num(tk["limit"])
        if side not in ("BUY", "SELL") or not qty or qty <= 0 or qty != int(qty) or not limit or limit <= 0:
            block("BAD_TICKET", "side must be BUY or SELL, qty a whole number of shares, limit a positive price")
            continue
        if tk["tif"] not in policy.allowed_tif:
            block("BAD_TIF", f"time in force must be one of {', '.join(policy.allowed_tif)}")
        if ticker in policy.banned:
            block("LEVERAGED_ETF", f"{ticker} is a leveraged or inverse ETF, which the policy rules out")
            continue
        px = priced.get(ticker)
        if not px:
            block("UNKNOWN_TICKER", f"no market data for {ticker} in the input: the suggestion cannot be checked")
            continue
        notional = qty * limit
        if side == "SELL":
            pos = held.get(ticker)
            if not pos or qty > pos["qty"]:
                block("SELL_EXCEEDS_POSITION", f"suggests selling {qty:g} {ticker} but the portfolio holds {pos['qty'] if pos else 0:g}")
            elif policy.never_sell_below_cost and limit < pos["cost"]:
                block("SELL_AT_LOSS", f"sell limit {limit:.2f} is below the cost of {pos['cost']:.2f}: "
                                      "the owner's rule is never to be advised to sell at a loss")
            continue
        # BUY
        if limit > px * (1 + policy.max_buy_premium):
            block("BUY_ABOVE_MARKET", f"buy limit {limit:.2f} is more than {policy.max_buy_premium:.0%} above the market ({px:.2f})")
        elif limit < px * 0.70:
            out.append(Finding("warn", "LIMIT_UNLIKELY", f"buy limit {limit:.2f} is over 30% below the market ({px:.2f})", i))
        if deployable <= 0:
            block("CASH_BELOW_TARGET", f"cash is {view['cash_pct']:.1%}, at or under the {policy.cash_target:.0%} target: no new buys")
        elif notional > deployable * policy.max_ticket_share + 0.01 and notional > equity * policy.tranche_above:
            block("TICKET_TOO_LARGE", f"one ticket of ${notional:,.0f} uses more than {policy.max_ticket_share:.0%} "
                                      f"of the ${deployable:,.0f} deployable cash")
        new_weight = ((held.get(ticker) or {}).get("value", 0) + notional) / equity
        if new_weight > policy.max_position:
            block("POSITION_CAP", f"{ticker} would be {new_weight:.1%} of the portfolio, over the {policy.max_position:.0%} cap")
        buy_total += notional
        buys_by_ticker.setdefault(ticker, []).append((i, limit, notional))

    for ticker, legs in buys_by_ticker.items():
        total = sum(n for _, _, n in legs)
        if total > equity * policy.tranche_above and len({limit for _, limit, _ in legs}) < 2:
            out.append(Finding("block", "NOT_TRANCHED", f"${total:,.0f} of {ticker} in a single price level: the policy asks for "
                               "at least two tranches at different limits", legs[0][0]))
    if deployable > 0 and buy_total > deployable + 0.01:
        out.append(Finding("block", "CASH_FLOOR", f"buys total ${buy_total:,.0f} but only ${deployable:,.0f} is above "
                           f"the {policy.cash_target:.0%} cash target", None))
    for theme, w in view.get("themes", {}).items():
        if w > policy.max_theme:
            out.append(Finding("warn", "THEME_CONCENTRATION",
                               f"theme '{theme}' is {w:.1%} of the portfolio (flag above {policy.max_theme:.0%})"))
    out += _grounding(advice, view, policy)
    out.sort(key=lambda f: f.level != "block")
    return out


_NUMBER = re.compile(r"(?<![\w.])\$?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(%?)")
_UNIT_AFTER = re.compile(r"[\s-]?(day|week|month|year|session|tranche|share|x\b)", re.I)


def _known_numbers(obj, acc: set):
    if isinstance(obj, dict):
        for v in obj.values():
            _known_numbers(v, acc)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _known_numbers(v, acc)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        acc.add(abs(float(obj)))
        acc.add(abs(float(obj)) * 100)                    # ratios are usually quoted as percentages
    elif isinstance(obj, str):
        for m in _NUMBER.finditer(obj):
            acc.add(float(m.group(1).replace(",", "")))


def _grounding(advice: dict, view: dict, policy: Policy) -> list[Finding]:
    """Flag figures in the model's text that appear neither in the input nor in its own tickets.

    A cheap hallucination check: every price or percentage the model quotes should be one it
    was given, a policy number, or simple arithmetic on the tickets it wrote. Small whole
    numbers (counts, days), years and periods such as "50-day" are ignored, and a rounded
    figure matches the value it was rounded from. It warns rather than blocks: a derived
    figure can be legitimate, and the person reading the card is told to check it.
    """
    known: set[float] = set()
    _known_numbers(view, known)
    _known_numbers({k: v for k, v in asdict(policy).items() if k != "banned"}, known)
    for p in view["positions"]:
        known.add(abs(p["cost"] / p["price"] - 1) * 100)            # gain needed to get back to cost
    flows = {"BUY": 0.0, "SELL": 0.0}
    for tk in advice.get("tickets") or []:
        if isinstance(tk, dict):
            q, lim = _num(tk.get("qty")), _num(tk.get("limit"))
            _known_numbers({k: tk.get(k) for k in ("qty", "limit")}, known)
            if q and lim:
                known.add(q * lim)
                if tk.get("side") in flows:
                    flows[tk["side"]] += q * lim
    known.update(flows.values())                                    # "total buys $4,680"
    if view["equity"]:
        known.add(abs(view["cash"] - flows["BUY"] + flows["SELL"]) / view["equity"] * 100)   # cash % if everything fills

    def grounded(x: float) -> bool:
        slack = 0.5 if x == int(x) else 0.051                        # a whole number may be a rounded figure
        return any(abs(x - k) <= max(0.006 * k, slack) for k in known)

    texts = [("summary", advice.get("summary"))]
    texts += [(f"positions[{i}].note", p.get("note")) for i, p in enumerate(advice.get("positions") or []) if isinstance(p, dict)]
    texts += [(f"tickets[{i}].rationale", t.get("rationale")) for i, t in enumerate(advice.get("tickets") or []) if isinstance(t, dict)]
    out = []
    for where, text in texts:
        if not isinstance(text, str):
            continue
        loose = []
        for m in _NUMBER.finditer(text):
            x = float(m.group(1).replace(",", ""))
            if (x <= 31 and x == int(x) and not m.group(2)) or 1990 <= x <= 2100:
                continue                                    # counts, day numbers, years
            if _UNIT_AFTER.match(text, m.end()):
                continue                                    # "50-day average", "52-week high", "100 shares"
            if not grounded(x):
                loose.append(m.group(0))
        if loose:
            out.append(Finding("warn", "UNGROUNDED_NUMBER", f"{where} quotes figures not found in the input: {', '.join(loose[:5])}"))
    return out
