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
python cli.py self-test                              # 41 offline unit tests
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
buying dips and breakouts into a downtrend with no trend filter. Before
using this for anything beyond learning:

1. add a regime/trend filter (e.g. only take Plan A above the 50-day MA,
   only take Plan B in an uptrend), and
2. re-fit the levels per regime instead of hard-coding one set.

The backtest is reproducible: `data/btc_daily.csv` is the exact Kraken
series used, and `python cli.py backtest --fetch --days 180` re-fetches it
(the last, still-forming candle may shift the final trade by a few cents).

## Design notes

- **Business-logic hygiene.** The patterns come from real disclosed
  bug-bounty reports (see `elementalsouls/Claude-BugHunter`,
  `hunt-business-logic`): never trust a client-supplied amount, reject
  negative quantities, validate every price before it becomes a trade.
  Applied here: the strategy raises on invalid prices, the paper account
  rejects impossible buys/sells, and the price feed rejects stale data.
- **No look-ahead.** Plan A uses the *previous* bar's close; Plan B uses
  the bar's low (first touch). Entries never use a price that was not
  known at the time.
- **Stdlib only.** No third-party dependencies.

## Project layout

```
btc_paper_trader/   strategy.py  paper.py  risk.py  backtest.py  prices.py
cli.py              backtest / quote / simulate / self-test
tests/              41 unit tests (strategy, paper account, sizing, backtest, prices)
data/btc_daily.csv  180 real Kraken daily bars (2026-06-02 → 2026-11-28)
config.example.json example plan
```

## License

MIT — see `LICENSE`.
