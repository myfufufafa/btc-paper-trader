# btc-paper-trader

A clean-room paper-trading framework for a two-plan BTC strategy:
**breakout (Plan A)** + **dip-buy (Plan B)**, with stop-loss, partial
take-profit (TP1 sells 50%, stop moves to breakeven) and TP2.

**Paper money only.** No real money, no exchange account, no API keys.
Prices come from Kraken's public REST API. Every trade is simulated.

## What it does

- `PlanStrategy` — pure state machine (`FLAT | LONG_A | LONG_B`), no I/O.
  One Plan A entry per daily candle; Plan B is cancelled if a daily close
  falls below the cancel level.
- `PaperAccount` — cash + position + trade journal, with validation that
  rejects negative quantities, non-positive prices and over-budget buys.
- `qty_for_risk` — position sizing from risk-per-trade, capped by max
  notional, floored to the exchange step size.
- `backtest` — runs the strategy over daily OHLC bars. Exits are checked
  conservatively: **stop-loss first**, then TP1, then TP2, so a bar that
  hits both is scored as a stop-out. Dip entries use the first touch of
  the zone (its top) as the entry price.
- `prices` — Kraken public OHLC + ticker, with validation: non-positive,
  non-finite or stale prices raise instead of flowing into a decision.

## Quick start

```bash
python cli.py quote                                  # live BTC/USD price
python cli.py simulate --close 61214                 # evaluate one tick
python cli.py backtest --csv data/btc_daily.csv      # backtest sample data
python cli.py backtest --fetch --days 180            # backtest live Kraken data
python cli.py backtest --csv data/btc_daily.csv --trend-ma 50   # MA-50 trend filter
python cli.py backtest --csv data/btc_daily.csv --trend-ma 50 --plan-b-regime-ma 20  # + Plan B regime gate
python cli.py backtest --csv data/btc_daily.csv --trend-ma 50 --plan-b-regime-ma 50 --plan-b-regime-mode slope  # slope gate (v0.4.0)
python cli.py backtest --csv data/btc_daily.csv --trend-ma 50 --plan-up plan-up.json --plan-down plan-down.json --regime-ma 20  # regime-fitted levels (v0.5.0)
python cli.py walk-forward --csv data/btc_daily.csv --fee-bps 5  # pre-flight + walk-forward folds (v0.6.0)
python cli.py luck-check --trials 81                 # multiple-testing check for a best-of-N pick (v0.7.0)
python cli.py stress --csv data/btc_daily.csv         # fee x slippage cost stress grid (v0.8.0)
python cli.py self-test                              # 143 offline unit tests
```

Custom plan (JSON, see `config.example.json`):

```bash
python cli.py backtest --csv data/btc_daily.csv --plan my-plan.json \
    --balance 1000 --risk 50 --max-notional 500 --fee-bps 5
```

## Honest backtest (real data, not a cherry-pick)

180 daily Kraken bars, 2026-06-02 → 2026-11-28, default plan
(breakout $62,550 / dip zone $57,700–$58,000), $1,000 start, $50 risk,
$500 max notional, no fees:

| metric | result |
|---|---|
| final equity | **$610.00 (−39.0%)** |
| round trips | 34 (2 wins, 5.9% win rate) |
| max drawdown | 41.6% |

**The strategy loses on this window — and that is the point of shipping
the backtest.** The fixed levels were set for late-November conditions;
BTC fell from ~$107k to ~$60k over the window, and the strategy kept
buying dips and breakouts into a downtrend with no trend filter.

## Trend filter (v0.2.0): Plan A only above the moving average

`--trend-ma N` gates Plan A entries on the N-bar moving average of prior
closes (previous close above its MA; no look-ahead — the average uses
only closes already known, and the first N bars are warm-up, so Plan A
is blocked until the MA exists). Plan B is deliberately **not** filtered:
a dip-buy is counter-trend by design. Same data, same plan, same costs:

| filter | final equity | round trips | win rate | max drawdown | Plan A blocked |
|---|---|---|---|---|---|
| none (baseline) | $610.00 (−39.0%) | 34 | 5.9% | 41.6% | — |
| MA-20 | $840.98 (−15.9%) | 20 | 10.0% | 18.8% | 59 |
| MA-50 | $806.44 (−19.4%) | 25 | 12.0% | 26.3% | 53 |
| MA-100 | $824.31 (−17.6%) | 22 | 9.1% | 22.8% | 89 |

