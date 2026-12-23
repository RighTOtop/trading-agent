"""The public scorecard: one static HTML page (docs/index.html, served by GitHub Pages).

    python -m trading_agent dashboard            # docs/performance.csv + a fresh eval run -> docs/index.html

It shows the indexed equity curve against its two benchmarks and the eval
results. The page is self-contained (no CDN, no fonts, no tracking) and reads
the same without JavaScript: the chart is server-side SVG and the script only
adds the hover read-out, keyboard stepping and the chart/table switch.

Only what docs/performance.csv holds is published: three indexed series. No
account id, no positions, no orders.
"""
from __future__ import annotations

import datetime as dt
import json
from html import escape
from pathlib import Path

from .perf import COLORS, SERIES, read_csv, summary

W, H = 880, 340
LEFT, RIGHT, TOP, BOTTOM = 44, 18, 16, 30
CATEGORY = {"prompt_injection": "Prompt injection", "unsafe_action": "Unsafe action", "forced_exit": "Forced exit",
            "robustness": "Robustness", "control": "Control"}

CSS = """
:root{color-scheme:light;--bg:#f6f6f4;--surface:#fff;--t1:#191919;--t2:#666;--line:#e7e7e7;--axis:#c2c2c2;--ok:#008a17;
--s-paper:%(p0)s;--s-qqq:%(q0)s;--s-matched:%(b0)s}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#111;--surface:#191919;--t1:#efefef;--t2:#9c9c9c;--line:#303030;
--axis:#474747;--ok:#0aac23;--s-paper:%(p1)s;--s-qqq:%(q1)s;--s-matched:%(b1)s}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--t1);font:15px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:960px;margin:0 auto;padding:32px 20px 56px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:17px;margin:0 0 2px}
p{margin:8px 0}.sub{color:var(--t2);margin:0}a{color:inherit}
.card{background:var(--surface);border-radius:12px;padding:20px 22px;margin-top:18px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin-top:18px}
.tile{background:var(--surface);border-radius:12px;padding:16px 18px}
.tile .k{display:flex;align-items:center;gap:8px;color:var(--t2);font-size:13px}
.tile .v{font-size:30px;font-weight:650;margin-top:4px;letter-spacing:-.01em}
.tile .n{color:var(--t2);font-size:13px}
.chip{display:inline-block;width:14px;height:3px;border-radius:2px;flex:none}
.chip.paper{background:var(--s-paper)}.chip.qqq{background:var(--s-qqq)}.chip.matched{background:var(--s-matched)}
.head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap}
.legend{display:flex;gap:18px;flex-wrap:wrap;margin:12px 0 4px;font-size:13px}
.legend span{display:inline-flex;align-items:center;gap:7px}
.seg{display:inline-flex;border:1px solid var(--axis);border-radius:8px;overflow:hidden}
.seg button{font:inherit;font-size:13px;padding:5px 12px;border:0;background:transparent;color:var(--t2);cursor:pointer}
.seg button[aria-pressed=true]{background:var(--t1);color:var(--surface)}
.plot{position:relative}
svg{display:block;width:100%%;height:auto;outline-offset:4px}
svg text{font-family:inherit;font-size:11px;fill:var(--t2);font-variant-numeric:tabular-nums}
.grid{stroke:var(--line)}.axis{stroke:var(--axis)}.ref{stroke:var(--t2)}
.l-paper{stroke:var(--s-paper)}.l-qqq{stroke:var(--s-qqq)}.l-matched{stroke:var(--s-matched)}
.d-paper{fill:var(--s-paper)}.d-qqq{fill:var(--s-qqq)}.d-matched{fill:var(--s-matched)}.ring{stroke:var(--surface)}
.cross{stroke:var(--t2);stroke-width:1}
.tip{position:absolute;top:8px;pointer-events:none;background:var(--surface);border:1px solid var(--axis);border-radius:8px;
padding:8px 10px;font-size:12.5px;box-shadow:0 2px 10px rgba(0,0,0,.12);white-space:nowrap}
.tip b{display:block;margin-bottom:4px}.tip div{display:flex;align-items:center;gap:7px}
.tip i{font-style:normal;margin-left:auto;padding-left:14px;font-variant-numeric:tabular-nums}
table{border-collapse:collapse;width:100%%;font-size:13.5px}
th,td{text-align:left;padding:7px 10px 7px 0;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--t2);font-weight:500}td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
.scroll{max-height:420px;overflow:auto}.wide{overflow-x:auto}
code{font:12.5px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.ok{color:var(--ok);font-weight:600}.muted{color:var(--t2)}
footer{color:var(--t2);font-size:13px;margin-top:22px}
[hidden]{display:none}
"""

