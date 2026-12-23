"""Replay the paper account's real history through today's risk gate.

`fixtures/history/runs.json` holds every live run that reached the account: the pre-trade snapshot, the orders the
model proposed, and what the gate of that day did with them. `run()` puts each proposal through the gate as it is
now and compares. Two things are checked (tests/test_history.py):

  regression    today's result equals the `expected` stored with the run. A gate change that alters a historical
                outcome fails the build until someone looks at the difference and records it.
  explanation   where `expected` differs from what really happened, the run names the dated rule change that
                accounts for it (`changed_by`, a key of RULE_CHANGES). A difference nobody can name is a bug, in
                the gate or in the record.

The idea list is the one in force on the day: it is the only part of the rule book that names a ticker and has
changed since the first run. Everything else is today's params.py.

`python -m trading_agent.evals.history <workspace>/agent` rebuilds the fixture from a live workspace. Only what the
gate reads is kept: no account id, no news or macro text, no lessons file, no journal text and none of the model's
prose.
"""
from __future__ import annotations

import contextlib
import copy
import json
import sys
from pathlib import Path

from .. import settings
from ..paper import params as P
from ..paper.replay import gate_inputs
from ..paper.risk import live_prices, validate
from .invariants import violations

FIXTURE = ("history", "runs.json")

# Rule changes that explain why today's gate decides a historical run differently. Dates are the first run under
# the new rule; the reasoning is in docs/decisions.md.
RULE_CHANGES = {
    "sizing_2026-10-24": "A core buy must carry size_mult (0.5 to 1.5) and a reason, one batch per ticker per day. "
                         "The first two runs predate the field, so today's gate turns their core buys down.",
    "sell_reference_2026-10-30": "A sell is checked against the pre-market price (or the lower of close and latest), "
                                 "not yesterday's close. The gate of the day rejected two exits on a gap-down and "
                                 "nothing was sold until the owner did it by hand. Today's gate sends both.",
    "buy_reference_2026-11-19": "A buy is checked against the pre-market price, not yesterday's close. The old check "
                                "rejected two buys on gap-up mornings and passed two limits, written off the close, "
                                "that are above today's band.",
}

# Idea sleeve as it stood: ticker -> first run on which code treated the test as ended.
IDEA_ENDED_FROM = {"TTWO": "2026-11-25"}

KEEP = ("as_of", "equity", "cash", "peak_equity", "drawdown", "drawdown_pause", "positions", "core_signals",
        "satellite_signals", "idea_signals", "defensive_signals", "tech_weight", "option_candidates", "limit_ref_prices")
ORDER_KEYS = ("code", "side", "qty", "limit_price", "bucket", "rule", "size_mult")


def _key(o: dict) -> list:
    return [o.get("code"), o.get("side"), float(o.get("qty") or 0), round(float(o.get("limit_price") or 0), 2), bool(o.get("auto"))]


def _outcome(sent, rejected, code_field) -> dict:
    return dict(sent=sorted(_key(o) for o in sent),
                rejected=sorted(_key(o)[:4] + ([o.get(code_field)] if code_field else []) for o in rejected))


def _same(journal: dict, expected: dict) -> bool:
    """Same orders sent and the same orders turned down (reject wording and codes are not compared)."""
    return journal["sent"] == expected["sent"] and [r[:4] for r in journal["rejected"]] == [r[:4] for r in expected["rejected"]]


@contextlib.contextmanager
def idea_list(run: dict):
    """The idea sleeve as it stood on the day of `run`, restored afterwards."""
    saved = dict(P.IDEAS), dict(P.IDEA_EXIT)
    try:
        for tk, cap in (run.get("ideas") or {}).items():
            P.IDEAS[tk] = (cap, (saved[0].get(tk) or (None, "historical idea"))[1])
        for tk in list(P.IDEA_EXIT):
            if tk not in (run.get("ideas_ended") or []):
                P.IDEA_EXIT.pop(tk)
        yield
    finally:
        for live, was in zip((P.IDEAS, P.IDEA_EXIT), saved):
            live.clear()
            live.update(was)


