import json

from trading_agent.ops import perf


def _write(tmp, name, as_of, equity, cash, qqq=None, cost=None, close=100.0, **extra):
    """One run input. `qqq` is the broker's mark of a held QQQ position, `close` yesterday's close in the signals."""
    d = dict(as_of=as_of, equity=equity, cash=cash, positions={}, core_signals={"QQQ": {"bar_date": "x", "last": close}}, **extra)
    if qqq:
        d["positions"]["US.QQQ"] = dict(qty=1, price=qqq, cost=cost or qqq)
    (tmp / name).write_text(json.dumps(d), encoding="utf-8")


def test_qqq_is_marked_with_the_account_and_starts_at_the_account_s_first_fill(tmp_path):
    _write(tmp_path, "input_1.json", "2026-01-02T22:00", 1000, 1000, close=100)            # all cash; QQQ closed at 100
    _write(tmp_path, "input_2.json", "2026-01-05T22:00", 995, 500, qqq=98, cost=99, close=97)
    rows = perf.load(tmp_path)
    assert [r["date"] for r in rows] == ["2026-01-02", "2026-01-05"]
    assert rows[0]["paper"] == rows[0]["qqq"] == rows[0]["matched"] == 100 and rows[0]["invested"] == 0
    assert round(rows[1]["paper"], 6) == 99.5
    assert round(rows[1]["qqq"], 6) == round(100 * 98 / 99, 6), "from the fill (99) to the mark (98), not from the close"
    share = 1 - 500 / 995
    assert round(rows[1]["invested"], 6) == round(share, 6)
    assert round(rows[1]["matched"], 6) == round(100 * (1 + share * (98 / 99 - 1)), 6)


def test_a_position_held_from_the_start_is_marked_from_the_start(tmp_path):
    _write(tmp_path, "input_1.json", "2026-01-02T22:00", 1000, 0, qqq=100, cost=80)
    _write(tmp_path, "input_2.json", "2026-01-05T22:00", 900, 0, qqq=90, cost=80)
    rows = perf.load(tmp_path)
    assert round(rows[1]["qqq"], 6) == 90 and round(rows[1]["matched"], 6) == 90 and rows[1]["invested"] == 1


def test_without_a_position_the_pre_market_reference_is_used_then_the_close(tmp_path):
    _write(tmp_path, "input_1.json", "2026-01-02T22:00", 1000, 1000, close=100, limit_ref_prices={"US.QQQ": 102})
    _write(tmp_path, "input_2.json", "2026-01-05T22:00", 1000, 1000, close=110, premarket={"US.QQQ": {"pre_price": 108}})
    _write(tmp_path, "input_3.json", "2026-01-06T22:00", 1000, 1000, close=105)
    rows = perf.load(tmp_path)
    assert [round(r["qqq"], 4) for r in rows] == [100, round(100 * 108 / 102, 4), round(100 * 105 / 102, 4)]
    assert [r["matched"] for r in rows] == [100, 100, 100], "an account in cash earns nothing in the matched benchmark"


def test_the_last_run_of_a_day_wins_and_runs_without_equity_are_skipped(tmp_path):
    _write(tmp_path, "input_1.json", "2026-01-02T22:00", 1000, 1000)
    _write(tmp_path, "input_2.json", "2026-01-05T22:00", 0, 0)
    _write(tmp_path, "input_3.json", "2026-01-05T22:30", 990, 990)
    _write(tmp_path, "input_4.json", "2026-01-05T23:00", 980, 980)
    rows = perf.load(tmp_path)
    assert len(rows) == 2 and round(rows[1]["paper"], 6) == 98


def test_max_drawdown():
    assert round(perf.max_dd([100, 120, 90, 130]), 4) == -0.25


def test_the_gap_to_qqq_splits_into_cash_timing_and_selection(tmp_path):
    _write(tmp_path, "input_1.json", "2026-01-02T22:00", 1000, 0, qqq=100)
    _write(tmp_path, "input_2.json", "2026-01-05T22:00", 950, 475, qqq=90)                 # half invested while QQQ fell 10%
    _write(tmp_path, "input_3.json", "2026-01-06T22:00", 960, 0, qqq=99)                   # fully invested for the bounce
    s = perf.summary(perf.load(tmp_path))
    sp = s["split"]
    assert abs(sp["cash"] + sp["timing"] + sp["selection"] - sp["total"]) < 1e-12
    assert round(s["invested"]["avg"], 4) == 0.75 and round(s["static"]["ret"], 6) == round(0.75 * -0.01, 6)
    assert round(s["matched"]["ret"], 6) == round(0.95 * 1.1 - 1, 6) and sp["timing"] > 0   # light on the way down, full on the way up
    assert round(sp["selection"], 6) == round(-0.04 - (0.95 * 1.1 - 1), 6)


def test_report_files(tmp_path, capsys):
    for i, (day, eq, q) in enumerate([("2026-01-02", 1000, 100), ("2026-01-05", 980, 95), ("2026-02-03", 990, 97)]):
        _write(tmp_path, f"input_{i}.json", f"{day}T22:00", eq, 0, qqq=q)
    assert perf.main(tmp_path, tmp_path / "out") == 0
    rows = perf.read_csv(tmp_path / "out" / "performance.csv")
    assert [r["date"] for r in rows] == ["2026-01-02", "2026-01-05", "2026-02-03"] and rows[-1]["paper"] == 99.0
    assert rows[-1]["matched"] == 97.0 and rows[-1]["invested"] == 1.0
    svg = (tmp_path / "out" / "performance.svg").read_text(encoding="utf-8")
    assert svg.startswith("<svg") and svg.count("<polyline") == 3 and "max drawdown" in svg and "<script" not in svg
    out = capsys.readouterr().out
    assert "-1.0%" in out and "gap to QQQ +2.00 points" in out


def test_needs_two_runs(tmp_path):
    assert perf.main(tmp_path, tmp_path / "out") == 1
