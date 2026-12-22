"""Fed and macro odds, and the economic data calendar.

- Polymarket (public market data, no key): prediction-market odds for the Fed decision, the number of cuts and
  recession. It stands in for CME FedWatch, which has no free API. Thin markets are noisy: volume is reported.
- FRED release dates: CPI, payrolls, PCE, GDP, PPI and others due in the next 14 days.
- FOMC meeting dates, maintained by hand below from the Federal Reserve's published schedule.

Output: report_odds.txt / report_odds.json
"""
import json
import time
import datetime as dt
import urllib.request
import urllib.parse

GAMMA = "https://gamma-api.polymarket.com/public-search"
# 主题：(名称, 搜索词, 标题必须包含其一)
TOPICS = [
    ("联储利率决议", "Fed decision", ["fed decision", "fed interest rate", "fomc"]),
    ("今年降息次数", "Fed rate cuts 2026", ["rate cut", "rate hike"]),
    ("美国衰退", "US recession", ["recession"]),
    ("美国通胀", "US inflation CPI", ["us inflation", "u.s. inflation", "us cpi", "us annual inflation"]),
]
PER_TOPIC = 2
MIN_VOLUME = 50_000                  # 成交量太小的盘口不看
FRED_RELEASES = {"Consumer Price Index": "CPI 通胀", "Employment Situation": "非农就业",
                 "Personal Income and Outlays": "PCE/个人收支", "Gross Domestic Product": "GDP",
                 "Producer Price Index": "PPI", "Advance Monthly Sales for Retail": "零售销售",
                 "Job Openings and Labor Turnover": "JOLTS 职位空缺",
                 "Unemployment Insurance Weekly Claims": "初请失业金",
                 "Surveys of Consumers": "密歇根消费者信心"}
# 美联储官网 2026 年 FOMC 日程（决议日 = 会议第二天，美东 14:00 = 墨尔本次日约 05:00–06:00）
FOMC_2026 = ["2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29",
             "2026-09-16", "2026-10-28", "2026-12-09"]
AHEAD = 14


def load_key(name):
    try:
        with open(".env", encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith(name + "="):
                    return line.split("=", 1)[1].strip() or None
    except FileNotFoundError:
        pass
    return None


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "trading-agent"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def as_list(x):
    if isinstance(x, str):
        try:
            return json.loads(x)
        except json.JSONDecodeError:
            return []
    return x or []


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def yes_prob(m):
    """市场的"是"概率：优先 outcomePrices 里 Yes 那一项，其次 lastTradePrice"""
    outs, prices = as_list(m.get("outcomes")), as_list(m.get("outcomePrices"))
    for o, p in zip(outs, prices):
        if str(o).lower() == "yes":
            return num(p)
    if prices:
        return num(prices[0])
    return num(m.get("lastTradePrice")) or None


def polymarket(today):
    res = []
    for name, q, kws in TOPICS:
        try:
            js = get(GAMMA + "?" + urllib.parse.urlencode({"q": q, "limit_per_type": 20}))
        except Exception as e:
            res.append(dict(topic=name, error=str(e)[:100])); continue
        evs = []
        for ev in js.get("events") or []:
            title = (ev.get("title") or "").strip()
            end = (ev.get("endDate") or "")[:10]
            vol = num(ev.get("volume"))
            if ev.get("closed") or not any(k in title.lower() for k in kws) or (end and end < today) or vol < MIN_VOLUME:
                continue
            mk = []
            for m in ev.get("markets") or []:
                if m.get("closed"):
                    continue
                p = yes_prob(m)
                if p is None:
                    continue
                mk.append(dict(label=m.get("groupItemTitle") or m.get("question") or "", prob=round(p, 3),
                               volume=round(num(m.get("volumeNum") or m.get("volume")))))
            if mk:
                mk.sort(key=lambda x: -x["prob"])
                evs.append(dict(title=title, end=end, volume=round(vol), markets=mk[:6],
                                url=f"https://polymarket.com/event/{ev.get('slug', '')}"))
        evs.sort(key=lambda e: (e["end"] or "9999", -e["volume"]))
        res.append(dict(topic=name, events=evs[:PER_TOPIC]))
        time.sleep(0.5)
    return res


def fred_calendar(today, key):
    end = (dt.date.fromisoformat(today) + dt.timedelta(days=AHEAD)).isoformat()
    q = dict(api_key=key, file_type="json", realtime_start=today, realtime_end=end, limit=1000,
             order_by="release_date", sort_order="asc", include_release_dates_with_no_data="true")
    js = get("https://api.stlouisfed.org/fred/releases/dates?" + urllib.parse.urlencode(q))
    out, seen = [], set()
    for r in js.get("release_dates", []):
        if not (today <= r["date"] <= end):
            continue
        label = next((v for k, v in FRED_RELEASES.items() if r["release_name"].startswith(k)), None)
        if label and (r["date"], label) not in seen:
            seen.add((r["date"], label))
            out.append(dict(date=r["date"], name=label, fred=r["release_name"]))
    return out


def main():
    today = dt.date.today().isoformat()
    res = dict(as_of=f"{dt.datetime.now():%Y-%m-%d %H:%M}", polymarket=polymarket(today), calendar=[], fomc=None)
    nxt = [d for d in FOMC_2026 if d >= today]
    if nxt:
        res["fomc"] = dict(date=nxt[0], days=(dt.date.fromisoformat(nxt[0]) - dt.date.today()).days)
    key = load_key("FRED_API_KEY")
    try:
        res["calendar"] = fred_calendar(today, key) if key else []
        if not key:
            res["calendar_error"] = ".env 里没有 FRED_API_KEY"
    except Exception as e:
        res["calendar_error"] = str(e)[:100]

    lines = ["【联储与宏观概率】（Polymarket 预测市场，括号里是该盘口成交量；量小的仅供参考）"]
    if res["fomc"]:
        lines.append(f"下次 FOMC 决议：{res['fomc']['date']}（{res['fomc']['days']} 天后，美东 14:00 = 墨尔本次日早上）")
    for t in res["polymarket"]:
        if t.get("error"):
            lines.append(f"- {t['topic']}：❌ {t['error']}"); continue
        if not t["events"]:
            lines.append(f"- {t['topic']}：没找到活跃盘口"); continue
        for e in t["events"]:
            mk = "；".join(f"{m['label']} {m['prob']:.0%}" for m in e["markets"])
            lines.append(f"- {t['topic']}｜{e['title']}（截止 {e['end']}，量 ${e['volume']:,.0f}）：{mk}")
    lines.append(f"\n【未来 {AHEAD} 天经济数据】（FRED 发布日程；美东 8:30 发布 = 墨尔本 23:30，美国 11/1 换冬令时后为 00:30）")
    for c in res["calendar"]:
        wd = "一二三四五六日"[dt.date.fromisoformat(c["date"]).weekday()]
        lines.append(f"- {c['date']}（周{wd}）{c['name']}")
    if not res["calendar"]:
        lines.append(f"  （无{'：' + res['calendar_error'] if res.get('calendar_error') else ''}）")
    out = "\n".join(lines) + f"\n\n生成时间：{res['as_of']}\n"
    with open("report_odds.txt", "w", encoding="utf-8") as f:
        f.write(out)
    with open("report_odds.json", "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(out)


if __name__ == "__main__":
    main()
