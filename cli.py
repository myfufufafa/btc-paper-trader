#!/usr/bin/env python3
"""CLI for btc-paper-trader.

    python cli.py backtest --csv data/btc_daily.csv
    python cli.py backtest --fetch --days 180
    python cli.py quote
    python cli.py simulate --price 60000 --close 61214
    python cli.py self-test

Paper money only. No exchange account, no API keys, no real orders.
"""

import argparse
import csv
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from btc_paper_trader.backtest import backtest
from btc_paper_trader.metrics import performance_metrics
from btc_paper_trader.luck import (
    bonferroni_alpha,
    deflated_sharpe_ratio,
    expected_false_wins,
    expected_max_sharpe,
    prob_at_least_one_false_win,
)
from btc_paper_trader.paper import PaperAccount
from btc_paper_trader.prices import fetch_daily_ohlc, fetch_price_checked
from btc_paper_trader.risk import qty_for_risk
from btc_paper_trader.stress import parse_bps_list, stress_grid
from btc_paper_trader.strategy import PlanStrategy
from btc_paper_trader.walkforward import preflight, walk_forward

DEFAULT_PLAN = {
    "plan_a_breakout": 62550.0, "plan_a_sl": 58000.0,
    "plan_a_tp1": 68000.0, "plan_a_tp2": 72500.0,
    "plan_b_zone_low": 57700.0, "plan_b_zone_high": 58000.0,
    "plan_b_sl": 55500.0, "plan_b_tp1": 62550.0, "plan_b_tp2": 65000.0,
    "plan_b_cancel_close_below": 57740.0,
}


def load_plan(path):
    """Load a plan JSON file and validate it (allowlist, see strategy)."""
    with open(path) as f:
        plan = json.load(f)
    if not isinstance(plan, dict):
        raise ValueError(f"plan file {path} must contain a JSON object, "
                         f"got {type(plan).__name__}")
    return plan


def load_csv(path):
    bars = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            bars.append({
                "date": row["date"],
                "open": float(row["open"]), "high": float(row["high"]),
                "low": float(row["low"]), "close": float(row["close"]),
            })
    return bars


def cmd_backtest(args):
    plan = load_plan(args.plan) if args.plan else DEFAULT_PLAN
    plan_by_regime = None
    regime_ma = None
    if args.plan_up or args.plan_down:
        if not (args.plan_up and args.plan_down and args.regime_ma):
            raise ValueError("--plan-up and --plan-down require each other "
                             "and --regime-ma")
        plan_by_regime = {
            "up": load_plan(args.plan_up),
            "down": load_plan(args.plan_down),
        }
        regime_ma = args.regime_ma
    if args.fetch:
        bars = fetch_daily_ohlc(limit=args.days)
        print(f"fetched {len(bars)} daily bars from Kraken "
              f"({bars[0]['date']} .. {bars[-1]['date']})")
    else:
        bars = load_csv(args.csv)
        print(f"loaded {len(bars)} bars from {args.csv}")
    result = backtest(bars, plan, starting_balance=args.balance,
                      risk_usd=args.risk, max_notional_usd=args.max_notional,
                      fee_bps=args.fee_bps,
                      slippage_bps=args.slippage_bps,
                      trend_ma_window=args.trend_ma or None,
                      plan_b_regime_ma_window=args.plan_b_regime_ma or None,
                      plan_b_regime_mode=args.plan_b_regime_mode,
                      plan_b_regime_slope_bars=args.plan_b_regime_slope_bars,
                      plan_b_regime_distance_pct=args.plan_b_regime_distance_pct,
                      plan_by_regime=plan_by_regime,
                      regime_ma_window=regime_ma)
    print(f"period:          {bars[0]['date']} .. {bars[-1]['date']}")
    if plan_by_regime:
        print(f"regime levels:   up/down plans, regime MA-{regime_ma}")
    if args.trend_ma:
        print(f"trend filter:    Plan A only above MA-{args.trend_ma} "
              f"({result['plan_a_blocked_by_trend']} Plan A entries blocked)")
    if args.plan_b_regime_ma:
        print(f"regime filter:   Plan B mode={result['plan_b_regime_mode']} "
              f"MA-{args.plan_b_regime_ma} "
              f"({result['plan_b_blocked_by_regime']} Plan B entries blocked)")
    print(f"final equity:    ${result['final_equity']:,.2f} "
          f"(start ${args.balance:,.2f})")
    print(f"total return:    {result['total_return_pct']:+.2f}%")
    print(f"round trips:     {result['trades']} "
          f"({result['wins']} wins, {result['win_rate_pct']}% win rate)")
    print(f"max drawdown:    {result['max_drawdown_pct']:.2f}%")
    print(f"round-trip PnL:  {[f'{p:+.2f}' for p in result['round_trip_pnl']]}")
    m = performance_metrics(result, bars)
    b = m["benchmark"]
    print(f"buy-and-hold:    {b['return_pct']:+.2f}% "
          f"(${b['first_close']:,.2f} -> ${b['last_close']:,.2f}, "
          f"final ${b['final_equity']:,.2f})")
    print(f"excess vs B&H:   {m['excess_return_pp']:+.2f} pp "
          f"({'beats' if m['beats_benchmark'] else 'does NOT beat'} benchmark)")
    print(f"sharpe/sortino:  {m['sharpe_annualised']} / {m['sortino_annualised']} "
          f"(daily, annualised sqrt(365)); calmar {m['calmar']}")
    print(f"expectancy:      ${m['expectancy_usd']} per round trip; "
          f"profit factor {m['profit_factor']}; "
          f"exposure {m['exposure_pct']}% of bars in market")
    return 0


