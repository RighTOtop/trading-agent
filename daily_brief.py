"""
每日简报：一键运行全部数据脚本，合并成 brief_input.txt（另存一份带日期的到 briefs 文件夹）。
跑完对 Claude 说"看简报"。
运行：python daily_brief.py   （或双击 run_brief.bat）
前提：moomoo OpenD 已打开并登录。
"""
import os
import sys
import subprocess
import datetime as dt
import socket

STEPS = [
    ("持仓体检", "real_portfolio_check.py", "report_real.txt"),
    ("大盘与盘前", "market_overview.py", "report_market.txt"),
    ("关键价位", "price_levels.py", "report_levels.txt"),
    ("宏观与财报", "macro_earnings.py", "report_macro.txt"),
    ("联储概率与数据日程", "macro_odds.py", "report_odds.txt"),   # 2026-10-27 新增：Polymarket + FRED 日程
    ("新闻", "news_fetch.py", "report_news.txt"),
    ("SEC 公告", "sec_filings.py", "report_sec.txt"),             # 2026-10-27 新增：8-K + 内部人买卖
    ("分析师评级", "analyst_fetch.py", "report_analyst.txt"),
    ("市场扫描", "market_scan.py", "report_scan.txt"),
    ("全球事件", "event_watch.py", "report_events.txt"),   # 2026-10-27 新增：GDELT，无需密钥、不依赖 OpenD
    ("价值扫描", "value_scan.py", "report_value.txt"),     # 2026-10-27 新增：每周一跑（见下）
]
WEEKLY = {"value_scan.py": 0}   # 脚本 -> 星期几跑（0=周一）；报告超过 7 天也会补跑

# 检查 OpenD
s = socket.socket(); s.settimeout(2)
opend_ok = s.connect_ex(("127.0.0.1", 11111)) == 0
s.close()
if not opend_ok:
    print("⚠️ OpenD 没开：持仓和价位两项会跳过。建议先打开 OpenD 再运行。")

env = dict(os.environ, PYTHONIOENCODING="utf-8")
status = []
for name, script, report in STEPS:
    if not opend_ok and script in ("real_portfolio_check.py", "market_overview.py", "price_levels.py", "market_scan.py"):
        status.append(f"⏭ {name}：OpenD 未开，跳过")
        continue
    if script in WEEKLY:
        fresh = os.path.exists(report) and (dt.datetime.now().timestamp() - os.path.getmtime(report)) < 6.5 * 86400
        if dt.date.today().weekday() != WEEKLY[script] and fresh:
            status.append(f"⏭ {name}：每周跑一次，今天不跑"); continue
    print(f"▶ {name} ...", flush=True)
    try:
        r = subprocess.run([sys.executable, script], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=400, env=env)
        ok = r.returncode == 0 and os.path.exists(report)
        status.append(f"{'✅' if ok else '❌'} {name}"
                      + ("" if ok else f"：{(r.stderr or r.stdout)[-300:]}"))
    except subprocess.TimeoutExpired:
        status.append(f"❌ {name}：超时")

now = dt.datetime.now()
parts = [f"# 每日简报原始数据  {now:%Y-%m-%d %H:%M}", "\n".join(status)]
for name, _, report in STEPS:
    if os.path.exists(report):
        with open(report, encoding="utf-8") as f:
            parts.append(f"\n\n######## {name} ########\n" + f.read())
# 模拟盘日志（run_agent.py 生成）
paper = os.path.join("agent", "report_paper.txt")
if os.path.exists(paper):
    with open(paper, encoding="utf-8") as f:
        parts.append("\n\n######## 模拟盘日志 ########\n" + f.read())

text = "\n".join(parts)
with open("brief_input.txt", "w", encoding="utf-8") as f:
    f.write(text)
os.makedirs("briefs", exist_ok=True)
with open(os.path.join("briefs", f"brief_input_{now:%Y%m%d_%H%M}.txt"), "w", encoding="utf-8") as f:
    f.write(text)

print("\n".join(status))
print("\n✅ 完成，已生成 brief_input.txt。对 Claude 说：看简报")
