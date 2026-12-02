"""
Finnhub 测试：只调用 1 次公司新闻接口（AVGO 最近 7 天），确认免费 key 能用。
运行：python test_finnhub.py
"""
import json
import datetime as dt
import urllib.request
import urllib.parse
import urllib.error


def load_key(name):
    with open(".env", encoding="utf-8") as f:
        for line in f:
            if line.strip().startswith(name + "="):
                k = line.split("=", 1)[1].strip()
                if k and "粘贴" not in k:
                    return k
    raise SystemExit(f"❌ .env 里没找到 {name}")


key = load_key("FINNHUB_API_KEY")
today = dt.date.today()
url = "https://finnhub.io/api/v1/company-news?" + urllib.parse.urlencode({
    "symbol": "AVGO", "from": (today - dt.timedelta(days=7)).isoformat(),
    "to": today.isoformat(), "token": key})
try:
    with urllib.request.urlopen(url, timeout=30) as r:
        data = json.load(r)
except urllib.error.HTTPError as e:
    raise SystemExit(f"❌ HTTP {e.code}: {e.read().decode()[:300]}")

if isinstance(data, list):
    print(f"✅ 成功：拿到 AVGO 最近 7 天新闻 {len(data)} 条。前 3 条：")
    for a in data[:3]:
        t = dt.datetime.fromtimestamp(a["datetime"]).strftime("%m-%d %H:%M")
        print(f"  [{t}] {a['headline']}  ({a['source']})")
else:
    print("⚠️ 返回异常：", data)
