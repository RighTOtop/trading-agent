"""Macro backdrop (FRED) and the earnings calendar (Finnhub, Alpha Vantage) -> report_macro.txt
"""
import json
import datetime as dt
import urllib.request
import urllib.parse
import urllib.error

from trading_agent.settings import HOLDINGS
TICKERS = list(dict.fromkeys(HOLDINGS + [
           "NVDA", "MSFT", "META", "AMZN", "AAPL", "TSM"]))   # 持仓 + 影响 AI 情绪的大公司
FRED_SERIES = [
    ("DFF", "联邦基金利率", "%"),
    ("DGS2", "2 年期美债收益率", "%"),
    ("DGS10", "10 年期美债收益率", "%"),
    ("VIXCLS", "VIX 恐慌指数", ""),
    ("CPIAUCSL", "CPI 同比", "yoy"),
    ("UNRATE", "失业率", "%"),
]


def load_key(name):
    with open(".env", encoding="utf-8") as f:
        for line in f:
            if line.strip().startswith(name + "="):
                k = line.split("=", 1)[1].strip()
                if k and "粘贴" not in k:
                    return k
    return None


def get(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


today = dt.date.today()
lines = []

# ---------- 宏观 ----------
fred = load_key("FRED_API_KEY")
lines.append("【宏观环境】")
if not fred:
    lines.append("⚠️ .env 里没有 FRED_API_KEY")
else:
    for sid, name, unit in FRED_SERIES:
        try:
            q = {"series_id": sid, "api_key": fred, "file_type": "json",
                 "sort_order": "desc", "limit": 400}
            obs = get("https://api.stlouisfed.org/fred/series/observations?" + urllib.parse.urlencode(q))["observations"]
            obs = [o for o in obs if o["value"] not in (".", "")]
            if unit == "yoy":
                cur = float(obs[0]["value"]); yr = float(obs[12]["value"])
                prev = float(obs[1]["value"]); prev_yr = float(obs[13]["value"])
                lines.append(f"- {name}：{(cur/yr-1)*100:.2f}%（上月 {(prev/prev_yr-1)*100:.2f}%，数据月份 {obs[0]['date'][:7]}）")
            else:
                cur = float(obs[0]["value"])
                # 约一个月前（日度数据取第 21 个交易日，月度数据取上月）
                back = obs[21] if sid in ("DFF", "DGS2", "DGS10", "VIXCLS") and len(obs) > 21 else obs[1]
                chg = cur - float(back["value"])
                lines.append(f"- {name}：{cur:.2f}{unit}（较 {back['date']} {chg:+.2f}，最新 {obs[0]['date']}）")
        except Exception as e:
            lines.append(f"- {name}：❌ {e}")

# ---------- 财报：Finnhub（30 天内，带盘前/盘后）+ Alpha Vantage（补 3 个月）----------
import csv, io, time
HOLD = HOLDINGS
events = {}   # symbol -> dict(date, hour, eps, src)
fh = load_key("FINNHUB_API_KEY")
if fh:
    for t in TICKERS:
        q = {"symbol": t, "from": today.isoformat(),
             "to": (today + dt.timedelta(days=30)).isoformat(), "token": fh}
        try:
            for c in get("https://finnhub.io/api/v1/calendar/earnings?" + urllib.parse.urlencode(q)).get("earningsCalendar", []):
                sym = "GOOG" if c["symbol"] == "GOOGL" else c["symbol"]
                if sym not in events or c["date"] < events[sym]["date"]:
                    events[sym] = dict(date=c["date"], hour=c.get("hour", ""), eps=c.get("epsEstimate"), src="FH")
        except Exception:
            pass
        time.sleep(1.1)
av = load_key("ALPHAVANTAGE_API_KEY")
if av:
    try:
        url = "https://www.alphavantage.co/query?" + urllib.parse.urlencode(
            {"function": "EARNINGS_CALENDAR", "horizon": "3month", "apikey": av})
        with urllib.request.urlopen(url, timeout=60) as r:
            text = r.read().decode("utf-8")
        if text.startswith("symbol"):
            for r in csv.DictReader(io.StringIO(text)):
                sym = "GOOG" if r["symbol"] == "GOOGL" else r["symbol"]
                if sym in TICKERS and sym not in events:
                    events[sym] = dict(date=r["reportDate"], hour="", eps=r["estimate"] or None, src="AV")
    except Exception:
        pass

# 官方确认的日期覆盖估算（earnings_confirmed.json，手动维护）
try:
    with open("earnings_confirmed.json", encoding="utf-8") as f:
        for sym, c in json.load(f).items():
            if sym.startswith("_") or c["date"] < today.isoformat():
                continue
            e = events.get(sym, {})
            if e and e.get("date") != c["date"]:
                c = dict(c, moved_from=e["date"])
            events[sym] = dict(e, date=c["date"], hour=c.get("hour") or e.get("hour", ""),
                               src="OK", moved_from=c.get("moved_from"))
except FileNotFoundError:
    pass

lines.append("\n【未来财报】（★ = 你的持仓；✔ = 官方确认，其余为估算）")
for sym, e in sorted(events.items(), key=lambda kv: kv[1]["date"]):
    days = (dt.date.fromisoformat(e["date"]) - today).days
    hour = {"bmo": "盘前", "amc": "盘后", "dmh": "盘中"}.get(e["hour"], "")
    eps = e.get("eps")
    eps_s = f"预期EPS {float(eps):.2f}" if eps not in (None, "") else ""
    tag = "✔" if e.get("src") == "OK" else " "
    moved = f"（原估算 {e['moved_from']}，已更正）" if e.get("moved_from") else ""
    lines.append(f"{'★' if sym in HOLD else ' '}{tag} {e['date']}（{days} 天后）{sym:5s} {hour} {eps_s}{moved}")
miss = [t for t in HOLD if t not in events]
if miss:
    lines.append(f"  （未查到：{', '.join(miss)}）")

out = "\n".join(lines) + f"\n\n生成时间：{dt.datetime.now():%Y-%m-%d %H:%M}\n"
with open("report_macro.txt", "w", encoding="utf-8") as f:
    f.write(out)
print(out)
