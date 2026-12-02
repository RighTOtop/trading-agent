"""个人配置：从同目录的 config.json 读（config.json 不进 Git）。没有 config.json 时用下面的示例值。
复制 config.example.json 为 config.json，再填你自己的持仓和模拟盘账户号。
"""
import json
import os

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
try:
    with open(_PATH, encoding="utf-8") as f:
        CFG = json.load(f)
except FileNotFoundError:
    CFG = {}

HOLDINGS = CFG.get("holdings", ["AAPL", "MSFT", "NVDA"])          # 真实账户里要盯的股票（只读）
KEYWORDS = CFG.get("news_keywords", {})                           # 新闻相关性过滤词，没填就用代码小写
PAPER_ACC_ID = int(CFG.get("paper_acc_id", 0))                    # 模拟盘账户号
FORBIDDEN_ACC = set(CFG.get("forbidden_acc_ids", []))             # 永远不碰的账户