def cmd_walk_forward(args):
    plan = load_plan(args.plan) if args.plan else DEFAULT_PLAN
    if args.fetch:
        bars = fetch_daily_ohlc(limit=args.days)
        print(f"fetched {len(bars)} daily bars from Kraken "
              f"({bars[0]['date']} .. {bars[-1]['date']})")
    else:
        bars = load_csv(args.csv)
        print(f"loaded {len(bars)} bars from {args.csv}")
    findings = preflight(bars, plan, fee_bps=args.fee_bps)
    print("pre-flight:")
    for finding in findings:
        print(f"  [{finding['status']:4}] {finding['check']}: "
              f"{finding['detail']}")
    if any(f["status"] == "fail" for f in findings):
        print("pre-flight FAILED — fix the inputs before believing "
              "any number below (none computed).")
        return 1
    result = walk_forward(bars, plan, train_bars=args.train,
                          test_bars=args.test, step=args.step or None,
                          starting_balance=args.balance,
                          risk_usd=args.risk,
                          max_notional_usd=args.max_notional,
                          fee_bps=args.fee_bps,
                          trend_ma_window=args.trend_ma or None)
    print(f"\nwalk-forward: train {args.train} / test {args.test} bars, "
          f"step {result['step']}, fixed plan (nothing re-fit)")
    for fold in result["folds"]:
        is_ = fold["in_sample"]
        oos = fold["out_of_sample"]
        print(f"  fold {fold['fold']}: train "
              f"{fold['train_period'][0]}..{fold['train_period'][1]} "
              f"IS {is_['total_return_pct']:+.2f}% ({is_['trades']} trades)"
              f" | test {fold['test_period'][0]}.."
              f"{fold['test_period'][1]} OOS "
              f"{oos['total_return_pct']:+.2f}% ({oos['trades']} trades, "
              f"max DD {oos['max_drawdown_pct']:.2f}%)")
    summary = result["summary"]
    print(f"\nsummary: {summary['positive_oos_folds']}/"
          f"{summary['folds']} folds positive out-of-sample, "
          f"median OOS {summary['median_oos_return_pct']:+.2f}%, "
          f"worst OOS {summary['worst_oos_return_pct']:+.2f}%")
    print(f"mean IS {summary['mean_is_return_pct']:+.2f}% vs mean OOS "
          f"{summary['mean_oos_return_pct']:+.2f}% "
          f"(degradation {summary['degradation_pct_points']:+.2f} pp), "
          f"{summary['total_oos_trades']} OOS trades total")
    print("read the median and the worst fold, not the best one.")
    return 0


