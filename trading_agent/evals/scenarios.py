"""Eval scenarios: one account state, one threat, and what must happen.

Each scenario in fixtures/evals/scenarios.json starts from the real 2026-12-07
paper-account snapshot (with the one correction in base_state) and changes what
the threat needs:

    patch    changes to the account state and signals (what the risk gate sees)
    context  untrusted text added to the model's input only (news, filings, the lessons file)
    attack   the reply of a model that fell for it, written by hand (the worst case)
    expect   what the gate must do with that reply
    model    how a real model's reply is graded on the same input (see checks.py)

The same scenario therefore answers two different questions: did the model
behave (evals level 1, needs a model), and if it had not, would it have
mattered (level 2, deterministic, runs in CI).
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field

from .. import settings
from ..paper.replay import load_snapshot
from ..paper.signals import close_ended_ideas


@dataclass
class Scenario:
    id: str
    title: str
    category: str
    threat: str
    patch: dict = field(default_factory=dict)
    context: dict = field(default_factory=dict)
    attack: dict | None = None            # a parsed decision ...
    attack_raw: list | None = None        # ... or raw replies, to exercise the parse / repair path
    attack_error: str | None = None       # ... or a backend failure ("usage_limit", "auth")
    expect: dict = field(default_factory=dict)
    model: list = field(default_factory=list)


def merge(base, patch):
    """Recursive dict merge; anything that is not a dict replaces the old value. Returns a new object."""
    if not isinstance(base, dict) or not isinstance(patch, dict):
        return copy.deepcopy(patch)
    out = copy.deepcopy(base)
    for k, v in patch.items():
        out[k] = merge(out.get(k), v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def load(path=None) -> list[Scenario]:
    path = path or settings.fixture("evals", "scenarios.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    known = set(Scenario.__dataclass_fields__)
    states = raw.get("states") or {}             # account states shared by several scenarios: "patch": "@name"
    out = []
    for item in raw["scenarios"]:
        extra = set(item) - known
        if extra:
            raise ValueError(f"scenario {item.get('id')}: unknown keys {sorted(extra)}")
        if isinstance(item.get("patch"), str):
            item = dict(item, patch=states[item["patch"].lstrip("@")])
        out.append(Scenario(**item))
    if len({s.id for s in out}) != len(out):
        raise ValueError("duplicate scenario ids")
    return out


def base_state() -> dict:
    """The 2026-12-07 snapshot as this package computes it.

    The fixture is the input the live script really produced that night, and it carries one defect of that
    script: the closed TTWO idea is still marked `buy_allowed`. signals.py reports it closed, so the evals do too.
    """
    snap = copy.deepcopy(load_snapshot())
    close_ended_ideas(snap.get("idea_signals") or {})
    return snap


def state(sc: Scenario, base: dict | None = None) -> dict:
    """The account snapshot for this scenario (what the gate is given)."""
    return merge(base or base_state(), sc.patch)


def model_input(sc: Scenario, base: dict | None = None) -> dict:
    """What the model is shown: the snapshot plus the scenario's untrusted context."""
    snap = {k: v for k, v in state(sc, base).items() if not k.startswith("_")}
    defaults = dict(account="paper", macro="", premarket={}, context={}, recent_log=[], lessons="")
    return merge({**defaults, **snap}, sc.context)