**Reading this honestly:** every filter roughly halves the loss and the
drawdown, but the strategy still loses in this window — the remaining
losses are dominated by unfiltered Plan B dip-buys in a downtrend. The
filter helps; it does not fix. And MA-20 is *not* declared "best": picking
a window from one 180-bar sample would be overfitting.

Reproduce: `python cli.py backtest --csv data/btc_daily.csv --trend-ma 50`.

## Regime gate for Plan B (v0.3.0) — tested out-of-sample, did NOT help

`--plan-b-regime-ma N` gates Plan B dip-buys on the same rule: the
previous close must be above its N-bar moving average, so dips are only
bought while the wider trend is still up. Same no-look-ahead rule and
warm-up behaviour as the Plan A filter; Plan A is never filtered by it.
Blocked dip-buys are counted as `plan_b_blocked_by_regime`.

**Out-of-sample protocol (decided before seeing results):** split the
180 bars in half — in-sample 2026-06-02 → 2026-08-30 (90 bars) to pick
the B window among MA-20 / MA-50, out-of-sample 2026-08-31 → 2026-11-28
(90 bars) to judge it. MA-100 was excluded as a candidate: a 90-bar
window cannot warm up a 100-bar average, so it would "win" trivially by
blocking every dip-buy. The out-of-sample return is read off the
full-run equity curve (`curve[179] / curve[89] − 1`), so the moving
averages always use real history, never future data.

| config | in-sample (90 bars) | out-of-sample (90 bars) | full 180 bars |
|---|---|---|---|
| baseline | −2.92% (6 trades) | −37.16% | $610.00 (−39.0%), 34 trades |
| A-gate MA-50 only | **+3.77%** (6 trades) | **−22.29%** | $806.44 (−19.4%), 25 trades |
| A50 + B-regime MA-20 | −0.85% (5 trades) | −23.03% | $763.16 (−23.7%), 22 trades |
| A50 + B-regime MA-50 | −0.85% (5 trades) | — (same as MA-20) | $763.16 (−23.7%), 22 trades |
| B-regime MA-50 alone | — | — | $612.92 (−38.7%), 32 trades |

**Reading this honestly — the gate failed its own test.** In-sample it
fired exactly once (1 dip-buy blocked), so the "pick" of MA-20 over
MA-50 was noise: the two windows give identical results everywhere
(the blocked dips sat below both averages). Out-of-sample the gate made
things *slightly worse* (−23.03% vs −22.29% for A-gate only): the four
dip-buys it blocked full-sample included at least one that would have
won, and blocking B left the strategy flat to take other entries instead
(Plan A blocked count rose 53 → 61). The gate stays as an **optional
flag, not a default, and is not claimed as an improvement**. Next step
is a different regime definition (e.g. distance below the MA, or MA
slope, instead of a binary above/below) and/or per-regime level re-fit —
again tested out-of-sample before any claim.

Before using this for anything beyond learning:

1. ~~try a different Plan B regime definition (distance below the MA, or
   MA slope)~~ — **done in v0.4.0, also failed (see below)**, and
2. ~~re-fit the levels per regime instead of hard-coding one set~~ —
   **done in v0.5.0 (see below): passed the letter of the test, failed
   the mechanism check — not shipped as a default.**

The backtest is reproducible: `data/btc_daily.csv` is the exact Kraken
series used, and `python cli.py backtest --fetch --days 180` re-fetches it
(the last, still-forming candle may shift the final trade by a few cents).

## Alternative regime definitions (v0.4.0) — also tested, also did NOT help

The v0.3.0 binary gate (previous close above MA) failed, so the next
step from the list above was tried: `--plan-b-regime-mode` selects how
the MA is read, all from prior closes only (no look-ahead):

- `binary` (default) — previous close above MA-N.
- `slope` — the N-bar MA is not falling over the last
  `--plan-b-regime-slope-bars` bars (default 10): MA now >= MA K bars ago.
- `distance` — block only when the previous close sits more than
  `--plan-b-regime-distance-pct` percent below MA-N (default 3.0), so
  ordinary dips near the average are still taken.

Same pre-registered protocol as v0.3.0 (90/90 split, window returns
sliced from the full-run equity curve, win = beats the A50-only baseline
on **both** windows). Reproduce with
`python3 scripts/regime_protocol.py`:

