"""Live paper-trading track record vs benchmarks.

Reads the agent's own run inputs (agent/input_*.json, written before every
trading decision), takes the account equity and the QQQ close of the same bar,
and writes:
  docs/performance.csv   date, paper, qqq, blend   (all indexed to 100)
  docs/performance.png   chart for the README

Benchmarks
  QQQ          buy-and-hold Nasdaq-100
  59/41 blend  59% QQQ + 41% cash, i.e. QQQ at the agent's average invested
               share; it shows how much of any edge is just holding cash.

No account id or position detail is exported, only the indexed equity curve.
"""
import argparse
import csv
import glob
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLEND_EQ = 0.59


def load(agent_dir):
    rows = {}
    for f in sorted(glob.glob(os.path.join(agent_dir, "input_*.json"))):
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


def max_dd(xs):
    peak, dd = xs[0], 0.0
    for x in xs:
        peak = max(peak, x)
        dd = min(dd, x / peak - 1)
    return dd


def summary(rows):
    s = {}
    for k in ("paper", "qqq", "blend"):
        xs = [r[k] for r in rows]
        s[k] = dict(ret=xs[-1] / 100 - 1, mdd=max_dd(xs))
    return s


def write_csv(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["date", "paper", "qqq", "blend"])
        w.writeheader()
        for r in rows:
            w.writerow({k: (f"{v:.2f}" if isinstance(v, float) else v) for k, v in r.items()})


def plot(rows, s, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from datetime import date

    x = [date.fromisoformat(r["date"]) for r in rows]
    series = [("paper", "Paper agent", "#257de0", "-"),
              ("blend", "59% QQQ + 41% cash", "#6a4ce2", "--"),
              ("qqq", "QQQ buy & hold", "#f47230", "-")]
    fig, ax = plt.subplots(figsize=(9, 4.6), dpi=150)
    for k, label, c, ls in series:
        y = [r[k] for r in rows]
        ax.plot(x, y, color=c, lw=2, ls=ls,
                label=f"{label}: {s[k]['ret']:+.1%}, max drawdown {s[k]['mdd']:.1%}")
    ax.axhline(100, color="#bbbbbb", lw=0.8)
    ax.set_ylabel("Indexed to 100", color="#666666")
    ax.set_title(f"Live paper account vs benchmarks, {rows[0]['date']} to {rows[-1]['date']}",
                 loc="left", fontsize=11, color="#191919")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color("#cccccc")
    ax.tick_params(colors="#666666", labelsize=8)
    ax.grid(axis="y", color="#eeeeee", lw=0.8)
    ax.legend(loc="lower left", frameon=False, fontsize=8)
    fig.savefig(path, bbox_inches="tight")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--agent-dir", default=os.path.join(ROOT, "agent"))
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "docs"))
    a = ap.parse_args()
    rows = load(a.agent_dir)
    if len(rows) < 2:
        raise SystemExit("need at least two runs in " + a.agent_dir)
    os.makedirs(a.out_dir, exist_ok=True)
    s = summary(rows)
    write_csv(rows, os.path.join(a.out_dir, "performance.csv"))
    plot(rows, s, os.path.join(a.out_dir, "performance.png"))
    print(f"{rows[0]['date']} -> {rows[-1]['date']}, {len(rows)} trading days")
    for k in ("paper", "qqq", "blend"):
        print(f"  {k:6s} return {s[k]['ret']:+.1%}   max drawdown {s[k]['mdd']:.1%}")


if __name__ == "__main__":
    main()