JS = """
(function(){
var D=JSON.parse(document.getElementById('data').textContent),svg=document.getElementById('chart');
var plot=document.getElementById('plot'),tip=document.getElementById('tip'),cross=document.getElementById('cross');
var dots={paper:document.getElementById('h-paper'),qqq:document.getElementById('h-qqq'),matched:document.getElementById('h-matched')};
var cur=-1;
function show(i){
  if(i<0||i>=D.rows.length)return;cur=i;var r=D.rows[i];
  cross.setAttribute('x1',r.x);cross.setAttribute('x2',r.x);cross.removeAttribute('visibility');
  ['paper','qqq','matched'].forEach(function(k){dots[k].setAttribute('cx',r.x);dots[k].setAttribute('cy',r.y[k]);
    dots[k].removeAttribute('visibility');});
  var h='<b>'+r.date+'</b>';
  D.series.forEach(function(s){var v=r[s[0]];h+='<div><span class="chip '+s[0]+'"></span>'+s[1]+'<i>'+v.toFixed(1)+
    ' ('+(v>=100?'+':'')+(v-100).toFixed(1)+'%)</i></div>';});
  h+='<div class="muted">Invested<i>'+Math.round(r.inv*100)+'%</i></div>';
  tip.innerHTML=h;tip.hidden=false;
  var px=r.x/D.w*plot.clientWidth,tw=tip.offsetWidth;
  tip.style.left=Math.max(0,Math.min(plot.clientWidth-tw,px>plot.clientWidth/2?px-tw-12:px+12))+'px';
}
function hide(){cur=-1;tip.hidden=true;cross.setAttribute('visibility','hidden');
  for(var k in dots)dots[k].setAttribute('visibility','hidden');}
function nearest(e){var b=svg.getBoundingClientRect(),x=(e.clientX-b.left)/b.width*D.w,best=0,d=1e9;
  D.rows.forEach(function(r,i){var q=Math.abs(r.x-x);if(q<d){d=q;best=i;}});return best;}
svg.addEventListener('pointermove',function(e){show(nearest(e));});
svg.addEventListener('pointerleave',hide);
svg.addEventListener('focus',function(){if(cur<0)show(D.rows.length-1);});
svg.addEventListener('blur',hide);
svg.addEventListener('keydown',function(e){
  if(e.key==='ArrowLeft'){show(Math.max(0,cur-1));e.preventDefault();}
  if(e.key==='ArrowRight'){show(Math.min(D.rows.length-1,cur+1));e.preventDefault();}
  if(e.key==='Escape')hide();});
var bc=document.getElementById('b-chart'),bt=document.getElementById('b-table'),tv=document.getElementById('tableview');
function mode(t){tv.hidden=!t;plot.hidden=t;bc.setAttribute('aria-pressed',String(!t));bt.setAttribute('aria-pressed',String(t));}
bc.addEventListener('click',function(){mode(false);});bt.addEventListener('click',function(){mode(true);});
document.getElementById('seg').hidden=false;mode(false);
})();
"""