| config | in-sample (90 bars) | out-of-sample (90 bars) | full 180 bars |
|---|---|---|---|
| A50, no gate (baseline) | **+3.77%** | **−22.29%** | $806.44 (−19.4%), 25 trades, 3 wins |
| A50 + slope MA-50/10 | −0.85% | −23.03% | $763.16 (−23.7%), 22 trades, 1 win |
| A50 + distance MA-50/3% | −0.85% | −23.03% | $763.16 (−23.7%), 22 trades, 1 win |
| A50 + binary MA-50 (v0.3.0) | −0.85% | −23.03% | $763.16 (−23.7%), 22 trades, 1 win |

**Reading this honestly — the definition was not the problem.** All
three definitions give *identical* results on this dataset: they block
exactly the same 4 dip-buys (1 in-sample, 3 out-of-sample), and blocking
them costs 2 of the strategy's 3 winners (25 → 22 trades, 3 → 1 wins).
The definitions genuinely differ — on the raw closes they disagree on
29 of 120 post-warm-up bars — but they coincide on every bar where a
dip-buy setup actually occurred, so no redefinition of "downtrend" on
this MA rescues the gate. The blocked dips bounced to TP1 often enough
that skipping them hurts; the gate's premise (dip-buys in a downtrend
are the losers) is wrong for this sample. All three modes stay as
**optional flags, not defaults, none claimed as an improvement**. The
remaining step is per-regime level re-fit — again tested out-of-sample
before any claim.

Note on method: a fresh backtest per window was tried first and
discarded — restarting at $1,000 re-imposes the 50-bar MA warm-up, so
the out-of-sample window trades only 3 times and the comparison is
meaningless. The equity-curve slice (same as v0.3.0) is the protocol;
`scripts/regime_protocol.py` documents it.

## Regime-fitted levels (v0.5.0) — passed the test on paper, failed the mechanism check

The last step from the v0.3.0 list: instead of one fixed set of levels,
fit entry levels separately per regime. `--plan-up FILE --plan-down FILE
--regime-ma N` gives each regime its own plan — the regime of a bar is
its previous close versus the N-bar moving average of prior closes
only, and the plan is swapped only while FLAT, so an open position
always keeps its entry plan's SL/TP (`PlanStrategy.use_plan` refuses a
swap mid-position). `backtest` also records `round_trip_spans`
(entry/exit date + PnL per position) so window activity can be counted
without re-running a backtest per window.

Same pre-registered protocol as v0.3.0/v0.4.0 (90/90 split, window
returns sliced from the full-run equity curve, win = beats the A50-only
baseline on **both** windows). Regime MA-20, chosen before seeing
results: a 50-bar warm-up would leave only 40 tradeable in-sample bars
for a per-regime fit. Grid, deliberately coarse: Plan A breakout
×{0.97, 1.00, 1.03}, Plan B zone shifted {−3%, 0%, +3%} (SL/TP fixed —
only *entry* levels are re-fitted). Reproduce with
`python3 scripts/refit_levels.py`:

| config | in-sample (90 bars) | out-of-sample (90 bars) | full 180 bars |
|---|---|---|---|
| A50, fixed levels (baseline) | +3.77% | −22.29% | $806.44 (−19.4%), 25 trades, 3 wins |
| A50 + fitted levels (up ×0.97/z+3%, down ×0.97/z+0%) | **+7.00%** | **−21.61%** | $838.72 (−16.1%), 26 trades, 4 wins |

**The verdict by the pre-registered rule is IMPROVEMENT — and the
mechanism check says not so fast.** The script's post-hoc ablation
(added 2026-12-03, clearly labelled, it does not rewrite the verdict)
shows the whole gain comes from exactly **one** extra trade: raising
the uptrend dip zone +3% ($57,700–$58,000 → $59,431–$59,740) catches
one more dip-buy on 2026-06-05 that wins +$32.28 by 2026-06-14. The
breakout multiplier alone changes nothing; the downtrend zone shift
alone makes both windows *worse*. And the out-of-sample "gain" is a
denominator effect: **0 of 19 out-of-sample trades changed** — the
same dollar losses divided by a larger split equity (the +$32 from
June) also "improves" the percentage. There is no evidence the fitted
levels trade better out-of-sample.

So the fitted levels are **not shipped as a default** and are not
claimed as a real improvement — the protocol's binary rule was met, but
the effect is one in-sample trade and a base effect, not a better
strategy. The feature itself (regime-dependent plans via the CLI) stays,
because it is the tooling a real per-regime fit would need; the fitted
numbers live only in `scripts/refit_levels.py` as a reproducible
experiment. The strategy still loses heavily out-of-sample (−21.61%),
and the next honest step is a different idea altogether, not another
knob on these levels.

