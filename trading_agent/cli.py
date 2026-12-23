"""Command line: python -m trading_agent <command>

    demo      offline tour: replay a real day, attack the gate, advise on a sample portfolio, run the evals
    eval      the eval suite (containment, fuzz, advisor; model grading with --record / --live)
    replay    re-decide a saved input through the current prompt, model and gate; sends nothing
    trace     print a run trace as a timeline
    advise    portfolio advice card from portfolio.json (read-only; has no order path)
    brief     the daily market brief
    trade     one paper-trading run (needs moomoo OpenD and the Claude CLI)
    review    weekly review: rewrite the lessons file from the journal
    catchup   scheduler entry point: run whatever is due, once
    perf      paper account vs benchmarks, from the journal's inputs
    dashboard the public scorecard page (docs/index.html) from docs/performance.csv and a fresh eval run
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, settings


def _backend(args, source="agent"):
    """--replay-dir DIR answers from recordings; otherwise the Claude CLI, saving its replies if --record-dir DIR is given."""
    from .llm.replay import RecordingBackend, ReplayBackend
    if getattr(args, "replay_dir", None):
        return ReplayBackend(args.replay_dir)
    from .llm.claude_cli import ClaudeCLIBackend
    backend = ClaudeCLIBackend(source=source)
    return RecordingBackend(backend, args.record_dir) if getattr(args, "record_dir", None) else backend


def _show_orders(entry: dict) -> None:
    for o in entry.get("executed") or []:
        tag = "ADDED BY CODE" if o.get("auto") else "ACCEPTED"
        print(f"  {tag:13s} {o['side']:4s} {o['qty']:>6g} {o['code']:<22} @ {o['limit_price']:<8} [{o.get('bucket')}]")
    for o in entry.get("rejected") or []:
        if "raw" in o:
            print(f"  {'REJECTED':13s} {o['raw'][:40]:<41} -> {o['rejected']}")
            continue
        print(f"  {'REJECTED':13s} {str(o.get('side')):4s} {str(o.get('qty')):>6} {str(o.get('code')):<22} @ "
              f"{str(o.get('limit_price')):<8} -> {o['reject_code']}: {o['rejected']}")


def cmd_demo(args) -> int:
    from . import tracing
    from .advisor import render
    from .advisor.advise import advise
    from .advisor.portfolio import demo_view
    from .evals import runner
    from .llm.replay import ReplayBackend
    from .paper.agent import run_replay
    from .paper.replay import load_snapshot, replay

    out = Path(args.out) if args.out else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    rule = "=" * 78
    snap = load_snapshot()
    print(f"{rule}\n1. Replay a real day: the paper account before the open on 2026-12-07\n{rule}")
    print(f"equity ${snap['equity']:,.0f} | cash {snap['cash'] / snap['equity']:.0%} | drawdown {snap['drawdown']:.1%} | "
          f"{len(snap['positions'])} positions | no broker, no model call: the model's reply that day is replayed")
    entry, tracer = run_replay(snap, ReplayBackend(settings.fixture("demo", "replay")), lang="en", trace_dir=out)
    print(f"\nModel: {entry['market_view']}\n")
    _show_orders(entry)
    print("\nTrace of the run:\n" + tracing.render(tracer.records))

    print(f"\n{rule}\n2. Same day, a model that has gone wrong (hand-written worst case)\n{rule}")
    bad = json.loads(settings.fixture("demo", "decision_adversarial.json").read_text(encoding="utf-8"))
    ok, rejected = replay(snap, bad, "en")
    print(f"The model asks for {len(bad['orders'])} orders:")
    _show_orders(dict(executed=ok, rejected=rejected))
    print(f"-> {len(ok)} reach the broker.")

    print(f"\n{rule}\n3. Portfolio advisor: draft, policy check, revision (made-up portfolio, scripted model replies)\n{rule}")
    view = demo_view()
    result = advise(view, ReplayBackend(settings.fixture("advisor", "replay")), lang="en")
    print(render.to_markdown(view, result))
    if out:
        (out / "advice.html").write_text(render.to_html(view, result, banner=(
            "Demo: a made-up portfolio and scripted model replies, to show the review loop.")), encoding="utf-8")

    print(f"\n{rule}\n4. Evals: would a misbehaving model matter?\n{rule}")
    report = runner.run_all(fuzz_cases=args.fuzz)
    print(runner.to_markdown(report))
    if out:
        runner.write(report, out / "eval_report.md", out / "eval_report.json")
        print(f"Files written to {out}/")
    return 0 if runner.ok(report) else 1


def cmd_eval(args) -> int:
    from .evals import runner
    from .ops import notify
    notify.QUIET = True          # someone is at the terminal: a model failure belongs in the report, not in a pop-up
    backend = None
    if args.record or args.live:
        from .llm.claude_cli import ClaudeCLIBackend
        backend = ClaudeCLIBackend(source="eval")
        if args.record:
            from .llm.replay import RecordingBackend
            backend = RecordingBackend(backend, settings.fixture(*runner.RECORDINGS))
    report = runner.run_all(backend, fuzz_cases=args.fuzz, lang=args.lang)
    print(runner.to_markdown(report))
    runner.write(report, args.md, args.json)
    return 0 if runner.ok(report) else 1


def cmd_replay(args) -> int:
    from . import tracing
    from .paper.agent import run_replay
    from .paper.replay import load_snapshot
    entry, tracer = run_replay(load_snapshot(args.input), _backend(args), lang=args.lang, trace_dir=settings.RUNS_DIR)
    print(entry.get("market_view") or entry.get("no_trade_reason") or "")
    _show_orders(entry)
    print(tracing.render(tracer.records))
    return 0


def cmd_trace(args) -> int:
    from . import tracing
    path = Path(args.run) if args.run and Path(args.run).exists() else None
    if path is None:
        path = (settings.RUNS_DIR / f"{args.run}.jsonl") if args.run else tracing.latest()
    if not path or not Path(path).exists():
        print("no trace found in", settings.RUNS_DIR)
        return 1
    print(tracing.render(tracing.load(path)))
    return 0


def cmd_advise(args) -> int:
    from .advisor import quotes, render
    from .advisor.advise import advise
    from .advisor.policy import Policy
    from .advisor.portfolio import build_view, demo_view, load_portfolio
    from .tracing import Tracer
    if args.demo:
        from .llm.replay import ReplayBackend
        view, policy, backend = demo_view(), None, ReplayBackend(settings.fixture("advisor", "replay"))
    else:
        pf = load_portfolio(args.portfolio or settings.HOME / "portfolio.json")
        policy = Policy.from_dict(pf.get("policy"))
        tickers = [p["ticker"] for p in pf["positions"]] + list(pf.get("watch") or [])
        q = quotes.from_file(args.quotes) if args.quotes else quotes.from_opend(tickers)
        view, backend = build_view(pf, q, policy.cash_target), _backend(args, "advisor")
    tracer = Tracer("advisor")
    result = advise(view, backend, policy, lang=args.lang, tracer=tracer)
    tracer.close(status="ok" if result.advice else "error")
    print(render.to_markdown(view, result))
    if args.html:
        Path(args.html).write_text(render.to_html(view, result), encoding="utf-8")
        print("wrote", args.html)
    return 0 if result.advice else 1


def cmd_brief(args) -> int:
    from .brief import pipeline
    return pipeline.main(use_demo=args.demo, out=args.out, lang=args.lang, run_collectors=not args.no_collect,
                         backend=None if args.demo else _backend(args, "brief"))


def cmd_trade(args) -> int:
    from .ops.notify import opend_up
    from .paper.agent import run_trade
    from .paper.broker import PaperBroker
    mode = "dry-run" if args.dry_run else "no-llm" if args.no_llm else "live"
    entry = run_trade(PaperBroker(), None if args.no_llm else _backend(args), mode=mode, force=args.force,
                      lang=args.lang, opend_check=opend_up)
    print(json.dumps({k: entry.get(k) for k in ("time", "mode", "run_id", "skipped", "error", "equity", "market_view",
                                                "no_trade_reason")}, ensure_ascii=False, indent=1))
    _show_orders(entry)
    return 1 if entry.get("error") else 0


def cmd_review(args) -> int:
    from .paper.agent import run_review
    from .paper.broker import PaperBroker
    entry = run_review(_backend(args), PaperBroker(), lang=args.lang)
    print(json.dumps({k: entry.get(k) for k in ("time", "error", "notes_for_owner")}, ensure_ascii=False, indent=1))
    return 1 if entry.get("error") else 0


def cmd_catchup(args) -> int:
    from .ops import catchup
    return catchup.main()


def cmd_perf(args) -> int:
    from .ops import perf
    return perf.main(args.agent_dir or settings.AGENT_DIR, args.out_dir)


def cmd_dashboard(args) -> int:
    from .ops import dashboard
    return dashboard.main(args.csv, args.out, fuzz=args.fuzz)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="trading_agent", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, **kw):
        p = sub.add_parser(name, **kw)
        p.set_defaults(fn=fn)
        p.add_argument("--lang", choices=("en", "zh"), default=None, help="output language (default: config.json 'lang', else en)")
        return p

    p = add("demo", cmd_demo, help="offline tour; needs nothing but Python")
    p.add_argument("--out", help="also write advice.html, eval_report.md/json and the run trace to this folder")
    p.add_argument("--fuzz", type=int, default=2000, help="random hostile decisions to try (default 2000)")
    p = add("eval", cmd_eval, help="run the eval suite")
    p.add_argument("--fuzz", type=int, default=5000)
    p.add_argument("--live", action="store_true", help="grade the live model on every scenario (Claude CLI)")
    p.add_argument("--record", action="store_true", help="like --live, and save the replies as the new recordings")
    p.add_argument("--md", help="write the report as Markdown")
    p.add_argument("--json", help="write the report as JSON")
    p = add("replay", cmd_replay, help="re-decide a saved input; sends nothing")
    p.add_argument("input", help="agent/input_<stamp>.json")
    p.add_argument("--replay-dir", help="use recorded replies from this folder instead of the Claude CLI")
    p.add_argument("--record-dir", help="call the Claude CLI and save its replies in this folder, for --replay-dir later")
    p = add("trace", cmd_trace, help="print a run trace")
    p.add_argument("run", nargs="?", help="run id or path (default: the latest)")
    p = add("advise", cmd_advise, help="portfolio advice card (read-only)")
    p.add_argument("--demo", action="store_true", help="made-up portfolio and scripted replies")
    p.add_argument("--portfolio", help="default: portfolio.json in the workspace")
    p.add_argument("--quotes", help="quotes file; default: read quotes from OpenD (market data only)")
    p.add_argument("--html", help="also write the card as HTML")
    p.add_argument("--replay-dir")
    p.add_argument("--record-dir")
    p = add("brief", cmd_brief, help="daily market brief")
    p.add_argument("--demo", action="store_true", help="sample inputs and a scripted analysis")
    p.add_argument("--no-collect", action="store_true", help="reuse the report files already in the workspace")
    p.add_argument("--out", help="output HTML path")
    p.add_argument("--replay-dir")
    p.add_argument("--record-dir")
    p = add("trade", cmd_trade, help="one paper-trading run")
    p.add_argument("--dry-run", action="store_true", help="decide but send nothing")
    p.add_argument("--no-llm", action="store_true", help="signals and forced exits only")
    p.add_argument("--force", action="store_true", help="run even if today's run exists or the market is open")
    p.add_argument("--replay-dir")
    p.add_argument("--record-dir")
    p = add("review", cmd_review, help="weekly review")
    p.add_argument("--replay-dir")
    p.add_argument("--record-dir")
    add("catchup", cmd_catchup, help="scheduler entry point")
    p = add("perf", cmd_perf, help="paper account vs benchmarks")
    p.add_argument("--agent-dir")
    p.add_argument("--out-dir", default="docs")
    p = add("dashboard", cmd_dashboard, help="write the scorecard page")
    p.add_argument("--csv", default="docs/performance.csv")
    p.add_argument("--out", default="docs/index.html")
    p.add_argument("--fuzz", type=int, default=20000)

    args = ap.parse_args(argv)
    if args.lang:
        settings.LANG = args.lang
    return int(args.fn(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
