"""
价值扫描（巴菲特"日本商社"思路）：低估值、低关注、分红稳定、资产负债表干净。
数据：Finnhub 免费接口 /stock/metric（基本财务指标），约 100 只，耗时约 2 分钟（免费额度每分钟 60 次）。
输出：report_value.txt（可读）+ report_value.json。这是研究候选，不是买入建议。
运行：python value_scan.py      建议每周跑一次，不必每天。
"""
import json
import time
import datetime as dt
import urllib.request
import urllib.parse
import urllib.error

# 分组只用于展示和判断负债率是否适用（银行/保险的负债率没有可比性）
UNIVERSE = {
    "金融": ["JPM", "BAC", "WFC", "C", "USB", "PNC", "TFC", "MET", "PRU", "AIG", "ALL", "TRV", "CB", "AFL", "BRK.B"],
    "能源": ["XOM", "CVX", "COP", "EOG", "MPC", "VLO", "PSX", "OXY", "DVN"],
    "必需消费": ["KO", "PEP", "PG", "KMB", "GIS", "KHC", "MO", "PM", "CL", "KR"],
    "医疗": ["JNJ", "MRK", "PFE", "BMY", "ABBV", "CVS", "GILD", "AMGN", "MDT"],
    "工业": ["MMM", "CAT", "DE", "UPS", "FDX", "LMT", "GD", "NOC", "RTX", "HON", "EMR", "ITW", "CMI"],
    "通信": ["VZ", "T", "CMCSA"],
    "材料": ["DOW", "LYB", "NEM", "NUE"],
    "公用事业": ["DUK", "SO", "D", "EXC", "AEP"],
    "可选消费": ["HD", "LOW", "TGT", "F", "GM", "BBY", "MCD"],
    "成熟科技": ["IBM", "INTC", "CSCO", "TXN", "QCOM", "HPQ"],
}
NO_LEVERAGE_CHECK = {"金融"}
# 筛选门槛（可改）
MAX_PE, MAX_PB, MIN_YIELD, MIN_ROE, MAX_DE = 16, 2.5, 2.5, 10, 1.5


def load_key(name):
    with open(".env", encoding="utf-8") as f:
        for line in f:
            if line.strip().startswith(name + "="):
                return line.split("=", 1)[1].strip()
    raise SystemExit(f"❌ .env 里没找到 {name}")


def pick(m, *names):
    for n in names:
        v = m.get(n)
        if isinstance(v, (int, float)):
            return float(v)
    return None


key = load_key("FINNHUB_API_KEY")
rows, fails = [], []
for sector, ticks in UNIVERSE.items():
    for t in ticks:
        url = "https://finnhub.io/api/v1/stock/metric?" + urllib.parse.urlencode(
            {"symbol": t, "metric": "all", "token": key})
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                m = json.load(r).get("metric") or {}
        except urllib.error.HTTPError as e:
            fails.append(f"{t}: HTTP {e.code}")
            if e.code in (401, 403):
                raise SystemExit("❌ Finnhub 拒绝访问 /stock/metric（可能是付费接口或密钥问题），停止。")
            time.sleep(1.1); continue
        except Exception as e:
            fails.append(f"{t}: {e}"); time.sleep(1.1); continue
        time.sleep(1.1)
        if not m:
            fails.append(f"{t}: 无数据"); continue
        rows.append(dict(
            t=t, sector=sector,
            pe=pick(m, "peTTM", "peBasicExclExtraTTM", "peExclExtraTTM"),
            pb=pick(m, "pbQuarterly", "pbAnnual", "pb"),
            yld=pick(m, "dividendYieldIndicatedAnnual", "currentDividendYieldTTM"),
            roe=pick(m, "roeTTM", "roeRfy"),
            de=pick(m, "totalDebt/totalEquityQuarterly", "totalDebt/totalEquityAnnual"),
            div_g5=pick(m, "dividendGrowthRate5Y"),
            ret52=pick(m, "52WeekPriceReturnDaily"),
            from_hi=None,
            mcap=pick(m, "marketCapitalization"),
        ))

# 门槛 + 打分（越低估、分红越高、ROE 越高、越没人关注 → 分越高）
cands = []
for r in rows:
    fails_why = []
    if r["pe"] is None or not (0 < r["pe"] <= MAX_PE): fails_why.append("PE")
    if r["pb"] is None or r["pb"] > MAX_PB: fails_why.append("PB")
    if r["yld"] is None or r["yld"] < MIN_YIELD: fails_why.append("股息")
    if r["roe"] is None or r["roe"] < MIN_ROE: fails_why.append("ROE")
    if r["sector"] not in NO_LEVERAGE_CHECK and r["de"] is not None and r["de"] > MAX_DE: fails_why.append("负债")
    r["miss"] = fails_why
    if len(fails_why) <= 1:                      # 最多差一项也列出来（标注差在哪）
        cands.append(r)


def rank(vals, reverse=False):
    s = sorted(v for v in vals if v is not None)
    return lambda v: 0.5 if v is None or not s else (sum(x <= v for x in s) / len(s) if not reverse else 1 - sum(x < v for x in s) / len(s))


rp, rb, ry, rr, r52 = (rank([c[k] for c in cands]) for k in ("pe", "pb", "yld", "roe", "ret52"))
for c in cands:
    c["score"] = round((1 - rp(c["pe"])) * .25 + (1 - rb(c["pb"])) * .25 + ry(c["yld"]) * .2
                       + rr(c["roe"]) * .15 + (1 - r52(c["ret52"])) * .15 - .15 * len(c["miss"]), 3)
cands.sort(key=lambda c: -c["score"])


def f(v, fmt):
    return "—".rjust(int(fmt.lstrip("+").split(".")[0])) if v is None else format(v, fmt)


lines = [f"【价值扫描】{dt.date.today()}  共查 {len(rows)} 只，入围 {len(cands)} 只",
         f"门槛：PE ≤ {MAX_PE}，PB ≤ {MAX_PB}，股息率 ≥ {MIN_YIELD}%，ROE ≥ {MIN_ROE}%，负债/权益 ≤ {MAX_DE}（金融股不看负债）；最多差一项",
         "排序：低 PE/PB、高股息、高 ROE、过去一年涨得少（低关注）综合打分。回购数据免费接口没有，入选后要手动核对。", ""]
lines.append(f"{'代码':6s} {'行业':6s} {'PE':>5s} {'PB':>5s} {'股息%':>5s} {'ROE%':>5s} {'负债':>5s} {'5年股息增速':>8s} {'近1年':>6s}  差项")
for c in cands[:25]:
    lines.append(f"{c['t']:6s} {c['sector']:6s} {f(c['pe'], '5.1f')} {f(c['pb'], '5.2f')} {f(c['yld'], '5.2f')} "
                 f"{f(c['roe'], '5.1f')} {f(c['de'], '5.2f')} {f(c['div_g5'], '8.1f')} {f(c['ret52'], '+6.1f')}%  {'、'.join(c['miss']) or '—'}")
if fails:
    lines.append("\n失败：" + "；".join(fails))
lines.append(f"\n生成时间：{dt.datetime.now():%Y-%m-%d %H:%M}")
out = "\n".join(lines)
with open("report_value.txt", "w", encoding="utf-8") as fo:
    fo.write(out)
with open("report_value.json", "w", encoding="utf-8") as fo:
    json.dump(dict(asof=str(dt.date.today()), candidates=cands, all=rows), fo, ensure_ascii=False, indent=1)
print(out)