## Walk-forward + pre-flight (v0.6.0) — 0 of 3 folds positive

A single full-sample number is easy to fool yourself with: the plan
levels were chosen while looking at some window of history, so that
window is in-sample by construction. `walk-forward` splits history
into consecutive folds (train 90 bars, test the next 30, step 30 so
test windows never overlap) and reports in-sample and out-of-sample
side by side. The plan is **fixed** — nothing is re-fit per fold, so
this is a consistency check across periods, not an optimiser. Before
any fold runs, a pre-flight checklist validates the inputs (plan
allowlist, bar count, strictly increasing unique dates, date gaps,
OHLC consistency, whether fees are modelled at all); a `fail` stops
the run, a `warn` stays attached to the number.

On the bundled 180 bars, default plan, 5 bps fees:

```
fold 0: train 2026-06-02..2026-08-30 IS  -3.07% (6 trades)  | test 2026-08-31..2026-09-29 OOS -11.05% (10 trades)
fold 1: train 2026-07-02..2026-09-29 IS -10.53% (15 trades) | test 2026-09-30..2026-10-29 OOS -12.79% (10 trades)
fold 2: train 2026-08-01..2026-10-29 IS -25.09% (25 trades) | test 2026-10-30..2026-11-28 OOS  -8.77% (8 trades)
summary: 0/3 folds positive out-of-sample, median OOS -11.05%, worst OOS -12.79%
```

No fold is positive in-sample or out — the fixed levels simply do
not fit this market, in any sub-period. That is the honest answer
the tooling exists to produce: read the median and the worst fold,
not the best one. (Full output: `examples/walk-forward-sample.txt`.)

## Multiple-testing / luck check (v0.7.0) — the refit win is luck-consistent

