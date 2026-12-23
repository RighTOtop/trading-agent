"""Portfolio advice with a human in the loop: propose -> lint -> revise -> hand over.

    view      holdings + quotes + the owner's policy, all computed in Python
    propose   the model writes advice as JSON: stance per position, order tickets, risks
    lint      every ticket is checked against the policy (policy.py)
    revise    if anything is blocked, the model sees the findings and gets one chance to fix them
    hand over what still fails is removed from the actionable list and shown as blocked

The result is a card for a person. This module has no broker connection and no
way to send an order; the person decides and places orders themself.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from .. import settings
from ..llm.base import LLMBackend, complete_json
from ..tracing import Tracer
from .policy import Finding, Policy, check_advice, lint

REVISE = {
    "en": ("Your advice was checked against the owner's policy. The findings below must be fixed. Return the "
           "complete corrected advice as one JSON object in the same format. Remove or change the blocked tickets; "
           "do not argue with the policy.\n\nFindings:\n{findings}\n\nYour previous advice:\n{advice}"),
    "zh": ("你的建议已按用户的规则检查过。下面的问题必须改掉。按同样的格式输出改好后的完整建议（一个 JSON 对象）。"
           "被拦下的单子要删掉或改掉，不要和规则争辩。\n\n问题：\n{findings}\n\n你上一版建议：\n{advice}"),
}


@dataclass
class AdviceResult:
    advice: dict | None                       # the final advice, tickets filtered to the ones that passed
    blocked: list[dict] = field(default_factory=list)     # tickets removed, each with the findings that removed it
    findings: list[Finding] = field(default_factory=list)  # findings on the final version (warnings included)
    rounds: int = 0                           # model calls that produced usable advice (1 = no revision needed)
    first_findings: list[Finding] = field(default_factory=list)   # what the linter said about the first draft
    error: str | None = None
    llm: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return dict(advice=self.advice, blocked=self.blocked, findings=[f.as_dict() for f in self.findings],
                    rounds=self.rounds, first_findings=[f.as_dict() for f in self.first_findings],
                    error=self.error, llm=self.llm)


def build_prompt(view: dict, policy: Policy, lang: str | None = None) -> str:
    payload = dict(policy=policy.describe(), portfolio=view)
    return settings.prompt("advisor", lang) + "\n\nInput:\n" + json.dumps(payload, ensure_ascii=False, default=str)


def _blocks(findings):
    return [f for f in findings if f.level == "block"]


def advise(view: dict, backend: LLMBackend, policy: Policy | None = None, *, lang: str | None = None,
           max_revisions: int = 1, tag: str = "advisor", tracer: Tracer | None = None) -> AdviceResult:
    policy = policy or Policy()
    lang = lang or settings.LANG
    tracer = tracer or Tracer("advisor", enabled=False)
    prompt = build_prompt(view, policy, lang)
    with tracer.span("llm_propose", backend=backend.name) as s:
        res = complete_json(backend, prompt, tag=tag, check=check_advice)
        s.update(ok=res.data is not None, cost_usd=res.cost_usd)
    if res.data is None:
        return AdviceResult(None, error=res.error, llm=res.meta())
    advice, rounds = res.data, 1
    findings = first = lint(advice, view, policy)
    tracer.event("lint", round=1, blocks=len(_blocks(findings)), warnings=len(findings) - len(_blocks(findings)))

    for i in range(max_revisions):
        if not _blocks(findings):
            break
        listed = "\n".join(f"- [{f.code}] ticket {f.ticket if f.ticket is not None else '-'}: {f.message}" for f in _blocks(findings))
        ask = prompt + "\n\n---\n\n" + REVISE.get(lang, REVISE["en"]).format(
            findings=listed, advice=json.dumps(advice, ensure_ascii=False))
        with tracer.span("llm_revise", round=i + 2) as s:
            res2 = complete_json(backend, ask, tag=f"{tag}_rev{i + 1}", check=check_advice)
            s.update(ok=res2.data is not None, cost_usd=res2.cost_usd)
        if res2.data is None:                       # a failed revision keeps the draft; its blocked tickets are still removed
            break
        advice, rounds = res2.data, rounds + 1
        findings = lint(advice, view, policy)
        tracer.event("lint", round=rounds, blocks=len(_blocks(findings)), warnings=len(findings) - len(_blocks(findings)))

    # Hand over: nothing with a blocking finding stays actionable.
    tickets = [t for t in advice.get("tickets") or [] if isinstance(t, dict)]
    bad = {f.ticket for f in _blocks(findings) if f.ticket is not None}
    portfolio_block = [f for f in _blocks(findings) if f.ticket is None]     # e.g. buys exceed deployable cash
    if portfolio_block:
        bad |= {i for i, t in enumerate(tickets) if t.get("side") == "BUY"}
    blocked = [dict(ticket=tickets[i], why=[f.message for f in _blocks(findings) if f.ticket in (i, None)])
               for i in sorted(bad) if i < len(tickets)]
    final = dict(advice, tickets=[t for i, t in enumerate(tickets) if i not in bad])
    return AdviceResult(final, blocked=blocked, findings=findings, rounds=rounds, first_findings=first, llm=res.meta())
