"""Human-readable text for machine codes, in English and Chinese.

Code decides with *codes* (`SAT_NO_BREAKOUT`), people read *messages*. Keeping
the two apart means logs can be counted by code while the owner reads the
journal in their own language. The Chinese strings are the ones the live system
has written to its journal since October 2026, kept so old and new logs match.
"""
from __future__ import annotations

from . import settings

MESSAGES: dict[str, dict[str, str]] = {
    # ---- risk gate: why an order was rejected -------------------------------
    "MAX_ORDERS": {"en": "more than {n} orders in one run", "zh": "超过单次 {n} 笔"},
    "BAD_SHAPE": {"en": "invalid side / quantity / price", "zh": "side/qty/price 不合法"},
    "SELL_EXCEEDS_POSITION": {"en": "sell quantity exceeds position", "zh": "卖出数量超过持仓"},
    "DEF_SELL_NOT_DUE": {"en": "defensive sleeve is only sold at the quarterly rebalance", "zh": "防御仓只在季度再平衡时卖"},
    "DEF_SELL_TOO_BIG": {"en": "defensive sell is larger than the rebalance quantity", "zh": "防御仓卖出超过再平衡数量"},
    "SELL_LIMIT_TOO_LOW": {"en": "sell limit more than 0.5% below market", "zh": "卖出限价低于现价 0.5% 以上"},
    "DRAWDOWN_PAUSE": {"en": "drawdown >= 15%: new positions are paused", "zh": "回撤 ≥15%，暂停开新仓"},
    "OPT_NOT_CANDIDATE": {"en": "option is not in the candidate list", "zh": "期权不在候选列表"},
    "OPT_TOO_SHORT": {"en": "option expires in under 30 days", "zh": "期权到期 <30 天"},
    "OPT_ABOVE_ASK": {"en": "option limit is above the ask", "zh": "期权限价高于卖一价"},
    "OPT_TRADE_CAP": {"en": "single option trade {cost:,.0f} > 1% of equity", "zh": "单笔期权 {cost:,.0f} > 1%"},
    "OPT_TOTAL_CAP": {"en": "options would exceed 5% of equity", "zh": "期权合计会超过 5%"},
    "CASH_FLOOR": {"en": "cash would fall below 5%", "zh": "现金会低于 5%"},
    "TECH_CAP": {"en": "tech exposure would exceed {cap:.0%}", "zh": "科技仓合计会超过 {cap:.0%}"},
    "NOT_IN_UNIVERSE": {"en": "ticker not in the strategy universe", "zh": "不在股票池"},
    "BUY_LIMIT_TOO_HIGH": {"en": "buy limit more than 0.5% above market", "zh": "买入限价高于现价 0.5% 以上"},
    "CORE_NO_BATCH_DUE": {"en": "core position has no batch due", "zh": "核心仓没有到期的加仓批次"},
    "CORE_ONE_BATCH_PER_DAY": {"en": "core: at most one batch per ticker per day", "zh": "核心仓同一只每天最多一批"},
    "CORE_SIZE_MULT_RANGE": {"en": "size_mult must be between {lo} and {hi}", "zh": "size_mult 必须在 {lo}–{hi} 之间"},
    "CORE_NO_SIZE_REASON": {"en": "missing size_reason (why this size)", "zh": "缺少 size_reason（为什么买这么多）"},
    "CORE_BATCH_TOO_BIG": {"en": "above the batch cap (1.5x or remaining target)", "zh": "超过本批上限（1.5 倍或剩余目标金额）"},
    "CORE_BATCH_TOO_SMALL": {"en": "below the batch floor (0.5x)", "zh": "低于本批下限（0.5 倍）"},
    "SAT_NO_BREAKOUT": {"en": "satellite buy without a breakout signal", "zh": "卫星仓没有突破信号"},
    "DEF_NO_TASK": {"en": "defensive sleeve has no open/rebalance task", "zh": "防御仓没有建仓/再平衡任务"},
    "DEF_OVER_CAP": {"en": "defensive position would exceed its {cap:.0%} cap", "zh": "防御仓超过 {cap:.0%} 上限"},
    "IDEA_NOT_APPROVED": {"en": "not on the owner-approved idea list", "zh": "不在用户批准的想法清单"},
    "IDEA_ALREADY_HELD": {"en": "idea position already held: no adding", "zh": "想法仓已持有，不加仓"},
    "IDEA_OVER_CAP": {"en": "idea position would exceed its {cap:.0%} cap", "zh": "想法仓超过 {cap:.0%} 上限"},
    "IDEA_TOTAL_CAP": {"en": "idea positions would exceed 5% in total", "zh": "想法仓合计会超过 5%"},
    "BAD_BUCKET": {"en": "unknown bucket", "zh": "bucket 不合法"},
    "POSITION_CAP": {"en": "position would be {w:.1%} of equity, over the cap", "zh": "买后占比 {w:.1%} 超上限"},
    # ---- orders the code adds when the model leaves them out ----------------
    "AUTO_SAT_EXIT": {"en": "rule-forced exit (added by code)", "zh": "规则强制离场（程序自动补单）"},
    "AUTO_IDEA_EXIT": {"en": "idea closed: {why} (added by code)", "zh": "想法仓结束：{why}（程序自动补单）"},
    "AUTO_DEF_INIT": {"en": "defensive sleeve opening: target {target:.0%}, now {now:.1%} (added by code)",
                      "zh": "防御仓建仓：目标 {target:.0%}，现在 {now:.1%}（程序自动补单）"},
    "AUTO_DEF_REBAL": {"en": "defensive quarterly rebalance: target {target:.0%}, now {now:.1%} (added by code)",
                       "zh": "防御仓季度再平衡：目标 {target:.0%}，现在 {now:.1%}（程序自动补单）"},
    # ---- signals ------------------------------------------------------------
    "NO_DATA": {"en": "no data", "zh": "无数据"},
    "EARN_HOLD_CORE": {"en": "earnings on {date}, {n} trading days away: first batch waits until after",
                       "zh": "{date} 财报，还有 {n} 个交易日，底仓推迟到财报之后"},
    "EARN_HOLD_SAT": {"en": "earnings on {date}, {n} trading days away: breakout held back, buy after if still above MA50",
                      "zh": "{date} 财报，还有 {n} 个交易日，突破信号先挡住，财报后仍在 MA50 上方再买"},
    "EARN_RELEASE_SAT": {"en": "breakout of {signal_date} was held for earnings on {date}; still above MA50, signal released today",
                         "zh": "{signal_date} 的突破因 {date} 财报推迟，财报后仍在 MA50 上方，今天补这个信号"},
    "PREMARKET_HOLD": {"en": "pre-market {pre:.2f} is back below the 50-day average {ma50:.2f}: failed breakout, not chased",
                       "zh": "盘前价 {pre:.2f} 已跌回 50 日均线 {ma50:.2f} 下方，不追（规则 B）"},
    # ---- run status ---------------------------------------------------------
    "ANOTHER_RUN": {"en": "another trading run is in progress, skipping", "zh": "另一份交易任务正在运行，跳过"},
    "ALREADY_RAN": {"en": "already ran successfully today, skipping", "zh": "今天已经成功运行过，跳过"},
    "OPEND_DOWN": {"en": "OpenD is not running: no trading this run", "zh": "OpenD 没开，本次不交易"},
    "MARKET_OPEN": {"en": "US market is open ({state}): not running on an unfinished bar", "zh": "美股盘中（{state}），本次不运行"},
    "NO_LLM_MODE": {"en": "no-llm test mode", "zh": "no-claude 测试模式"},
    "LLM_FAILED": {"en": "LLM call failed: {error}", "zh": "Claude 调用失败：{error}"},
    "LLM_UNAVAILABLE": {"en": "LLM unavailable ({kind}); will re-run after it recovers", "zh": "Claude 不可用（{kind}），等恢复后补跑"},
    "REVIEW_FAILED": {"en": "weekly review failed: {error}", "zh": "复盘失败：{error}"},
    "WEEKLY_REVIEW": {"en": "weekly review", "zh": "每周复盘"},
    # ---- LLM failure classes (llm/guard.py) ---------------------------------
    "FIX_USAGE_LIMIT": {"en": "Claude usage limit reached. Retrying will not help; the scheduler re-runs after the limit resets.",
                        "zh": "Claude 额度用完（5 小时/每周上限），重试没用，等额度重置后下一次定时任务会自动恢复。"},
    "FIX_BILLING": {"en": "Anthropic API credit balance is too low. Top up, and the next scheduled run recovers.",
                    "zh": "Anthropic API 余额不足。充值后下一次定时任务会自动恢复。"},
    # ---- scheduler (ops/catchup.py) -----------------------------------------
    "CATCHUP_TITLE": {"en": "trading-agent: please open OpenD", "zh": "trading-agent：请打开 OpenD"},
    "CATCHUP_BODY": {"en": "Waiting to run: {jobs}. It starts by itself once OpenD is signed in.",
                     "zh": "待补：{jobs}。登录 OpenD 后会自动开始，不用再点。"},
    "FIX_AUTH": {"en": "Claude sign-in expired. Run `claude setup-token` and put the token in .env (CLAUDE_CODE_OAUTH_TOKEN=...), or run `claude` and /login.",
                 "zh": "Claude 登录失效。运行 claude setup-token，把生成的凭证放进 .env（CLAUDE_CODE_OAUTH_TOKEN=...），或者运行 claude 后输入 /login。"},
}


def t(code: str, lang: str | None = None, **kw) -> str:
    """Message for `code` in `lang` (default: the configured language)."""
    entry = MESSAGES.get(code)
    if entry is None:
        return code
    text = entry.get(lang or settings.LANG) or entry["en"]
    return text.format(**kw) if kw else text
