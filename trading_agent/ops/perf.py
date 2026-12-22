"""The paper account against two benchmarks, from the agent's own run inputs.

Every run writes its input to agent/input_<stamp>.json before deciding. This
reads the account equity and the QQQ close of the same bar from those files
and writes:

    docs/performance.csv   date, paper, qqq, blend   (all indexed to 100)
    docs/performance.svg   the chart in the README (no plotting library needed)

Benchmarks
    QQQ          buy-and-hold Nasdaq-100
    59/41 blend  59% QQQ + 41% cash: QQQ at the agent's average invested share.
                 It shows how much of any edge is simply holding cash.

Only the indexed equity curve is exported: no account id, no positions.
"""
from __future__ import annotations

import csv
import datetime as dt
import glob
import json
import os
from html import escape
from pathlib import Path

BLEND_EQ = 0.59
SERIES = (("paper", "Paper account (agent)"), ("qqq", "QQQ buy and hold"), ("blend", "59% QQQ + 41% cash"))
# Categorical slots 1-3 of the chart palette, in order; light / dark steps validated for both surfaces.
COLORS = {"paper": ("#257de0", "#338ced"), "qqq": ("#f47230", "#e76624"), "blend": ("#00b894", "#00a888")}


def load(agent_dir) -> list[dict]:
    rows = {}
    for f in sorted(glob.glob(os.path.join(str(agent_dir), "input_*.json"))):
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
        q = (d.get("core_signals") or {}).get("QQQ")
        if not q or not d.get("equity"):
            continue
        rows[q["bar_date"]] = (float(d["equity"]), float(q["last"]))   # last run of a day wins
    out, e0, q0 = [], None, None
    for day, (eq, qqq) in sorted(rows.items()):
        e0, q0 = e0 or eq, q0 or qqq
        r_q = qqq / q0 - 1
        out.append(dict(date=day, paper=100 * eq / e0, qqq=100 * (1 + r_q), blend=100 * (1 + BLEND_EQ * r_q)))
    return out


