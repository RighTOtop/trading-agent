"""SEC EDGAR filings, first hand (free, no key; the SEC asks for a contact in the User-Agent; 10 requests/second).

- 8-K: material events (results, M&A, executive changes, layoffs, impairments, new debt)
- Form 4: insider trades (open-market buys P and sells S only; grants, exercises and tax withholding are ignored)
- also flags 10-Q/10-K, offerings (424B, S-3) and large or activist holders (SC 13D)

    python -m trading_agent.collectors.sec_filings [--days 3] [TICKER ...]

Output: report_sec.txt / report_sec.json. Set SEC_USER_AGENT in .env.
"""
import argparse
import json
import time
import datetime as dt
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET

from trading_agent.settings import HOLDINGS
REAL = HOLDINGS
PAPER = ["MSFT", "AAPL", "NVDA", "AMD", "MU", "TSM", "META", "BRK.B"]   # ETF 没有公司公告，不查
DAYS = 7
MAX_FORM4 = 15          # 每只最多解析几份 Form 4
GAP = 0.15              # 请求间隔（秒），远低于 10 次/秒

ITEMS = {"1.01": "签重大协议", "1.02": "终止重大协议", "1.03": "破产", "1.05": "网络安全事件",
         "2.01": "完成收购/出售", "2.02": "公布业绩", "2.03": "新增债务", "2.04": "债务加速到期",
         "2.05": "重组/裁员", "2.06": "资产减值", "3.01": "退市/不合规通知", "3.02": "未登记增发",
         "3.03": "股东权利变更", "4.01": "更换审计师", "4.02": "旧财报不可依赖", "5.01": "控制权变更",
         "5.02": "高管/董事变动", "5.03": "章程变更", "5.07": "股东投票结果", "7.01": "公开披露(Reg FD)",
         "8.01": "其他重要事件", "9.01": "附件"}
ALERT_ITEMS = {"1.01", "1.02", "1.03", "1.05", "2.01", "2.03", "2.04", "2.05", "2.06",
               "3.01", "4.01", "4.02", "5.01", "5.02"}
OTHER_FORMS = {"10-Q": "季报", "10-K": "年报", "20-F": "年报(外国公司)", "6-K": "外国公司公告",
               "SC 13D": "大股东/激进投资者持股", "SC 13D/A": "大股东持股变更",
               "S-3": "增发注册", "424B5": "增发/发债", "424B2": "发债/票据"}


def load_env(name):
    try:
        with open(".env", encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith(name + "="):
                    return line.split("=", 1)[1].strip() or None
    except FileNotFoundError:
        pass
    return None


UA = load_env("SEC_USER_AGENT") or "trading-agent personal research"
last = [0.0]


def get(url, raw=False):
    wait = GAP - (time.time() - last[0])
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
    finally:
        last[0] = time.time()
    return data if raw else json.loads(data)


def cik_map():
    js = get("https://www.sec.gov/files/company_tickers.json")
    return {v["ticker"].upper(): int(v["cik_str"]) for v in js.values()}


def form4(cik, acc, doc):
    """解析一份 Form 4，返回公开市场买入/卖出明细"""
    doc = doc.split("/")[-1]                      # 去掉 xslF345X05/ 这种排版目录，取原始 XML
    url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}"
    root = ET.fromstring(get(url, raw=True))
    who = root.findtext(".//reportingOwner/reportingOwnerId/rptOwnerName") or "?"
    rel = root.find(".//reportingOwner/reportingOwnerRelationship")
    title = ""
    if rel is not None:
        title = rel.findtext("officerTitle") or ("董事" if rel.findtext("isDirector") in ("1", "true") else "") \
            or ("10%股东" if rel.findtext("isTenPercentOwner") in ("1", "true") else "")
    out = []
    for t in root.findall(".//nonDerivativeTable/nonDerivativeTransaction"):
        code = t.findtext("transactionCoding/transactionCode")
        if code not in ("P", "S"):
            continue
        sh = float(t.findtext("transactionAmounts/transactionShares/value") or 0)
        px = float(t.findtext("transactionAmounts/transactionPricePerShare/value") or 0)
        out.append(dict(who=who, title=title, side="买入" if code == "P" else "卖出",
                        shares=sh, price=px, value=round(sh * px)))
    return out