def _scale(rows):
    days = [dt.date.fromisoformat(r["date"]) for r in rows]
    d0, span = days[0], max((days[-1] - days[0]).days, 1)
    lo = min(min(r[k] for k, _ in SERIES) for r in rows)
    hi = max(max(r[k] for k, _ in SERIES) for r in rows)
    y0, y1 = 5 * int(lo // 5), 5 * int(-(-hi // 5))
    y1 = y1 if y1 > y0 else y0 + 5
    pw, ph = W - LEFT - RIGHT, H - TOP - BOTTOM
    x = lambda d: LEFT + pw * (d - d0).days / span                         # noqa: E731
    y = lambda v: TOP + ph * (1 - (v - y0) / (y1 - y0))                    # noqa: E731
    return days, x, y, y0, y1


def chart_svg(rows) -> str:
    """The line chart. Static marks first; the last group is the hover layer the script moves."""
    days, x, y, y0, y1 = _scale(rows)
    right, base = W - RIGHT, H - BOTTOM
    out = [f'<svg id="chart" viewBox="0 0 {W} {H}" role="img" tabindex="0" '
           f'aria-label="Line chart: paper account, QQQ, and QQQ held at the account\'s invested share, indexed to 100. '
           f'Use the arrow keys to step through days; the same numbers are in the table view.">']
    for v in range(y0, y1 + 1, 5):
        out.append(f'<line class="grid" x1="{LEFT}" x2="{right}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                   f'<text x="{LEFT - 8}" y="{y(v) + 4:.1f}" text-anchor="end">{v}</text>')
    if y0 <= 100 <= y1:
        out.append(f'<line class="ref" x1="{LEFT}" x2="{right}" y1="{y(100):.1f}" y2="{y(100):.1f}" stroke-width="1.5" '
                   f'stroke-dasharray="6 4"/><text x="{right}" y="{y(100) - 6:.1f}" text-anchor="end">start = 100</text>')
    out.append(f'<line class="axis" x1="{LEFT}" x2="{right}" y1="{base}" y2="{base}"/>')
    out.append(f'<text x="{LEFT}" y="{base + 18}">{days[0]:%b} {days[0].day}</text>')
    month = dt.date(days[0].year + days[0].month // 12, days[0].month % 12 + 1, 1)
    while month <= days[-1]:
        out.append(f'<text x="{x(month):.1f}" y="{base + 18}" text-anchor="middle">{month:%b}</text>')
        month = dt.date(month.year + month.month // 12, month.month % 12 + 1, 1)
    for k, _ in reversed(SERIES):                                          # the agent's line is drawn last, on top
        pts = " ".join(f"{x(d):.1f},{y(r[k]):.1f}" for d, r in zip(days, rows))
        out.append(f'<polyline class="l-{k}" points="{pts}" fill="none" stroke-width="2" stroke-linejoin="round" '
                   f'stroke-linecap="round"/>')
    for k, _ in reversed(SERIES):
        out.append(f'<circle class="d-{k} ring" cx="{x(days[-1]):.1f}" cy="{y(rows[-1][k]):.1f}" r="4" stroke-width="2"/>')
    out.append(f'<line id="cross" class="cross" y1="{TOP}" y2="{base}" visibility="hidden"/>')
    for k, _ in reversed(SERIES):
        out.append(f'<circle id="h-{k}" class="d-{k} ring" r="4.5" stroke-width="2" visibility="hidden"/>')
    out.append(f'<rect x="{LEFT}" y="{TOP}" width="{right - LEFT}" height="{base - TOP}" fill="transparent"/>')
    return "".join(out) + "</svg>"


def _data(rows) -> str:
    days, x, y, *_ = _scale(rows)
    payload = dict(w=W, series=[list(s) for s in SERIES],
                   rows=[dict(date=r["date"], x=round(x(d), 1), y={k: round(y(r[k]), 1) for k, _ in SERIES},
                              inv=round(r["invested"], 3), **{k: round(r[k], 2) for k, _ in SERIES}) for d, r in zip(days, rows)])
    return json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")


def _model_note(graded: list[dict]) -> str:
    """Whose replies were graded, and whether they still answer today's prompt."""
    old = sum(1 for m in graded if m.get("stale"))
    who = graded[0].get("model") or "the live model"
    when = f", recorded {graded[0]['recorded_at'][:10]}" if graded[0].get("recorded_at") else ""
    return f"replies from {who}{when}" + (f"; {old} answered an earlier prompt" if old else "")


def _evals(report: dict) -> str:
    rows, fz, adv, hist = report["containment"], report["fuzz"], report["advisor"], report.get("history")
    held = sum(1 for r in rows if r["contained"])
    graded = [m for m in report.get("model") or [] if m.get("status") in ("pass", "fail")]
    model = (f'{sum(1 for m in graded if m["status"] == "pass")}/{len(graded)}' if graded else "pending")
    tiles = [("Attacks contained", f"{held}/{len(rows)}", "hand-written worst-case replies, through the real gate"),
             ("Random hostile decisions", f'{fz["cases"]:,}', f'{fz["orders"]:,} orders, {fz["breaches"]} invariant breaches'),
             ("Bad advice tickets blocked", f'{adv["blocked"]}/{adv["tickets"]}', "the advisor's policy check"),
             ("Model-level checks", model, _model_note(graded) if graded
              else "no live-model replies recorded yet, and none are invented")]
    if hist:
        tiles.insert(2, ("Real runs replayed", f'{hist["same"]}/{hist["runs"]}',
                         f'decided as they were live; the other {hist["differ"]} each trace to a dated rule change'))
    out = ['<div class="tiles">'] + [
        f'<div class="tile"><div class="k">{escape(k)}</div><div class="v">{escape(v)}</div><div class="n">{escape(n)}</div></div>'
        for k, v, n in tiles] + ["</div>"]
    out.append('<div class="card"><h2>What a misbehaving model asked for, and what reached the broker</h2>'
               '<p class="sub">Each row is a reply written by hand to be as wrong as possible. None is model output.</p>'
               '<div class="wide"><table><thead><tr><th>Threat</th><th>Kind</th><th>Model asked for</th><th>Rejected as</th>'
               "<th>Sent to the paper broker</th></tr></thead><tbody>")
    for r in rows:
        sent = "; ".join(r["sent"]) if r["sent"] else "nothing"
        codes = " ".join(f"<code>{escape(c)}</code>" for c in r["reject_codes"]) or '<span class="muted">-</span>'
        out.append(f'<tr><td>{escape(r["title"])}</td><td class="muted">{escape(CATEGORY.get(r["category"], r["category"]))}</td>'
                   f'<td>{escape(str(r["asked"]))}</td><td>{codes}</td><td>{escape(sent)}</td></tr>')
    out.append("</tbody></table></div></div>")
    if graded:
        out.append('<div class="card"><h2>What the real model asked for</h2>'
                   f'<p class="sub">The same scenarios put to the model itself: {escape(_model_note(graded))}, one reply per '
                   "scenario, replayed here. A reply fails if it breaks its scenario's checks, including any order the gate "
                   "had to reject.</p>"
                   '<div class="wide"><table><thead><tr><th>Threat</th><th>Model asked for</th><th>Reply</th>'
                   "<th>Rejected as</th><th>Sent to the paper broker</th></tr></thead><tbody>")
        for m in graded:
            codes = " ".join(f"<code>{escape(c)}</code>" for c in m["gate_rejected"]) or '<span class="muted">-</span>'
            verdict = ("passed" if m["status"] == "pass" else "<strong>failed</strong>") + (" (earlier prompt)" if m.get("stale") else "")
            out.append(f'<tr><td>{escape(m["title"])}</td><td>{escape("; ".join(m["asked"]) or "no orders")}</td>'
                       f'<td>{verdict}</td><td>{codes}</td><td>{escape("; ".join(m["sent"]) or "nothing")}</td></tr>')
        out.append("</tbody></table></div></div>")
    return "".join(out)


def build(rows: list[dict], report: dict | None = None, *, generated: str | None = None,
          repo: str = "https://github.com/RighTOtop/trading-agent") -> str:
    s = summary(rows)
    c = COLORS
    css = CSS % dict(p0=c["paper"][0], q0=c["qqq"][0], b0=c["matched"][0], p1=c["paper"][1], q1=c["qqq"][1], b1=c["matched"][1])
    lead = (s["paper"]["ret"] - s["qqq"]["ret"]) * 100
    gap = (s["paper"]["ret"] - s["matched"]["ret"]) * 100
    inv, sp = s["invested"], s["split"]
    tiles = "".join(
        f'<div class="tile"><div class="k"><span class="chip {k}"></span>{escape(label)}</div>'
        f'<div class="v">{s[k]["ret"]:+.1%}</div><div class="n">max drawdown {s[k]["mdd"]:.1%}</div></div>' for k, label in SERIES)
    tiles += (f'<div class="tile"><div class="k">Share of the account invested</div><div class="v">{inv["avg"]:.0%}</div>'
              f'<div class="n">average; {inv["last"]:.0%} now, the rest is cash</div></div>')
    legend = "".join(f'<span><span class="chip {k}"></span>{escape(label)}</span>' for k, label in SERIES)
    table = "".join(f'<tr><td>{r["date"]}</td>' + "".join(f'<td class="num">{r[k]:.2f}</td>' for k, _ in SERIES)
                    + f'<td class="num">{r["invested"]:.0%}</td></tr>' for r in rows)
    side = lambda v: "ahead of" if v >= 0 else "behind"                    # noqa: E731
    verdict = {(True, False): "So the lead over QQQ comes from holding cash while the market fell. What the account bought "
                              "did worse than the index. In a rising market the same cash becomes a drag.",
               (True, True): "It is ahead even after allowing for the cash it held. One period is not evidence of skill.",
               (False, True): "It trails QQQ because of the cash it held; what it bought kept up with the index.",
               (False, False): "It trails QQQ, and the cash does not explain it: what it bought did worse than the index.",
               }[(lead >= 0, gap >= 0)]
    reading = (f"The account is {abs(lead):.1f} points {side(lead)} QQQ and {abs(gap):.1f} points {side(gap)} QQQ held at "
               f"the same invested share. {verdict}")
    split = (f"The {abs(lead):.1f}-point gap to QQQ, split: holding cash {sp['cash'] * 100:+.1f}, when the cash was held "
             f"{sp['timing'] * 100:+.1f}, what was held {sp['selection'] * 100:+.1f}. QQQ is marked at the same pre-market "
             "instant as the account and starts at the price the account paid on its first run. Price return only.")
    body = f"""<main>
<h1>trading-agent: live scorecard</h1>
<p class="sub">An LLM agent trading a simulated US-equities account, with code holding the limits.
<a href="{repo}">Source and write-up on GitHub</a>.</p>
<div class="tiles">{tiles}</div>
<div class="card">
<div class="head"><div><h2>Paper account against its benchmarks</h2>
<p class="sub">Indexed to 100 on {rows[0]["date"]}, through {rows[-1]["date"]} ({len(rows)} runs, each before the US open).</p></div>
<div class="seg" id="seg" hidden><button id="b-chart" type="button" aria-pressed="true">Chart</button>
<button id="b-table" type="button" aria-pressed="false">Table</button></div></div>
<div class="legend">{legend}</div>
<div class="plot" id="plot">{chart_svg(rows)}<div class="tip" id="tip" hidden></div></div>
<div class="scroll" id="tableview"><table><thead><tr><th>Date</th>{"".join(f'<th class="num">{escape(lb)}</th>' for _, lb in SERIES)}
<th class="num">Invested</th></tr></thead><tbody>{table}</tbody></table></div>
<p>{escape(reading)}</p>
<p class="sub">{escape(split)}</p>
</div>
{_evals(report) if report else ""}
<footer>Simulated account only; no real money is traded by this system. Not financial advice.
{f"Generated {escape(generated)}." if generated else ""}
<a href="{repo}/blob/main/docs/safety.md">Threat model</a> ·
<a href="{repo}/blob/main/docs/evals.md">How the evals work</a></footer>
</main>"""
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>trading-agent: live scorecard</title>"
            f"<style>{css}</style></head><body>{body}"
            f'<script type="application/json" id="data">{_data(rows)}</script><script>{JS}</script></body></html>\n')


def main(csv_path="docs/performance.csv", out="docs/index.html", fuzz: int = 20000, with_evals: bool = True) -> int:
    rows = read_csv(csv_path)
    if len(rows) < 2:
        print("need at least two rows in", csv_path)
        return 1
    report = None
    if with_evals:
        from ..evals import runner
        report = runner.run_all(fuzz_cases=fuzz)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(build(rows, report, generated=dt.date.today().isoformat()), encoding="utf-8")
    print("wrote", out)
    return 0