def read_csv(path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [dict(date=r["date"], paper=float(r["paper"]), qqq=float(r["qqq"]), blend=float(r["blend"]))
                for r in csv.DictReader(f)]


def max_dd(xs) -> float:
    peak, dd = xs[0], 0.0
    for x in xs:
        peak = max(peak, x)
        dd = min(dd, x / peak - 1)
    return dd


def summary(rows) -> dict:
    s = {}
    for k, _ in SERIES:
        xs = [r[k] for r in rows]
        s[k] = dict(ret=xs[-1] / 100 - 1, mdd=max_dd(xs))
    return s


def write_csv(rows, path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["date", "paper", "qqq", "blend"])
        w.writeheader()
        for r in rows:
            w.writerow({k: (f"{v:.2f}" if isinstance(v, float) else v) for k, v in r.items()})


def svg_chart(rows, s, width=860, height=400) -> str:
    """A static line chart as SVG. Lines are named in a legend with their numbers, because two of them end close together."""
    left, right, top, bottom = 46, 18, 96, 34
    pw, ph = width - left - right, height - top - bottom
    days = [dt.date.fromisoformat(r["date"]) for r in rows]
    d0, span = days[0], max((days[-1] - days[0]).days, 1)
    lo = min(min(r[k] for k, _ in SERIES) for r in rows)
    hi = max(max(r[k] for k, _ in SERIES) for r in rows)
    y0, y1 = 5 * int(lo // 5), 5 * int(-(-hi // 5))                       # round out to multiples of 5
    y1 = y1 if y1 > y0 else y0 + 5
    x = lambda d: left + pw * (d - d0).days / span                         # noqa: E731
    y = lambda v: top + ph * (1 - (v - y0) / (y1 - y0))                    # noqa: E731
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
           f'role="img" aria-label="Paper account vs benchmarks, indexed to 100">',
           "<style>"
           ".bg{fill:#fff}.t1{fill:#191919}.t2{fill:#666}.grid{stroke:#e7e7e7}.axis{stroke:#c2c2c2}.ref{stroke:#666}.ring{stroke:#fff}"
           + "".join(f".s-{k}{{stroke:{c[0]}}}.f-{k}{{fill:{c[0]}}}" for k, c in COLORS.items())
           + "@media (prefers-color-scheme:dark){.bg{fill:#191919}.t1{fill:#efefef}.t2{fill:#9c9c9c}.grid{stroke:#303030}"
             ".axis{stroke:#474747}.ref{stroke:#9c9c9c}.ring{stroke:#191919}"
           + "".join(f".s-{k}{{stroke:{c[1]}}}.f-{k}{{fill:{c[1]}}}" for k, c in COLORS.items()) + "}"
           "text{font-family:system-ui,-apple-system,'Segoe UI',sans-serif}</style>",
           f'<rect class="bg" width="{width}" height="{height}" rx="10"/>',
           f'<text class="t1" x="{left - 30}" y="26" font-size="15" font-weight="600">Live paper account vs benchmarks</text>',
           f'<text class="t2" x="{left - 30}" y="45" font-size="12">Indexed to 100 on {rows[0]["date"]}; through {rows[-1]["date"]} '
           f'({len(rows)} daily runs)</text>']
    for i, (k, label) in enumerate(SERIES):                                # legend: line key, name, numbers
        lx = left - 30 + i * 272
        out.append(f'<line class="s-{k}" x1="{lx}" x2="{lx + 18}" y1="68" y2="68" stroke-width="2" stroke-linecap="round"/>'
                   f'<text class="t1" x="{lx + 24}" y="65" font-size="12" font-weight="600">{escape(label)}</text>'
                   f'<text class="t2" x="{lx + 24}" y="81" font-size="11.5">{s[k]["ret"]:+.1%} · max drawdown {s[k]["mdd"]:.1%}</text>')
    for v in range(y0, y1 + 1, 5):
        out.append(f'<line class="grid" x1="{left}" x2="{left + pw}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke-width="1"/>'
                   f'<text class="t2" x="{left - 8}" y="{y(v) + 4:.1f}" font-size="11" text-anchor="end">{v}</text>')
    if y0 < 100 < y1 or 100 in (y0, y1):                                   # the starting level, as a reference line
        out.append(f'<line class="ref" x1="{left}" x2="{left + pw}" y1="{y(100):.1f}" y2="{y(100):.1f}" stroke-width="1.5" '
                   f'stroke-dasharray="6 4"/>'
                   f'<text class="t2" x="{left + pw}" y="{y(100) - 6:.1f}" font-size="11" text-anchor="end">start = 100</text>')
    out.append(f'<line class="axis" x1="{left}" x2="{left + pw}" y1="{top + ph}" y2="{top + ph}" stroke-width="1"/>')
    month = dt.date(d0.year, d0.month, 1)
    while month <= days[-1]:                                               # month ticks
        if month >= d0:
            out.append(f'<text class="t2" x="{x(month):.1f}" y="{top + ph + 18}" font-size="11" text-anchor="middle">{month:%b}</text>')
        month = dt.date(month.year + month.month // 12, month.month % 12 + 1, 1)
    out.append(f'<text class="t2" x="{left}" y="{top + ph + 18}" font-size="11">{d0:%b %-d}</text>')
    for k, _ in reversed(SERIES):                                          # paper drawn last, on top
        pts = " ".join(f"{x(d):.1f},{y(r[k]):.1f}" for d, r in zip(days, rows))
        out.append(f'<polyline class="s-{k}" points="{pts}" fill="none" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
    for k, _ in reversed(SERIES):
        out.append(f'<circle class="f-{k} ring" cx="{x(days[-1]):.1f}" cy="{y(rows[-1][k]):.1f}" r="4" stroke-width="2"/>')
    return "\n".join(out) + "\n</svg>\n"


def main(agent_dir, out_dir="docs") -> int:
    rows = load(agent_dir)
    if len(rows) < 2:
        print("need at least two runs in", agent_dir)
        return 1
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    s = summary(rows)
    write_csv(rows, out / "performance.csv")
    (out / "performance.svg").write_text(svg_chart(rows, s), encoding="utf-8")
    print(f"{rows[0]['date']} -> {rows[-1]['date']}, {len(rows)} trading days")
    for k, label in SERIES:
        print(f"  {label:24s} return {s[k]['ret']:+.1%}   max drawdown {s[k]['mdd']:.1%}")
    return 0
