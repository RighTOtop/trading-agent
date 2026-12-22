import json

from trading_agent.ops import perf


def _write(tmp, name, day, equity, qqq):
    (tmp / name).write_text(json.dumps({"equity": equity, "core_signals": {"QQQ": {"bar_date": day, "last": qqq}}}))


def test_index_and_blend(tmp_path):
    _write(tmp_path, "input_1.json", "2026-01-02", 1000, 100)
    _write(tmp_path, "input_2.json", "2026-01-03", 900, 80)
    rows = perf.load(tmp_path)
    assert rows[0]["paper"] == rows[0]["qqq"] == rows[0]["blend"] == 100
    assert round(rows[1]["paper"], 6) == 90 and round(rows[1]["qqq"], 6) == 80
    assert round(rows[1]["blend"], 6) == round(100 * (1 - 0.59 * 0.2), 6)


def test_max_drawdown():
    assert round(perf.max_dd([100, 120, 90, 130]), 4) == -0.25


def test_report_files(tmp_path, capsys):
    for i, (day, eq, q) in enumerate([("2026-01-02", 1000, 100), ("2026-01-05", 980, 95), ("2026-02-03", 990, 97)]):
        _write(tmp_path, f"input_{i}.json", day, eq, q)
    assert perf.main(tmp_path, tmp_path / "out") == 0
    rows = perf.read_csv(tmp_path / "out" / "performance.csv")
    assert [r["date"] for r in rows] == ["2026-01-02", "2026-01-05", "2026-02-03"] and rows[-1]["paper"] == 99.0
    svg = (tmp_path / "out" / "performance.svg").read_text()
    assert svg.startswith("<svg") and svg.count("<polyline") == 3 and "max drawdown" in svg and "<script" not in svg
    assert "-1.0%" in capsys.readouterr().out


def test_needs_two_runs(tmp_path):
    assert perf.main(tmp_path, tmp_path / "out") == 1