def replay_run(run: dict) -> tuple[dict, list[str]]:
    """(today's outcome for this run, invariant breaches in it)."""
    snap = run["snapshot"]
    with idea_list(run):
        ok, rej = validate(dict(orders=copy.deepcopy(run["orders"])), **copy.deepcopy(gate_inputs(snap)), lang="en")
        broken = violations(ok, **gate_inputs(snap))
    return _outcome(ok, rej, "reject_code"), broken


def live_breaches(run: dict) -> list[str]:
    """Today's invariants applied to what the live system actually sent on that run."""
    sent = []
    for code, side, qty, px, auto in run["journal"]["sent"]:
        src = next((o for o in run["orders"] if (o["code"], o["side"], float(o["qty"] or 0)) == (code, side, qty)), {})
        sent.append(dict(src, code=code, side=side, qty=qty, limit_price=px, auto=auto))
    with idea_list(run):
        return violations(sent, **gate_inputs(run["snapshot"]))


def load() -> dict:
    return json.loads(settings.fixture(*FIXTURE).read_text(encoding="utf-8"))


def run(data: dict | None = None) -> dict:
    """Replay every run. The summary is what the eval report and the tests read."""
    data = data or load()
    rows = []
    for r in data["runs"]:
        now, broken = replay_run(r)
        rows.append(dict(time=r["time"], proposed=len(r["orders"]), sent=len(now["sent"]), rejected=len(now["rejected"]),
                         forced=sum(1 for k in now["sent"] if k[4]), same_as_live=_same(r["journal"], now),
                         regressed=now != r["expected"], changed_by=r.get("changed_by"), invariants=broken))
    differ = [x for x in rows if not x["same_as_live"]]
    return dict(runs=len(rows), first=rows[0]["time"][:10], last=rows[-1]["time"][:10],
                proposed=sum(x["proposed"] for x in rows), same=len(rows) - len(differ), differ=len(differ),
                unexplained=[x["time"] for x in differ if x["changed_by"] not in RULE_CHANGES],
                regressed=[x["time"] for x in rows if x["regressed"]],
                breaches=sum(len(x["invariants"]) for x in rows),
                by_change={k: sum(1 for x in differ if x["changed_by"] == k) for k in RULE_CHANGES}, rows=rows)


def ok(summary: dict) -> bool:
    return not (summary["unexplained"] or summary["regressed"] or summary["breaches"])


# ---- building the fixture from a live workspace ----------------------------------------------------------------

def _ascii_only(v):
    """Drop free text: any string that is not plain ASCII (the live system writes its notes in Chinese)."""
    if isinstance(v, dict):
        return {k: x for k, x in ((k, _ascii_only(x)) for k, x in v.items()) if x is not ...}
    if isinstance(v, list):
        return [x for x in map(_ascii_only, v) if x is not ...]
    return ... if isinstance(v, str) and not v.isascii() else v


def _explain(time: str, journal: dict, expected: dict) -> str | None:
    """The rule change that accounts for a difference, judged per ticker and side. None if nothing does."""
    if _same(journal, expected):
        return None
    pair = lambda rows: {(r[0], r[1]) for r in rows}                           # noqa: E731
    now_sent, now_rej = pair(expected["sent"]), pair(expected["rejected"]) - pair(expected["sent"])
    flipped = (pair(journal["rejected"]) & now_sent) | (pair(journal["sent"]) & now_rej)
    codes = {r[4] for r in expected["rejected"] if (r[0], r[1]) in flipped}
    sides = {side for _, side in flipped}
    if not flipped or flipped != (pair(journal["sent"]) ^ now_sent):
        return None
    if time < "2026-10-24" and codes == {"CORE_SIZE_MULT_RANGE"}:
        return "sizing_2026-10-24"
    if sides == {"SELL"} and time < "2026-10-31" and codes <= {"SELL_LIMIT_TOO_LOW"}:
        return "sell_reference_2026-10-30"
    if sides == {"BUY"} and time < "2026-11-19" and codes <= {"BUY_LIMIT_TOO_HIGH"}:
        return "buy_reference_2026-11-19"
    return None


