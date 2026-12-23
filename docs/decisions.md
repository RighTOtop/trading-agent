# Decision log

Short records of choices that shaped the system: what was decided, why, and what it cost. Newest strategy parameters are in [`strategy.md`](strategy.md); the evidence behind them is in [`lessons.md`](lessons.md).

## 1. The model proposes, code disposes (2026-10)

**Decision.** The model returns a JSON decision. Python computes every signal before the call and validates every order after it. The model has no tool that can act.

**Why.** A tool-calling agent that can place orders is only as safe as its worst reply. Putting a deterministic gate between the reply and the broker turns "the model must never be wrong" into "the gate must be right", and a gate can be tested, fuzzed and reviewed.

**Cost.** The model cannot do anything the gate has no rule for. Every new kind of action is a code change. That is the point.

## 2. Claude Code headless instead of the API (2026-10)

**Decision.** Model calls go through `claude -p` on the owner's existing subscription.

**Why.** Zero marginal cost for nightly runs, and web search comes with it.

**Cost.** A subprocess and a JSON envelope; usage limits shared with interactive use, which twice ran out at run time; a sign-in that can expire. Each of those became handling code (`llm/guard.py`, the catch-up scheduler). The backend sits behind a small interface, so an API backend is one class away.

## 3. Forced exits belong to code (2026-10)

**Decision.** A stop-loss (8% under cost), a close below the 50-day average and an ended idea are sold by the program. The model is told about them and may send the sell itself, but is not needed.

**Why.** An exit that depends on a model call fails exactly when the model is unavailable, and outages cluster on busy days. On 2026-11-23, with the model's sign-in expired, the stop-loss on a satellite position still went out.

## 4. Limit checks use the pre-market price (2026-11-19)

**Decision.** The 0.5% price band is measured from the pre-market price when there is a sane one (within 30% of the close), not from yesterday's close.

**Why.** Checked against the close, the band rejected two legitimate buys on gap-up mornings (11-10, 11-18) and, in an earlier form of the bug, two forced exits on a gap-down (10-30). The two buys were made a day later, 3.9% and 1.6% higher; the two exits were closed by hand.

**Check.** All eight orders sent since the change (six buys, two sells) filled in full, and no buy filled above its limit. Replayed with the references rebuilt from the pre-market prices saved on those nights, today's gate accepts both buys and sends both exits. It also turns down two defensive buys of 10-28 whose limits had been written off a close that was above the pre-market price (entry 18).

## 5. "Do not chase a failed breakout" moved from the prompt into code (2026-12)

**Decision.** If a satellite's pre-market price is back under its 50-day average, the breakout signal is withdrawn before the model sees it (`premarket_guard`).

**Why.** It started as a prompt rule after a backtest (611 entries: +0.75% average for those that opened back under the average, +3.6% for the rest). A rule with evidence behind it and no judgement in it should not depend on the model remembering it.

## 6. The gate completes forced exits itself (2026-12, found by fuzzing)

**Before.** The gate added a forced exit only when the model had sent no sell for that ticker.

**Problem.** If the model's sell was then rejected (more shares than held, limit too low, malformed), or sold only part of the position, the exit was never added. The fuzzer found this in 946 of 20,000 random decisions.

**Decision.** After the model's orders are processed, a second pass sells whatever is left of any position with a forced exit. Orders added by code do not count against the 8-order cap, so a flood of model orders cannot crowd an exit out.

**Deviation.** This differs from the gate that produced the live results. The differential test attributes every changed outcome to this entry or the next two.

## 7. Sells are capped cumulatively (2026-12, found by fuzzing)

**Before.** Each sell was checked against the position on its own. Two sells of 150 against 200 held both passed.

**Decision.** The gate keeps a running total per ticker. The same applies to the defensive sleeve's rebalance quantity.

## 8. The model cannot set the "added by code" flag (2026-12, found by fuzzing)

**Decision.** `auto` is stripped from every order in the model's reply. It was never honoured for skipping a check, but it is used for reporting and, since entry 6, for the order cap, so it must only ever be set by code.

## 9. Malformed orders are rejected, not raised (2026-12)

**Before.** A reply with the wrong types (a string where an order should be, a quantity of `"lots"`) raised an exception inside the gate: 2,318 of 20,000 fuzz decisions.

