"""Test setup: stub the moomoo SDK and the private config so the trading
logic can be imported and tested without OpenD, a broker account or secrets."""
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _stub_moomoo():
    m = types.ModuleType("moomoo")

    class _Enum:
        def __getattr__(self, name):
            return name

    for name in ("TrdMarket", "TrdSide", "OrderType", "SecurityFirm", "KLType",
                 "AuType", "Currency", "OptionType"):
        setattr(m, name, _Enum())

    class TrdEnv:
        SIMULATE = "SIMULATE"
        REAL = "REAL"

    m.TrdEnv = TrdEnv
    m.RET_OK = 0
    m.OpenQuoteContext = m.OpenSecTradeContext = object
    return m


sys.modules.setdefault("moomoo", _stub_moomoo())

cfg = types.ModuleType("config")
cfg.PAPER_ACC_ID = 1          # dummy paper account id for tests
cfg.FORBIDDEN_ACC = {2}
cfg.HOLDINGS = ["AAPL", "MSFT", "NVDA"]
cfg.KEYWORDS = {}
sys.modules["config"] = cfg