def scan(ticker, cik, since):
    js = get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    r = js["filings"]["recent"]
    filings, trades, n4 = [], [], 0
    for i, form in enumerate(r["form"]):
        date = r["filingDate"][i]
        if date < since:
            break                                  # recent 按时间倒序
        acc, doc = r["accessionNumber"][i], r["primaryDocument"][i]
        link = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}"
        if form in ("8-K", "8-K/A"):
            codes = [c.strip() for c in (r["items"][i] or "").split(",") if c.strip()]
            labels = [ITEMS.get(c, c) for c in codes if c != "9.01"]
            filings.append(dict(ticker=ticker, date=date, form=form, items=codes, what="、".join(labels) or "8-K",
                                alert=any(c in ALERT_ITEMS for c in codes), url=link,
                                desc=r["primaryDocDescription"][i]))
        elif form == "4" and n4 < MAX_FORM4:
            n4 += 1
            try:
                for t in form4(cik, acc, doc):
                    trades.append(dict(t, ticker=ticker, date=date, url=link))
            except Exception as e:
                trades.append(dict(ticker=ticker, date=date, error=str(e)[:80]))
        elif form in OTHER_FORMS:
            filings.append(dict(ticker=ticker, date=date, form=form, what=OTHER_FORMS[form],
                                alert=form.startswith(("SC 13D", "424B", "S-3")), url=link))
    return filings, trades


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tickers", nargs="*")
    ap.add_argument("--days", type=int, default=DAYS)
    a = ap.parse_args()
    days = a.days
    tickers = list(dict.fromkeys(t.upper() for t in a.tickers)) or REAL + PAPER
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    try:
        ciks = cik_map()
    except urllib.error.HTTPError as e:
        msg = f"❌ SEC 拒绝访问（HTTP {e.code}）。在 .env 加一行：SEC_USER_AGENT=trading-agent 你的邮箱"
        with open("report_sec.txt", "w", encoding="utf-8") as f:
            f.write(msg + "\n")
        json.dump(dict(error=msg), open("report_sec.json", "w", encoding="utf-8"), ensure_ascii=False)
        print(msg); return
    res = dict(as_of=f"{dt.datetime.now():%Y-%m-%d %H:%M}", days=days, filings=[], insider={}, errors=[])
    for t in tickers:
        cik = ciks.get(t.replace(".", "-")) or ciks.get(t)
        if not cik:
            res["errors"].append(f"{t}: 没有 CIK"); continue
        try:
            fl, tr = scan(t, cik, since)
        except Exception as e:
            res["errors"].append(f"{t}: {str(e)[:80]}"); continue
        res["filings"] += fl
        ok = [x for x in tr if "error" not in x]
        buy = sum(x["value"] for x in ok if x["side"] == "买入")
        sell = sum(x["value"] for x in ok if x["side"] == "卖出")
        if ok:
            res["insider"][t] = dict(buy_usd=buy, sell_usd=sell, n_buy=sum(x["side"] == "买入" for x in ok),
                                     n_sell=sum(x["side"] == "卖出" for x in ok),
                                     top=sorted(ok, key=lambda x: -x["value"])[:3])

    lines = [f"【SEC 公告】最近 {days} 天（{since} 起）  ★ = 真实持仓；⚠️ = 重要事项",
             "8-K / 其他公告："]
    fl = sorted(res["filings"], key=lambda x: x["date"], reverse=True)
    for x in fl:
        star = "★" if x["ticker"] in REAL else " "
        lines.append(f"{star}{'⚠️' if x['alert'] else '  '} {x['date']} {x['ticker']:5s} {x['form']:7s} {x['what']}")
    if not fl:
        lines.append("  （无）")
    lines.append("\n内部人公开市场买卖（Form 4，只算 P 买入 / S 卖出；买入比卖出更有信息量）：")
    for t, v in res["insider"].items():
        star = "★" if t in REAL else " "
        flag = "🟢内部人买入 " if v["buy_usd"] else ""
        tops = "；".join(f"{x['who']}({x['title'] or '-'}) {x['side']} {x['shares']:,.0f} 股 ${x['value']:,.0f}"
                        for x in v["top"])
        lines.append(f"{star} {t:5s} {flag}买 ${v['buy_usd']:,.0f}（{v['n_buy']} 笔） 卖 ${v['sell_usd']:,.0f}"
                     f"（{v['n_sell']} 笔）  {tops}")
    if not res["insider"]:
        lines.append("  （无）")
    if res["errors"]:
        lines.append("\n未查到：" + "；".join(res["errors"]))
    out = "\n".join(lines) + f"\n\n生成时间：{res['as_of']}\n"
    with open("report_sec.txt", "w", encoding="utf-8") as f:
        f.write(out)
    with open("report_sec.json", "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(out)


if __name__ == "__main__":
    main()