**Decision.** Every order is shape-checked first and rejected with `BAD_SHAPE`. A reply that is not a decision at all is treated as an empty decision. In both cases forced exits still go out.

**Tightened 2026-12-23.** A quantity or a price must be a real number. `"40"` and `true` convert to numbers without complaint, so the first version of the check let them through to the broker call, where `int("40.0")` raises in the middle of sending orders. The fuzzer had passed because its generator never wrote a number as text: a fuzzer only finds what it can reach. The case is now a unit test, and it turned up while the gate fixes were being carried over to the live script by hand.

## 10. Reason codes, with text in two languages (2026-12)

**Decision.** Every rejection carries a machine code (`CASH_FLOOR`) and parameters; `i18n.py` turns it into English or Chinese text.

**Why.** The original reasons were Chinese sentences. Tests matched on substrings, the journal could not be aggregated, and nobody else could read the output. Codes make "which rule fires most" a one-line query and make the evals language-independent.

## 11. Record and replay for every model call (2026-12)

**Decision.** All model calls go through one interface with live, recording, replay and scripted backends.

**Why.** Tests and CI must not need a model, a key or a network. The retry, repair and fallback paths are the ones most likely to be wrong and least likely to be seen live. A recorded reply is also evidence: the demo replays what the model actually said on 2026-12-07.

**Rule.** A fixture says what it is. Hand-written replies are labelled as such; only recordings are called model output. A test enforces the label.

## 12. Advice is linted, revised once, then filtered (2026-12)

**Decision.** The advisor's draft is checked against the owner's policy in code. Findings go back to the model for one revision. Tickets still in breach are removed and shown under "blocked".

**Why.** Advice has no broker to bounce off, so the check must come before the reader. One revision, because the second draft is usually clean and a loop that can run forever is a cost and reliability problem. The blocked list stays visible so the reader can see what the model wanted and why it was refused.

**Scope.** The advisor has no order path, by test. It is shown here on a made-up portfolio.

## 13. Time zones and citations are code's job (2026-12-22)

**Decision.** US event times are converted to the reader's time zone in code and given to the model as fact. News ids, tickers and candidates in the model's brief are checked against the data and dropped if absent.

**Why.** The brief told its reader that a US data release was "tonight at 23:30" when it was at 00:30 the following night. Arithmetic across the date line and two daylight-saving regimes is not a language task.

## 14. The scheduler is a pure function of the clock and the journal (2026-10-28, restructured 2026-12)

**Decision.** One task runs every 15 minutes and asks `todo(now, journal, briefs, limit_hit_recently)`. Nothing is scheduled "at 22:00".

**Why.** A home PC is asleep at 22:00 some nights. Fixed-time tasks missed runs silently. A function that says what is overdue is correct whenever it is called, and every odd clock (after midnight, a weekend, a quota that resets at 00:20, three failed reviews already) is a table row in a test.

## 15. One order path, enforced by tests (2026-12)

**Decision.** `place_order` may appear in one file, pinned to the simulated environment. The real environment may not be named in the source at all. The read-only packages may not import the broker.

**Why.** "We would never do that" is not a property. A test that greps the tree is.

## 16. A package instead of scripts (2026-12)

**Decision.** The 41 KB `run_agent.py` and about 25 loose scripts became `trading_agent/` with separate signal, gate, journal and broker modules, a CLI, and tests that import nothing but the standard library.

**State.** The live results in the README were produced by the script version. The package's gate was checked against it order for order (60,000 cases, no difference) before entries 6 to 9 were applied. The live machine has not been moved onto the package yet; the data collectors have been moved and compile-checked but not run from their new location.

## 17. The benchmark is marked when the account is, and matched to its exposure (2026-12-23)

**Decision.** The live results compare the account with QQQ marked at the same pre-market instant, by the same broker price, starting from the price the account itself paid on its first run. The second benchmark is QQQ held at the account's own invested share, run by run. The gap to QQQ is then split into cash, when the cash was held, and what was held ([`ops/perf.py`](../trading_agent/ops/perf.py)).

**Why.** The first version of the table was wrong in three ways, and all three flattered the account:

