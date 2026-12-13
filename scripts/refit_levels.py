#!/usr/bin/env python3
"""Pre-registered out-of-sample protocol for regime-fitted entry levels.

Question (last item on the v0.3.0 follow-up list): do entry levels fitted
separately per regime beat one fixed set of levels?

Split (decided BEFORE looking at any result — same split as
``regime_protocol.py``):
  in-sample     bars 0..89   (2026-06-02 .. 2026-08-30)
  out-of-sample bars 90..179 (2026-08-31 .. 2026-11-28)

Regime definition (also pre-registered): a bar is "up" when the previous
close is above its 20-bar moving average of prior closes only, else
"down". MA-20 — not MA-50 — because a 50-bar warm-up would leave only
40 tradeable in-sample bars for a per-regime fit; MA-20 leaves 70, and
the up/down split there is 42/28, balanced enough to fit both sides.
Warm-up defaults to "up" (documented in ``backtest``).

Grid (coarse on purpose — 81 combos, fitted on in-sample only):
  Plan A breakout multiplier:  {0.97, 1.00, 1.03} of 62550
  Plan B zone shift:           {-3%, 0%, +3%} applied to zone low/high
                               and to the cancel-close level
  SL / TP levels stay fixed: only *entry* levels are re-fitted, so the
  question stays sharp and the degrees of freedom stay small.

Method: ONE full-sample backtest per combo (trend filter MA-50 on Plan A
kept on for every run, including the baseline, so the only difference is
the level fit). Window returns are sliced from the equity curve, exactly
as in ``regime_protocol.py`` — a fresh backtest per window would restart
at $1000 AND re-impose the MA-50 warm-up, leaving too few trades.

Selection rule (pre-registered): among combos with at least 3 round
trips entered in-sample (entry date <= 2026-08-30, counted from
``round_trip_spans``), pick the highest in-sample return.

Win criterion (also pre-registered): the fitted levels are an
improvement ONLY if they beat the baseline total return on BOTH the
in-sample and the out-of-sample window. Anything else means the fit did
not generalise — the fitted levels stay an experiment in this script and
are NOT shipped as a default. Full-sample numbers are reported for
reference only.

    python3 scripts/refit_levels.py [--csv data/btc_daily.csv]
"""
import csv
import itertools
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from btc_paper_trader.backtest import backtest
from btc_paper_trader.luck import (
    equity_returns,
    grid_luck_summary,
    sharpe_ratio,
)

BASE_PLAN = {
    "plan_a_breakout": 62550.0, "plan_a_sl": 58000.0,
    "plan_a_tp1": 68000.0, "plan_a_tp2": 72500.0,
    "plan_b_zone_low": 57700.0, "plan_b_zone_high": 58000.0,
    "plan_b_sl": 55500.0, "plan_b_tp1": 62550.0, "plan_b_tp2": 65000.0,
    "plan_b_cancel_close_below": 57740.0,
}

REGIME_MA = 20
TREND_MA = 50
SPLIT_BAR = 89  # last in-sample bar index; its date must be 2026-08-30
SPLIT_DATE = "2026-08-30"
MIN_IS_TRADES = 3

BREAKOUT_MULTS = (0.97, 1.00, 1.03)
ZONE_SHIFTS_PCT = (-3.0, 0.0, 3.0)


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


def variant_plan(breakout_mult, zone_shift_pct):
    """BASE_PLAN with entry levels re-fitted; SL/TP unchanged."""
    p = dict(BASE_PLAN)
    p["plan_a_breakout"] = BASE_PLAN["plan_a_breakout"] * breakout_mult
    factor = 1.0 + zone_shift_pct / 100.0
    for key in ("plan_b_zone_low", "plan_b_zone_high",
                "plan_b_cancel_close_below"):
        p[key] = BASE_PLAN[key] * factor
    return p