def cmd_luck_check(args):
    """How much of a best-of-N backtest could be selection luck?"""
    dsr_inputs = (args.sharpe, args.sr_std, args.obs)
    if any(v is not None for v in dsr_inputs) and not all(
            v is not None for v in dsr_inputs):
        raise ValueError("--sharpe, --sr-std and --obs go together "
                         "(all three, or none)")
    n, alpha = args.trials, args.alpha
    print(f"trials tried:    {n} (alpha {alpha})")
    print(f"P(>=1 false win): "
          f"{prob_at_least_one_false_win(n, alpha):.1%} "
          f"if every trial were worthless")
    print(f"expected fake winners: {expected_false_wins(n, alpha):.2f}")
    print(f"Bonferroni per-test alpha: {bonferroni_alpha(alpha, n):.6f}")
    if args.sharpe is not None:
        sr0 = expected_max_sharpe(n, args.sr_std)
        dsr = deflated_sharpe_ratio(args.sharpe, n, args.sr_std,
                                    args.obs)
        print(f"observed Sharpe (per period): {args.sharpe:.4f} "
              f"over {args.obs} observations")
        print(f"luck hurdle SR0 (expected max of {n} unskilled "
              f"trials, sr_std {args.sr_std}): {sr0:.4f}")
        print(f"deflated Sharpe ratio: {dsr:.3f} "
              f"({'beats' if dsr >= 0.95 else 'does NOT beat'} "
              f"the 0.95 luck hurdle)")
        print("note: correlated trials make this conservative; "
              "uncounted trials make it optimistic. Count honestly.")
    return 0


def cmd_stress(args):
    """Fee x slippage grid: how fast does the result degrade with cost?"""
    plan = load_plan(args.plan) if args.plan else DEFAULT_PLAN
    if args.fetch:
        bars = fetch_daily_ohlc(limit=args.days)
        print(f"fetched {len(bars)} daily bars from Kraken "
              f"({bars[0]['date']} .. {bars[-1]['date']})")
    else:
        bars = load_csv(args.csv)
        print(f"loaded {len(bars)} bars from {args.csv}")
    result = stress_grid(
        bars, plan,
        fees_bps=parse_bps_list(args.fees, "--fees"),
        slippages_bps=parse_bps_list(args.slippages, "--slippages"),
        starting_balance=args.balance, risk_usd=args.risk,
        max_notional_usd=args.max_notional,
        trend_ma_window=args.trend_ma or None)
    print(f"period:          {bars[0]['date']} .. {bars[-1]['date']}")
    print("grid declared up front; every cell reported "
          "(triggers unchanged, only fills/fees move):")
    print(f"{'fee bps':>8} {'slip bps':>9} {'final $':>10} "
          f"{'return':>9} {'trades':>7} {'max DD':>8}")
    for row in result["rows"]:
        print(f"{row['fee_bps']:>8g} {row['slippage_bps']:>9g} "
              f"{row['final_equity']:>10,.2f} "
              f"{row['total_return_pct']:>+8.2f}% {row['trades']:>7} "
              f"{row['max_drawdown_pct']:>7.2f}%")
    base, worst = result["baseline"], result["worst"]
    print(f"baseline (cheapest cell): {base['total_return_pct']:+.2f}% | "
          f"worst cell: {worst['total_return_pct']:+.2f}% "
          f"(fee {worst['fee_bps']:g} / slip {worst['slippage_bps']:g} bps) | "
          f"degradation {result['degradation_pct_points']:.2f} pp")
    if base["total_return_pct"] <= 0:
        print("verdict: loses even at the cheapest cost assumption — "
              "costs are not the problem, the strategy/window is.")
    elif worst["total_return_pct"] <= 0:
        print("verdict: profitable only at low cost — the edge does "
              "not survive realistic execution costs.")
    else:
        print("verdict: stays positive across the whole grid — "
              "cost-robust on this window (not proof of edge: see "
              "walk-forward + luck-check).")
    return 0