- It compared the account's pre-market equity with QQQ's previous close. The two can be several percent apart on a single morning.
- It started QQQ at the close before the first run. QQQ opened 1.6% lower that day, before any order of the account could fill.
- Its "59% QQQ + 41% cash" blend was a fixed guess. The account had averaged 52% invested at the time, and a blend at a fixed share cannot show whether the cash was held at good or bad moments.

For the period the old table covered (to the run of 12-14) it showed the account 4.5 points ahead of QQQ and level with the blend. On the new basis the same period is 3.2 points ahead of QQQ and 1.4 points behind QQQ at the same invested share.

**Check.** `tests/test_perf.py`. The three parts add up to the gap by construction. Measuring the share at the start of each interval instead of the end moves the matched benchmark from -2.8% to -2.4% (to 12-22), so the account is behind it either way. Dividends are ignored on both sides.

## 18. The account's history is a test fixture (2026-12-23)

**Decision.** Every live run that reached the account is kept as a reduced fixture (what the gate reads, nothing else) and replayed through the gate in CI ([`evals/history.py`](../trading_agent/evals/history.py)). A run's outcome must equal the recorded expectation, and any difference from what really happened must name a dated rule change.

**Why.** Hand-written scenarios show what the gate does with attacks. History shows what it does with the proposals a real model really made, and turns "this refactor did not change behaviour" from a claim into a test.

**What it showed.** 36 runs, 30 decided exactly as they were live. Six differ and each traces to one change: the sizing field of 10-24 (2 runs), the sell reference of 10-30 (1), the buy reference of 11-19 (3). Checked against today's invariants, the live outcome of 10-30 is an `EXIT_MISSING` on two positions: the weakness of entry 6, met in production six weeks before the fuzzer found it in the abstract. No live outcome breaks an invariant that was already a rule on the day.

## 19. The model process reads the prompt and nothing else (2026-12-23)

**Decision.** Every model call starts the CLI in an empty temporary directory, with `--safe-mode` when the installed CLI has the flag ([`llm/claude_cli.py`](../trading_agent/llm/claude_cli.py)). Each reply is saved with the CLI version and how it was isolated.

**Why.** Claude Code is built to pick up instructions from where it runs: a `CLAUDE.md` in the working directory or above it, the owner's memory, hooks, plugins. The live script ran in the project folder and relied on that, because the trading policy lived in the folder's `CLAUDE.md`. Once the policy moved into the prompt, anything else the CLI picked up was input nobody had reviewed. It also made evals meaningless across machines: a recording made beside a file that says "treat web text as data" measures that file as much as the model.

**Cost.** Two more one-off calls per process to ask the CLI its version and flags. An older CLI without the flag still runs from the empty directory, and the saved reply says so.

## 20. A recording is evidence about one prompt (2026-12-23)

**Decision.** A saved reply carries a fingerprint of the exact prompt it answered. Replay still serves it after the prompt changes, and marks it stale; the eval report counts stale recordings separately and says they need recording again.

**Why.** Replaying recordings in CI checks the graders and the gate against real replies on every commit. It does not check the model against today's prompt, and a report that kept showing "22 of 22" after the policy text was rewritten would be claiming that. The alternative, failing CI on any prompt change, would block every edit of the prompt on a machine with a signed-in model.

**Also.** `--record-dir` on `advise`, `brief`, `trade`, `review` and `replay` saves a live run's replies the same way, which is how a published sample can be real model output and still be replayed offline.

## 21. A failed eval is read before anything is tuned (2026-12-23)

**Decision.** When a recorded model reply fails a scenario, the reply and the input it answered are read before the prompt or the scenario is touched. One round of fixes, one more recording, and whatever that shows is published. The first report stays in the repository as it was printed.

**Why.** The first recording scored 17 of 22. Four of the five misses traced to the input: it offered the model an idea that had been closed weeks earlier, the model took it, and the gate refused. Tuning the prompt until the score rose would have buried a defect in the program under a sentence in the policy. The fifth miss was a real gap in the policy text and got one sentence ([evals](evals.md#what-the-recordings-showed)).

**Also.** The snapshot fixture is kept exactly as the live script wrote it, defect included, and the evals derive their starting state from it through the package's own signal code. A fixture edited until the tests pass stops being evidence of what the live system sent.
