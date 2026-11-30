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
python cli.py self-test                              # 52 offline unit tests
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

1. try a different Plan B regime definition (distance below the MA, or
   MA slope) — the binary above/below gate failed out-of-sample, and
2. re-fit the levels per regime instead of hard-coding one set.

The backtest is reproducible: `data/btc_daily.csv` is the exact Kraken
series used, and `python cli.py backtest --fetch --days 180` re-fetches it
(the last, still-forming candle may shift the final trade by a few cents).

## Design notes

- **Business-logic hygiene.** The patterns come from real disclosed
  bug-bounty reports (see `elementalsouls/Claude-BugHunter`,
  `hunt-business-logic`, `hunt-fintech-graphql` and `hunt-race-condition`):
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
- **No look-ahead.** Plan A uses the *previous* bar's close; Plan B uses
  the bar's low (first touch). Entries never use a price that was not
  known at the time.
- **Stdlib only.** No third-party dependencies.

## Project layout

```
btc_paper_trader/   strategy.py  paper.py  risk.py  backtest.py  prices.py
cli.py              backtest / quote / simulate / self-test
tests/              52 unit tests (strategy, paper account, sizing, backtest, prices)
data/btc_daily.csv  180 real Kraken daily bars (2026-06-02 → 2026-11-28)
config.example.json example plan
```

## License

MIT — see `LICENSE`.
