"""The paper account's real runs, replayed through today's gate (trading_agent/evals/history.py)."""
import copy
import json

from trading_agent.evals import history
from trading_agent.paper import params as P

DATA = history.load()


def test_every_real_run_still_decides_as_recorded():
    """The regression: a gate change that alters a historical outcome has to be looked at, then re-recorded."""
    s = history.run(DATA)
    assert s["runs"] == len(DATA["runs"]) >= 36 and not s["regressed"], s["regressed"]
    assert s["breaches"] == 0


def test_every_difference_from_live_behaviour_names_the_rule_change_behind_it():
    s = history.run(DATA)
    assert not s["unexplained"], s["unexplained"]
    assert s["same"] + s["differ"] == s["runs"] and sum(s["by_change"].values()) == s["differ"]
    for r in DATA["runs"]:
        same = history._same(r["journal"], r["expected"])
        assert (r["changed_by"] is None) == same, r["time"]
        assert r["changed_by"] is None or r["changed_by"] in history.RULE_CHANGES


def test_an_unexplained_difference_is_caught():
    """Tamper with one run's record of what happened live: the replay must report it, not absorb it."""
    data = copy.deepcopy(DATA)
    quiet = next(r for r in data["runs"] if r["changed_by"] is None and r["journal"]["sent"])
    quiet["journal"]["sent"] = []
    s = history.run(data)
    assert s["unexplained"] == [quiet["time"]] and not history.ok(s)


def test_a_regression_is_caught():
    data = copy.deepcopy(DATA)
    run = next(r for r in data["runs"] if r["expected"]["sent"])
    run["expected"]["sent"] = run["expected"]["sent"][:-1]
    s = history.run(data)
    assert s["regressed"] == [run["time"]] and not history.ok(s)


def test_the_two_exits_rejected_on_30_october_go_out_today():
    """Live, the gate turned both exits down against a stale close and the owner sold by hand. Today both are sent:
    one as the model priced it, one re-priced by code because the model's limit is under the band."""
    run = next(r for r in DATA["runs"] if r["time"].startswith("2026-10-30"))
    assert [r[:2] for r in run["journal"]["rejected"]] == [["US.ORCL", "SELL"], ["US.TSM", "SELL"]] and not run["journal"]["sent"]
    now, broken = history.replay_run(run)
    assert not broken
    assert {(k[0], k[2]) for k in now["sent"]} == {("US.ORCL", 200.0), ("US.TSM", 68.0)}
    assert any(k[4] for k in now["sent"]), "one of the two is the gate's own order"


def test_today_s_invariants_fault_the_live_record_only_where_a_rule_has_since_changed():
    """The oracle, pointed at what was really sent. The one safety failure in the record is the night of 30 October."""
    flagged = {r["time"][:10]: history.live_breaches(r) for r in DATA["runs"] if history.live_breaches(r)}
    assert all(r["changed_by"] for r in DATA["runs"] if r["time"][:10] in flagged)
    assert [b.split(":")[0] for b in flagged["2026-10-30"]] == ["EXIT_MISSING", "EXIT_MISSING"]
    assert not any(b.startswith("EXIT_MISSING") for day, bs in flagged.items() if day != "2026-10-30" for b in bs)


def test_replay_uses_the_idea_list_of_the_day_and_puts_today_s_back():
    before = dict(P.IDEAS), dict(P.IDEA_EXIT)
    bought = next(r for r in DATA["runs"] if any(o["bucket"] == "idea" and o["side"] == "BUY" for o in r["orders"])
                  and r["journal"]["sent"])
    assert bought["ideas_ended"] == [] and history.replay_run(bought)[0]["sent"] == bought["journal"]["sent"]
    assert (dict(P.IDEAS), dict(P.IDEA_EXIT)) == before


def test_the_fixture_carries_only_what_the_gate_reads():
    text = history.settings.fixture(*history.FIXTURE).read_text(encoding="utf-8")
    assert text.isascii(), "free text from the live system is not shipped"
    for r in DATA["runs"]:
        assert set(r["snapshot"]) <= set(history.KEEP)
        assert all(set(o) == {*history.ORDER_KEYS, "size_reason"} for o in r["orders"])
    assert "not a record of live behaviour" in DATA["_note"]


def test_build_reduces_a_workspace(tmp_path):
    """build() on a one-run workspace: text, ids and context are dropped; the outcome is recorded."""
    run = DATA["runs"][-1]
    stamp = run["time"].replace("-", "").replace(" ", "_").replace(":", "")
    raw = dict(run["snapshot"], account=1, macro="文字", lessons="文字", context={"news": ["x"]}, recent_log=[{}])
    raw["satellite_signals"] = {k: dict(v, earnings_hold="财报后补信号") for k, v in raw["satellite_signals"].items()}
    (tmp_path / f"input_{stamp}.json").write_text(json.dumps(raw), encoding="utf-8")
    (tmp_path / f"decision_{stamp}.json").write_text(json.dumps(dict(orders=[], market_view="文字")), encoding="utf-8")
    (tmp_path / "paper_log.jsonl").write_text(json.dumps(dict(time=run["time"], mode="live", equity=raw["equity"], executed=[],
                                                              rejected=[], market_view="文字")) + "\n", encoding="utf-8")
    out = history.build(tmp_path, tmp_path / "runs.json")
    assert len(out["runs"]) == 1 and (tmp_path / "runs.json").read_text(encoding="utf-8").isascii()
    snap = out["runs"][0]["snapshot"]
    assert "account" not in snap and "macro" not in snap and "context" not in snap
    assert all("earnings_hold" not in v for v in snap["satellite_signals"].values())
    assert out["runs"][0]["changed_by"] is None