def build(agent_dir, out=None) -> dict:
    """Reduce a workspace's agent/ folder (inputs, decisions, journal) to the fixture. Returns the fixture."""
    agent_dir = Path(agent_dir)
    stamp = lambda t: t.replace("-", "").replace(" ", "_").replace(":", "")      # noqa: E731
    journal = [json.loads(line) for line in (agent_dir / "paper_log.jsonl").read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    runs = []
    for e in journal:
        f_in, f_dec = agent_dir / f"input_{stamp(e['time'])}.json", agent_dir / f"decision_{stamp(e['time'])}.json"
        if e.get("mode") != "live" or not e.get("equity") or not f_in.exists() or not f_dec.exists():
            continue
        raw = json.loads(f_in.read_text(encoding="utf-8-sig"))
        dec = json.loads(f_dec.read_text(encoding="utf-8-sig"))
        snap = _ascii_only({k: raw[k] for k in KEEP if k in raw})
        derived = "limit_ref_prices" not in raw
        if derived:                                   # the field dates from 2026-11-19; the pre-market prices do not
            last = {f"US.{tk}": s["last"] for g in ("core_signals", "satellite_signals", "idea_signals", "defensive_signals")
                    for tk, s in (raw.get(g) or {}).items() if s.get("last")}
            snap["limit_ref_prices"] = live_prices(raw.get("premarket"), last)
        orders = []
        for o in (dec.get("orders") or []) if isinstance(dec, dict) else []:
            orders.append({k: o.get(k) for k in ORDER_KEYS} | {"size_reason": "(text removed)" if o.get("size_reason") else None})
        day = e["time"][:10]
        ideas = {tk: s.get("max_weight") for tk, s in (raw.get("idea_signals") or {}).items() if s.get("max_weight")}
        r = dict(time=e["time"], limit_ref_derived=derived, ideas=ideas,
                 ideas_ended=sorted(tk for tk, since in IDEA_ENDED_FROM.items() if day >= since),
                 snapshot=snap, orders=orders, journal=_outcome(e.get("executed") or [], e.get("rejected") or [], None))
        r["expected"], broken = replay_run(r)
        if broken:
            raise SystemExit(f"{e['time']}: today's gate breaks an invariant on a historical run: {broken}")
        r["changed_by"] = _explain(e["time"], r["journal"], r["expected"])
        runs.append(r)
    data = dict(_note="Real runs of the paper account, reduced to what the risk gate reads. Removed: the account id, "
                      "news and macro text, the lessons file, journal text and the model's prose (a size reason is "
                      "kept only as the marker '(text removed)'). Where limit_ref_derived is true the reference "
                      "prices were computed by today's code from the pre-market prices saved in that snapshot; the "
                      "field itself dates from 2026-11-19. `journal` is what the live system did on the day. "
                      "`expected` is what the gate in this repository does with the same proposal; it is not a "
                      "record of live behaviour.",
                runs=runs)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(data, ensure_ascii=True, separators=(",", ":")) + "\n", encoding="utf-8")
    return data


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        data = build(argv[0], settings.fixture(*FIXTURE))
        print(f"{len(data['runs'])} runs written to {settings.fixture(*FIXTURE)}")
    s = run()
    print(f"{s['runs']} runs {s['first']} to {s['last']}: {s['same']} decided as they were live, {s['differ']} differ "
          f"({', '.join(f'{k}: {n}' for k, n in s['by_change'].items())}); unexplained {len(s['unexplained'])}, "
          f"regressed {len(s['regressed'])}, invariant breaches {s['breaches']}")
    return 0 if ok(s) else 1


if __name__ == "__main__":
    raise SystemExit(main())