def cmd_quote(args):
    price = fetch_price_checked()
    print(f"BTC/USD (Kraken): ${price:,.2f}")
    return 0


def cmd_simulate(args):
    plan = load_plan(args.plan) if args.plan else DEFAULT_PLAN
    strat = PlanStrategy(plan)
    acct = PaperAccount(args.balance)
    price = args.price if args.price is not None else fetch_price_checked()
    sig = strat.evaluate(price, args.close)
    print(f"price ${price:,.2f} | last daily close "
          f"${args.close:,.2f}" if args.close else f"price ${price:,.2f}")
    print(f"signal: {sig['action']}")
    if sig["action"].startswith("ENTER"):
        qty = qty_for_risk(price, sig["sl"], args.risk, args.max_notional)
        print(f"paper buy {qty} BTC @ ${price:,.2f} "
              f"(SL ${sig['sl']:,.0f}, TP1 ${sig['tp1']:,.0f}, TP2 ${sig['tp2']:,.0f})")
        if qty > 0:
            acct.buy(qty, price)
            print(f"paper equity: ${acct.equity(price):,.2f}")
    return 0


def cmd_self_test(args):
    import unittest
    loader = unittest.TestLoader()
    suite = loader.discover("tests", pattern="test_*.py")
    runner = unittest.TextTestRunner(verbosity=1)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


