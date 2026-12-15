"""Run the trading logic without a broker: stub the moomoo SDK and the private
config so run_agent can be imported with no OpenD, account or API keys.
Used by the tests and by demo.py. Never imported by the live agent."""
import sys
import types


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


def install():
    """Call before `import run_agent`."""
    sys.modules.setdefault("moomoo", _stub_moomoo())
    cfg = types.ModuleType("config")
    cfg.PAPER_ACC_ID = 1          # dummy paper account id
    cfg.FORBIDDEN_ACC = {2}
    cfg.HOLDINGS = ["AAPL", "MSFT", "NVDA"]
    cfg.KEYWORDS = {}
    sys.modules["config"] = cfg