def window_returns(result):
    curve = result["equity_curve"]
    eq_split = curve[SPLIT_BAR]["equity"]
    is_ret = (eq_split - 1000.0) / 1000.0 * 100
    oos_ret = (result["final_equity"] - eq_split) / eq_split * 100
    return is_ret, oos_ret


def is_trades(result):
    return sum(1 for s in result["round_trip_spans"]
               if s["entry_date"] <= SPLIT_DATE)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/btc_daily.csv"
    if len(sys.argv) > 2 and sys.argv[1] == "--csv":
        path = sys.argv[2]
    bars = load_csv(path)
    assert len(bars) == 180, f"expected 180 bars, got {len(bars)}"
    assert bars[SPLIT_BAR]["date"] == SPLIT_DATE, (
        f"split bar date is {bars[SPLIT_BAR]['date']}, expected {SPLIT_DATE}")
    print(f"period: {bars[0]['date']} .. {bars[-1]['date']} "
          f"({len(bars)} daily bars)")
    print(f"regime MA-{REGIME_MA} (up = prev close above MA), "
          f"trend filter MA-{TREND_MA} on Plan A for every run")

    base = backtest(bars, BASE_PLAN, trend_ma_window=TREND_MA)
    base_is, base_oos = window_returns(base)
    print(f"\nbaseline (fixed levels, A{TREND_MA})")
    print(f"  in-sample:     {base_is:+.2f}%")
    print(f"  out-of-sample: {base_oos:+.2f}%")
    print(f"  full sample:   {base['total_return_pct']:+.2f}% "
          f"({base['trades']} trades, {base['wins']} wins, "
          f"DD {base['max_drawdown_pct']:.1f}%, "
          f"{is_trades(base)} entered in-sample)")

    combos = []
    for (up_b, up_z, down_b, down_z) in itertools.product(
            BREAKOUT_MULTS, ZONE_SHIFTS_PCT, BREAKOUT_MULTS, ZONE_SHIFTS_PCT):
        plans = {"up": variant_plan(up_b, up_z),
                 "down": variant_plan(down_b, down_z)}
        r = backtest(bars, BASE_PLAN, trend_ma_window=TREND_MA,
                     plan_by_regime=plans, regime_ma_window=REGIME_MA)
        is_ret, oos_ret = window_returns(r)
        # Per-period (daily) Sharpe of the in-sample equity curve,
        # starting equity included so there are 90 returns for the
        # 90 in-sample bars. Feeds the multiple-testing check below.
        is_equities = [1000.0] + [c["equity"]
                                  for c in r["equity_curve"][:SPLIT_BAR + 1]]
        combos.append({
            "up": (up_b, up_z), "down": (down_b, down_z),
            "is": is_ret, "oos": oos_ret, "full": r["total_return_pct"],
            "trades": r["trades"], "is_trades": is_trades(r),
            "is_sharpe": sharpe_ratio(equity_returns(is_equities)),
        })
    combos.sort(key=lambda c: c["is"], reverse=True)

    print("\ntop 5 by in-sample return (of 81 combos):")
    for c in combos[:5]:
        print(f"  up x{c['up'][0]:.2f}/z{c['up'][1]:+.0f}% "
              f"down x{c['down'][0]:.2f}/z{c['down'][1]:+.0f}%  "
              f"IS {c['is']:+.2f}%  OOS {c['oos']:+.2f}%  "
              f"full {c['full']:+.2f}%  "
              f"({c['trades']} trades, {c['is_trades']} in-sample)")

    eligible = [c for c in combos if c["is_trades"] >= MIN_IS_TRADES]
    if not eligible:
        print(f"\nverdict: INCONCLUSIVE — no combo entered "
              f">={MIN_IS_TRADES} trades in-sample")
        return 0
    best = eligible[0]
    print(f"\nselected (best IS return with >={MIN_IS_TRADES} in-sample "
          f"trades): up x{best['up'][0]:.2f}/z{best['up'][1]:+.0f}%  "
          f"down x{best['down'][0]:.2f}/z{best['down'][1]:+.0f}%")
    print(f"  in-sample:     {best['is']:+.2f}%  (baseline {base_is:+.2f}%)")
    print(f"  out-of-sample: {best['oos']:+.2f}%  (baseline {base_oos:+.2f}%)")
    print(f"  full sample:   {best['full']:+.2f}%  "
          f"({best['trades']} trades, {best['is_trades']} in-sample)")
    wins = best["is"] > base_is and best["oos"] > base_oos
    print("\nverdict (beats baseline on BOTH in-sample AND out-of-sample?):")
    print(f"  regime-fitted levels: "
          f"{'IMPROVEMENT' if wins else 'NO — fit did not generalise, '
          'levels stay an experiment, not a default'}")

    # Post-hoc mechanism check (added 2026-12-03, NOT part of the
    # pre-registered verdict above): an out-of-sample percentage gain
    # means little if the fitted levels changed no out-of-sample trade
    # at all — the same dollar losses divided by a larger split equity
    # also "improves" the percentage. Count OOS trades that differ.
    base_oos_spans = [s for s in base["round_trip_spans"]
                      if s["entry_date"] > SPLIT_DATE]
    best_r = backtest(bars, BASE_PLAN, trend_ma_window=TREND_MA,
                      plan_by_regime={
                          "up": variant_plan(best["up"][0], best["up"][1]),
                          "down": variant_plan(best["down"][0],
                                               best["down"][1])},
                      regime_ma_window=REGIME_MA)
    best_oos_spans = [s for s in best_r["round_trip_spans"]
                      if s["entry_date"] > SPLIT_DATE]
    changed = sum(1 for a, b in zip(base_oos_spans, best_oos_spans)
                  if a != b) + abs(len(base_oos_spans) - len(best_oos_spans))
    print(f"\nmechanism check (post-hoc, 2026-12-03): "
          f"out-of-sample trades changed: {changed} "
          f"(baseline {len(base_oos_spans)}, fitted {len(best_oos_spans)})")
    if changed == 0:
        print("  -> the OOS percentage gain is a base effect: identical "
              "OOS trades, larger split equity from the in-sample gain. "
              "Not evidence the fitted levels trade better out-of-sample.")

    # Multiple-testing check (post-hoc, 2026-12-13, NOT part of the
    # pre-registered verdict): the selected combo is the best of 81
    # in-sample trials, so ask how good the luckiest worthless combo
    # would be expected to look. Combos share the same bars and are
    # correlated, so the effective trial count is below 81 and this
    # hurdle is conservative — the safe direction for a luck check.
    luck = grid_luck_summary([c["is_sharpe"] for c in combos],
                             best["is_sharpe"], n_obs=SPLIT_BAR + 1)
    print(f"\nmultiple-testing check (post-hoc, 2026-12-13): "
          f"best of {luck['trials']} in-sample trials")
    print(f"  P(>=1 false win at alpha {luck['alpha']}): "
          f"{luck['prob_at_least_one_false_win']:.1%}; expected fake "
          f"winners {luck['expected_false_wins']:.2f}; Bonferroni "
          f"per-test alpha {luck['bonferroni_alpha']:.6f}")
    print(f"  selected combo daily Sharpe {luck['best_sharpe']:.4f} "
          f"vs luck hurdle SR0 {luck['expected_max_sharpe']:.4f} "
          f"(sr_std across grid {luck['sr_std']:.4f})")
    print(f"  deflated Sharpe ratio: "
          f"{luck['deflated_sharpe_ratio']:.3f} "
          f"({'beats' if luck['beats_luck_hurdle'] else 'does NOT beat'}"
          f" the 0.95 hurdle) — the in-sample win is "
          f"{'unlikely to be' if luck['beats_luck_hurdle'] else 'consistent with'}"
          f" selection luck over 81 correlated trials")
    return 0


if __name__ == "__main__":
    sys.exit(main())