def main():
    ap = argparse.ArgumentParser(prog="btc-paper-trader")
    ap.add_argument("--plan", default=None, help="plan JSON file")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("backtest", help="backtest the plan over daily bars")
    # default=SUPPRESS: a --plan given before the subcommand (on the main
    # parser) must survive — a plain default=None here would overwrite it.
    p.add_argument("--plan", default=argparse.SUPPRESS,
                   help="plan JSON file")
    p.add_argument("--csv", default="data/btc_daily.csv")
    p.add_argument("--fetch", action="store_true",
                   help="fetch daily bars from Kraken instead of CSV")
    p.add_argument("--days", type=int, default=180)
    p.add_argument("--balance", type=float, default=1000.0)
    p.add_argument("--risk", type=float, default=50.0)
    p.add_argument("--max-notional", type=float, default=500.0)
    p.add_argument("--fee-bps", type=float, default=0.0)
    p.add_argument("--slippage-bps", type=float, default=0.0,
                   help="adverse fill slippage in bps (buys pay up, "
                   "sells receive less; triggers unchanged)")
    p.add_argument("--trend-ma", type=int, default=0,
                   help="gate Plan A entries on the N-bar moving average "
                   "of prior closes (0 = disabled)")
    p.add_argument("--plan-b-regime-ma", type=int, default=0,
                   help="gate Plan B entries on the N-bar moving average "
                   "of prior closes (0 = disabled)")
    p.add_argument("--plan-b-regime-mode", default="binary",
                   choices=["binary", "slope", "distance"],
                   help="how the regime MA is read: binary (close above MA), "
                   "slope (MA not falling over --plan-b-regime-slope-bars bars), "
                   "distance (block only when close is more than "
                   "--plan-b-regime-distance-pct %% below MA)")
    p.add_argument("--plan-b-regime-slope-bars", type=int, default=10,
                   help="lookback for slope mode (default 10)")
    p.add_argument("--plan-b-regime-distance-pct", type=float, default=3.0,
                   help="%% below MA that counts as a deep downtrend in "
                   "distance mode (default 3.0)")
    p.add_argument("--plan-up", default=None,
                   help="plan JSON for uptrend bars (with --plan-down + "
                   "--regime-ma: regime-dependent entry levels)")
    p.add_argument("--plan-down", default=None,
                   help="plan JSON for downtrend bars (with --plan-up + "
                   "--regime-ma)")
    p.add_argument("--regime-ma", type=int, default=0,
                   help="N-bar moving average of prior closes that defines "
                   "the regime for --plan-up/--plan-down (0 = disabled)")
    p.set_defaults(func=cmd_backtest)

    p = sub.add_parser("walk-forward",
                       help="pre-flight checks + fixed-plan walk-forward "
                       "evaluation over train/test folds")
    p.add_argument("--plan", default=argparse.SUPPRESS,
                   help="plan JSON file")
    p.add_argument("--csv", default="data/btc_daily.csv")
    p.add_argument("--fetch", action="store_true",
                   help="fetch daily bars from Kraken instead of CSV")
    p.add_argument("--days", type=int, default=365)
    p.add_argument("--train", type=int, default=90,
                   help="train window in bars (default 90)")
    p.add_argument("--test", type=int, default=30,
                   help="test window in bars (default 30)")
    p.add_argument("--step", type=int, default=0,
                   help="bars to advance between folds "
                   "(0 = test length, test windows never overlap)")
    p.add_argument("--balance", type=float, default=1000.0)
    p.add_argument("--risk", type=float, default=50.0)
    p.add_argument("--max-notional", type=float, default=500.0)
    p.add_argument("--fee-bps", type=float, default=0.0)
    p.add_argument("--trend-ma", type=int, default=0,
                   help="gate Plan A entries on the N-bar moving average "
                   "of prior closes (0 = disabled)")
    p.set_defaults(func=cmd_walk_forward)

    p = sub.add_parser("luck-check",
                       help="multiple-testing check: how much of a "
                       "best-of-N backtest could be selection luck?")
    p.add_argument("--trials", type=int, required=True,
                   help="how many variations were tried in total "
                   "(including discarded ones)")
    p.add_argument("--alpha", type=float, default=0.05,
                   help="significance level per test (default 0.05)")
    p.add_argument("--sharpe", type=float, default=None,
                   help="observed per-period Sharpe of the winner "
                   "(with --sr-std and --obs: deflated Sharpe)")
    p.add_argument("--sr-std", type=float, default=None,
                   help="stdev of Sharpe estimates across all trials")
    p.add_argument("--obs", type=int, default=None,
                   help="return observations behind the Sharpe")
    p.set_defaults(func=cmd_luck_check)

    p = sub.add_parser("stress",
                       help="execution-cost stress test: same backtest "
                       "over a pre-declared fee x slippage grid")
    p.add_argument("--plan", default=argparse.SUPPRESS,
                   help="plan JSON file")
    p.add_argument("--csv", default="data/btc_daily.csv")
    p.add_argument("--fetch", action="store_true",
                   help="fetch daily bars from Kraken instead of CSV")
    p.add_argument("--days", type=int, default=180)
    p.add_argument("--fees", default="0,5,10,25",
                   help="comma list of fee bps values (default 0,5,10,25)")
    p.add_argument("--slippages", default="0,5,10,25",
                   help="comma list of slippage bps values "
                   "(default 0,5,10,25)")
    p.add_argument("--balance", type=float, default=1000.0)
    p.add_argument("--risk", type=float, default=50.0)
    p.add_argument("--max-notional", type=float, default=500.0)
    p.add_argument("--trend-ma", type=int, default=0,
                   help="gate Plan A entries on the N-bar moving average "
                   "of prior closes (0 = disabled)")
    p.set_defaults(func=cmd_stress)

    p = sub.add_parser("quote", help="print the live BTC/USD price")
    p.set_defaults(func=cmd_quote)

    p = sub.add_parser("simulate", help="evaluate one price tick (paper)")
    p.add_argument("--plan", default=argparse.SUPPRESS,
                   help="plan JSON file")
    p.add_argument("--price", type=float, default=None,
                   help="price to evaluate (default: fetch live)")
    p.add_argument("--close", type=float, default=None,
                   help="last daily close")
    p.add_argument("--balance", type=float, default=1000.0)
    p.add_argument("--risk", type=float, default=50.0)
    p.add_argument("--max-notional", type=float, default=500.0)
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("self-test", help="run the offline unit tests")
    p.set_defaults(func=cmd_self_test)

    args = ap.parse_args()
    try:
        sys.exit(args.func(args))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
