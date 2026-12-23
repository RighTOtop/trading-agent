"""Strategy and risk parameters for the paper account.

Every number here is enforced by code (signals.py, risk.py), not by the model.
The dated notes say when the owner approved a change and what evidence backed
it; the evidence itself is in docs/lessons.md.
"""
import re

# ---- strategy (docs/strategy.md) -------------------------------------------
CORE = {"QQQ": 0.20, "SMH": 0.20, "MSFT": 0.10, "AAPL": 0.10}    # target weights, 60% in total
ETFS = {"QQQ", "SMH"}
SAT = ["GOOG", "AVGO", "NVDA", "AMD", "ORCL", "MU", "TSM", "META"]
SAT_SLOT = 0.06                   # each satellite targets 6% (30% / 5 names)
HIGH_WINDOW = 60                  # "recent high" = highest close of the last 60 trading days
DIP_STEP = 0.08                   # core: a base batch, then one more batch per 8% drop from the high
MAX_BATCHES = 3                   # base, -8%, -16%; a standard batch is 1/3 of the target
SIZE_MIN, SIZE_MAX = 0.5, 1.5     # 2026-10-24: the model may size a batch 0.5x-1.5x; one batch per ticker per day
VOL_MULT = 0.0                    # 2026-10-27: volume filter removed (0 = ignore volume); backtest in docs/lessons.md

# Idea sleeve: single test ideas the owner approved by name. ticker -> (max weight, why).
IDEAS = {"TTWO": (0.02, "pre-launch run-up test ahead of GTA 6 (released 2026-11-19)")}
# Ideas that have ended: if still held, code sells them; they can no longer be bought.
IDEA_EXIT = {"TTWO": "GTA 6 launched 2026-11-19; sold the news (about -7.7% unrealised), test closed"}
MAX_IDEA_TOTAL = 0.05             # all idea positions together <= 5%

# Defensive sleeve (v0.2, 2026-10-27): mechanical. Open if not held; rebalance on the first run of a quarter.
DEFENSIVE = {"XLE": 0.05, "XLV": 0.05, "BRK.B": 0.05}
DEF_BAND = 0.20                   # rebalance only when a position is more than 20% off target (4%-6%)

TECH = set(CORE) | set(SAT)       # tech bucket: the 4 core names + 8 satellites (and their options)
TECH_CAP = 0.75                   # satellite/option buys may not push tech above 75% (core buys are exempt, as in the backtest)

# Earnings blackout (2026-10-29): no new position within N trading days of that stock's earnings.
EARN_SAT_DAYS = 2                 # satellites; a blocked breakout is released after earnings if still above MA50
EARN_CORE_BASE_DAYS = 5           # core: only the first (base) batch waits; -8%/-16% batches are not delayed

# ---- hard risk limits (risk.py rejects anything outside them) ---------------
MAX_STOCK_W = 0.10                # single stock <= 10% of equity (ETFs are exempt)
MAX_ETF_W = 0.25                  # single ETF cap (20% target plus headroom)
MAX_OPT_TRADE = 0.01              # one option trade <= 1%
MAX_OPT_TOTAL = 0.05              # all options <= 5%
MIN_CASH = 0.05                   # cash >= 5% at all times
SAT_STOP = -0.08                  # satellite stop-loss at -8%
DD_PAUSE = 0.15                   # drawdown >= 15% from peak: no new positions
PRICE_BAND = 0.005                # limit price within 0.5% of the reference price
MAX_ORDERS = 8                    # per run
OPT_MIN_DAYS = 30                 # options must have >= 30 days to expiry

OPT_RE = re.compile(r"^US\.[A-Z.]+\d{6}[CP]\d+$")   # moomoo option code, e.g. US.NVDA261218C190000
BUCKETS = ("core", "satellite", "option", "idea", "defensive")


def tech_of(code: str) -> bool:
    """Is this position part of the tech bucket? Options count by their underlying."""
    m = re.match(r"^US\.([A-Z.]+?)(\d{6}[CP]\d+)?$", code)
    return bool(m) and m.group(1) in TECH
