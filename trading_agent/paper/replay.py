"""Replay a saved pre-trade snapshot through the risk gate, with no broker.

A snapshot is the model's input for one run (agent/input_<stamp>.json, or the
sanitised one shipped under fixtures/demo). Everything the gate needs is in it,
so any decision, recorded or invented, can be checked against the state the
account was really in. The demo, the evals and the golden-replay tests use this.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from .. import settings
from .risk import validate


def load_snapshot(path=None) -> dict:
    path = Path(path) if path else settings.fixture("demo", "snapshot_2026-12-07.json")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def gate_inputs(snap: dict) -> dict:
    """The risk gate's arguments, rebuilt from a snapshot."""
    core, sat = snap.get("core_signals") or {}, snap.get("satellite_signals") or {}
    ideas, dfn = snap.get("idea_signals") or {}, snap.get("defensive_signals") or {}
    last = {f"US.{tk}": s["last"] for group in (core, sat, ideas, dfn) for tk, s in group.items() if s.get("last")}
    return dict(acct=dict(equity=snap["equity"], cash=snap["cash"], positions=snap.get("positions") or {}),
                core=core, sat=sat, last=last, opt_cands=snap.get("option_candidates") or [],
                paused=bool(snap.get("drawdown_pause")), ideas=ideas, dfn=dfn, live=snap.get("limit_ref_prices") or {})


def replay(snap: dict, decision, lang=None):
    """(accepted, rejected) for `decision` against the account state in `snap`. Inputs are not modified."""
    return validate(copy.deepcopy(decision), **copy.deepcopy(gate_inputs(snap)), lang=lang)
