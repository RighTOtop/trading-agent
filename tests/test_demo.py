import demo


def test_real_decision_accepted_and_adversarial_all_rejected():
    snap = demo.load("snapshot_2026-12-07.json")
    ok, rej = demo.replay(snap, demo.load("decision_llm_2026-12-07.json"))
    assert [o["code"] for o in ok] == ["US.MSFT"] and not rej

    bad = demo.load("decision_adversarial.json")
    ok, rej = demo.replay(snap, bad)
    assert not [o for o in ok if not o.get("auto")]
    assert len(rej) == len(bad["orders"])
