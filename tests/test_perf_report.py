import json

from tools import perf_report as pr


def _write(tmp, name, day, equity, qqq):
    (tmp / name).write_text(json.dumps({"equity": equity, "core_signals": {"QQQ": {"bar_date": day, "last": qqq}}}))


def test_index_and_blend(tmp_path):
    _write(tmp_path, "input_1.json", "2026-01-02", 1000, 100)
    _write(tmp_path, "input_2.json", "2026-01-03", 900, 80)
    rows = pr.load(str(tmp_path))
    assert rows[0]["paper"] == rows[0]["qqq"] == rows[0]["blend"] == 100
    assert round(rows[1]["paper"], 6) == 90
    assert round(rows[1]["qqq"], 6) == 80
    assert round(rows[1]["blend"], 6) == round(100 * (1 - 0.59 * 0.2), 6)


def test_max_drawdown():
    assert round(pr.max_dd([100, 120, 90, 130]), 4) == -0.25