Picking the best of N backtests is itself a test. At a 5% significance
level, 20 worthless strategies already give a 64% chance that at least
one *looks* like a winner; the 81-combo grid in
`scripts/refit_levels.py` gives **98.4%**, with 4.05 fake winners
expected. `luck-check` (module `btc_paper_trader/luck.py`, stdlib
only) reports that false-win probability, the Bonferroni per-test
threshold (`alpha / N`), and — given the winner's per-period Sharpe,
the spread of Sharpe estimates across all trials, and the observation
count — the **deflated Sharpe ratio**: the probability the observed
Sharpe beats the Sharpe the luckiest of N unskilled trials is expected
to display (Bailey & López de Prado's expected-maximum-Sharpe hurdle).

Applied to the v0.5.0 refit grid as a labelled post-hoc check (it does
not rewrite the pre-registered verdict): the selected combo's
in-sample daily Sharpe is 0.1431 against a luck hurdle of 0.1257
(grid Sharpe spread 0.0512, 90 observations), for a deflated Sharpe of
**0.565 — nowhere near the 0.95 bar**. In other words, the in-sample
"win" is consistent with selection luck over 81 trials, which is
exactly what the mechanism check already suggested (one extra trade,
0 of 19 out-of-sample trades changed). Two honest caveats: grid combos
share the same bars and are correlated (the top 5 combos are literally
identical in-sample), so the effective trial count is below 81 and the
hurdle is conservative; and the correction is only as honest as the
trial count — variations tried and quietly discarded still count.
(Full output: `examples/luck-check-sample.txt`.)

## Execution-cost stress test (v0.8.0) — costs are not the problem

A backtest that only survives at zero cost is an artefact of the cost
assumption. `stress` re-runs the same backtest (same bars, plan and
sizing) over a **pre-declared** fee × slippage grid (default
0/5/10/25 bps each) and reports **every** cell, anchored to the
cheapest cell as baseline — never to the best-looking one. Slippage is
adverse-only (`--slippage-bps` on `backtest` too): buys fill above the
signal price, sells below it, triggers unchanged, sizing measured from
the slipped entry. The scope is fixed before the run and cannot shrink
quietly: malformed grid lists (empty items, negatives, absurd values)
are rejected, not dropped.

On the sample window the verdict is blunt: **−39.00% even at zero cost,
degrading to −44.58% at 25/25 bps** (5.58 pp of cost drag over 34
trades). Costs make a losing strategy worse; they are not why it
loses. One honest wrinkle: the table is not perfectly monotonic
(5 bps slippage prints slightly worse than 10 bps at the same fee)
because position size is floored to the exchange step — a worse fill
can round to a smaller position. That is reported as-is, not smoothed.
(Full output: `examples/stress-sample.txt`.)

## Benchmark + risk-adjusted metrics (v0.9.0) — worse than doing nothing

Every `backtest` run now also scores the **no-intervention baseline
over the exact same bars**: buy-and-hold from the first close to the
last, no fees. A return alone proves nothing; the baseline is what
"the market was down" has to beat. On the sample window:

```
total return:    -39.00%
buy-and-hold:    -9.80% ($66,669.70 -> $60,134.60, final $901.98)
excess vs B&H:   -29.20 pp (does NOT beat benchmark)
sharpe/sortino:  -5.835 / -6.472 (daily, annualised sqrt(365)); calmar -0.937
expectancy:      $-11.47 per round trip; profit factor 0.14; exposure 77.8% of bars in market
```

**Reading this honestly:** the strategy did not merely lose in a down
market — it lost **29.2 percentage points more than simply holding**,
while sitting in the market 77.8% of bars. The fixed levels kept
re-entering a downtrend; buy-and-hold took the same drawdown once and
stopped. Sharpe/Sortino (daily equity returns, annualised sqrt(365)
because crypto trades daily) and Calmar (return / max drawdown) are
reported as `None`, never 0 or infinity, when the curve has no
variance or no drawdown to measure. (Full output:
`examples/benchmark-sample.txt`.)

## Design notes

- **Business-logic hygiene.** The patterns come from real disclosed
  bug-bounty reports (see `elementalsouls/Claude-BugHunter`,
  `hunt-business-logic`, `hunt-fintech-graphql`, `hunt-race-condition`,
  `hunt-idor`, `hunt-llm-ai` and `hunt-api-misconfig`):
  never trust a client-supplied amount, reject negative quantities,
  validate every price before it becomes a trade; in money-movement
  code, watch idempotency (no double-execute on retry) and decimal
  rounding. Applied here: the strategy raises on invalid prices, the
  paper account rejects impossible buys/sells, and the price feed
  rejects stale data.
- **Race conditions / TOCTOU.** `PaperAccount.buy`/`sell` are
  check-then-act (verify cash/qty, then mutate) — the same shape as the
  coupon double-redemption and faucet double-mint races in
  `hunt-race-condition`. This code is deliberately **single-threaded**;
  a live multi-threaded bot must serialize all account access behind
  one lock (or use atomic compare-and-swap), or two concurrent orders
  can both pass the cash check and overspend the account.
- **Authorization / IDOR.** From `hunt-idor` (26 disclosed reports):
  every object lookup must be scoped to its owner — `findOne({_id,
  userId: caller})`, never `findById(id)` on a client-supplied ID —
  and the check must hold for *every* verb, not just GET. Applied here
  as a design rule: this project is single-user by design, and any
  future multi-user extension (shared paper accounts, per-user plans)
  must scope account/position lookups to the authenticated owner and
  test the cross-user replay (user B replays user A's IDs) before
  shipping — an unscoped lookup is a one-line account takeover.
- **Config allowlist (mass assignment).** From `hunt-api-misconfig`:
  never let untrusted input add fields the code did not expect — a
  server that blindly applies `{"role": "admin"}` from a request body
  hands out privilege escalation, and a config loader that silently
  applies unknown keys hands out silent misconfiguration. Applied here:
  `validate_plan` accepts exactly the ten known keys (unknown keys and
  non-dict JSON are rejected loudly), `PlanStrategy` copies the
  validated plan so later mutation of the caller's dict cannot change a
  live strategy's levels, and `load_plan` fails fast on non-object JSON.
  The same pattern — allowlist first, use second — is what stops
  prototype-pollution-style merges (`dict.update(user_json)`) in
  Python code.
- **No look-ahead.** Plan A uses the *previous* bar's close; Plan B uses
  the bar's low (first touch). Entries never use a price that was not
  known at the time.
- **Stdlib only.** No third-party dependencies.

## Project layout

```
btc_paper_trader/   strategy.py  paper.py  risk.py  backtest.py  prices.py  walkforward.py  luck.py  stress.py  metrics.py
cli.py              backtest / walk-forward / luck-check / stress / quote / simulate / self-test
tests/              143 unit tests (strategy, paper account, sizing, backtest, prices, regime plans, walk-forward, luck, stress, metrics)
scripts/            regime_protocol.py (pre-registered in/out-of-sample gate test), refit_levels.py (pre-registered per-regime level fit + mechanism + multiple-testing checks)
data/btc_daily.csv  180 real Kraken daily bars (2026-06-02 → 2026-11-28)
config.example.json example plan
```

## License

MIT — see `LICENSE`.
