"""Global event monitor on GDELT (free, no key): six classes of geopolitical and macro events.

For each class, today's share of news coverage is compared with the 7-day average: 1.5x is "heating up",
2.5x is "spiking". The newest headlines and the sectors likely to be affected are listed.
GDELT allows one request every 5 seconds, so a run takes 1-2 minutes; rate-limited topics reuse the last result.

Output: report_events.txt / report_events.json
"""
import json
import time
import datetime as dt
import urllib.request
import urllib.parse
import urllib.error

BASE = "https://api.gdeltproject.org/api/v2/doc/doc"
TOPICS = [
    ("抗议/骚乱", '(protest OR riot OR curfew OR unrest OR "general strike")',
     "当地股市/货币、消费、旅游；规模扩大或宵禁 → 风险资产承压"),
    ("军事冲突", '(airstrike OR "missile strike" OR invasion OR "military escalation" OR "troops")',
     "利好军工(LMT/NOC/RTX/ITA)、油价；利空航空、全球风险偏好"),
    ("能源供应", '("oil supply" OR "Strait of Hormuz" OR "Red Sea" OR "pipeline attack" OR "refinery fire" OR OPEC)',
     "油价↑ → 能源(XLE/XOM/CVX/MPC)受益；航空、运输、化工受损"),
    ("制裁/关税", '(sanctions OR tariffs OR "export controls" OR "trade war")',
     "半导体(SMH)/出口商受冲击；关注中美、对芯片的出口管制"),
    ("政局/紧急状态", '(coup OR "martial law" OR "state of emergency" OR "government collapse" OR impeachment)',
     "当地资产、相关 ADR；避险(黄金/美债/美元)"),
    ("金融压力", '("bank run" OR "debt crisis" OR "sovereign default" OR "bond yields surge" OR "credit downgrade")',
     "银行(XLF)、高估值成长股承压；美债收益率、VIX 上行"),
]
WARM, HOT = 1.5, 2.5
GAP = 12            # 请求间隔（秒）。官方说 5 秒一次，但 10/27 实测 5.5 秒仍被限流（HTTP 429）
BACKOFF = [20, 45]  # 429 后的重试等待
DEADLINE = 330      # 总时长上限（daily_brief 单步超时 400 秒），超时剩下的主题跳过
T0 = time.time()
last_call = [0.0]


def gdelt(params):
    wait = GAP - (time.time() - last_call[0])
    if wait > 0:
        time.sleep(wait)
    url = BASE + "?" + urllib.parse.urlencode(dict(params, format="json"))
    for attempt in range(len(BACKOFF) + 1):
        if time.time() - T0 > DEADLINE:
            raise RuntimeError("超过总时长上限，跳过")
        last_call[0] = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "trading-agent/1.0"}),
                                        timeout=40) as r:
                text = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < len(BACKOFF):
                time.sleep(BACKOFF[attempt]); continue
            raise RuntimeError(f"HTTP {e.code}")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise RuntimeError("GDELT 返回非 JSON：" + text[:150].replace("\n", " "))
    raise RuntimeError("GDELT 连续限流")


def daily_intensity(q):
    """mode=timelinevol：每个时间点该主题占全部监测新闻的百分比；按 UTC 日期取平均"""
    js = gdelt(dict(query=q, mode="timelinevol", timespan="10d"))
    series = (js.get("timeline") or [{}])[0].get("data") or []
    by_day = {}
    for p in series:
        day = str(p.get("date", ""))[:8]
        if day and isinstance(p.get("value"), (int, float)):
            by_day.setdefault(day, []).append(float(p["value"]))
    return {d: sum(v) / len(v) for d, v in sorted(by_day.items())}


def headlines(q, n=5):
    js = gdelt(dict(query=q + " sourcelang:english", mode="artlist", timespan="24h",
                    maxrecords=n * 3, sort="hybridrel"))
    seen, out = set(), []
    for a in js.get("articles") or []:
        t = (a.get("title") or "").strip()
        key = t.lower()[:60]
        if t and key not in seen:
            seen.add(key)
            out.append(dict(title=t, domain=a.get("domain"), country=a.get("sourcecountry"),
                            seen=a.get("seendate"), url=a.get("url")))
        if len(out) >= n:
            break
    return out


today_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
# 2026-10-28：GDELT 限流很严，每晚只能拿到 2–3 类。上次失败的主题排前面先查；
# 这次又被限流的，沿用 36 小时内上一次成功的结果（标"沿用"），保证 6 类都有数
try:
    with open("report_events.json", encoding="utf-8") as f:
        prev = {r["topic"]: r for r in json.load(f)}
except (FileNotFoundError, json.JSONDecodeError, KeyError, TypeError):
    prev = {}
STALE_H = 36
order = sorted(TOPICS, key=lambda t: 0 if prev.get(t[0], {}).get("error") or t[0] not in prev else 1)
res, lines = [], [f"【全球事件预警】GDELT 新闻热度（UTC {today_utc}，今天未结束的部分用来对比过去 7 个完整日）"]
for name, q, impact in order:
    row = dict(topic=name, impact=impact, at=f"{dt.datetime.now():%Y-%m-%d %H:%M}")
    try:
        days = daily_intensity(q)
        full = [d for d in days if d < today_utc]
        base_days = full[-8:-1] if len(full) >= 8 else full[:-1]
        latest = full[-1] if full else None
        base = sum(days[d] for d in base_days) / len(base_days) if base_days else None
        now = days.get(today_utc)
        ratio_y = days[latest] / base if latest and base else None          # 昨天（完整日）对比
        ratio_t = now / base if now is not None and base else None          # 今天到目前为止
        r = max(x for x in (ratio_y, ratio_t, 0) if x is not None)
        level = "🔴急升" if r >= HOT else ("🟠升温" if r >= WARM else "⚪正常")
        row.update(level=level, ratio_yesterday=ratio_y, ratio_today=ratio_t, base=base, series=days)
        lines.append(f"\n▶ {name}：{level}  昨天 {ratio_y or 0:.2f}× / 今天至今 {ratio_t or 0:.2f}×（相对 7 日均值）")
        lines.append(f"  可能影响：{impact}")
        if r >= WARM:
            hs = headlines(q)
            row["headlines"] = hs
            for h in hs:
                lines.append(f"  - {h['title']}（{h['domain']}，{h['country']}）")
    except Exception as e:
        old = prev.get(name, {})
        age = None
        if not old.get("error") and old.get("at"):
            age = (dt.datetime.now() - dt.datetime.strptime(old["at"], "%Y-%m-%d %H:%M")).total_seconds() / 3600
        if age is not None and age <= STALE_H:
            row = dict(old, stale_hours=round(age, 1))
            lines.append(f"\n▶ {name}：{old.get('level')}（本次 {e}，沿用 {age:.0f} 小时前结果）"
                         f"  昨天 {old.get('ratio_yesterday') or 0:.2f}×")
            lines.append(f"  可能影响：{impact}")
        else:
            row["error"] = str(e)
            lines.append(f"\n▶ {name}：❌ {e}")
    res.append(row)

hot = [r["topic"] for r in res if r.get("level", "").startswith(("🔴", "🟠"))]
lines.insert(1, "升温主题：" + ("、".join(hot) if hot else "无"))
lines.append(f"\n说明：热度是新闻占比，不是事件本身大小；升温只是提醒去看，要结合价格（油价、VIX、相关板块）确认。"
             f"\n生成时间：{dt.datetime.now():%Y-%m-%d %H:%M}")
out = "\n".join(lines)
with open("report_events.txt", "w", encoding="utf-8") as f:
    f.write(out)
with open("report_events.json", "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
print(out)
