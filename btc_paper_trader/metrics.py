"""Benchmark + risk-adjusted metrics for a backtest result (v0.9.0).

Design note (baseline comparison): a return number alone proves
nothing — the same window must be scored for the no-intervention
baseline. Here that baseline is buy-and-hold over the exact same
bars (first close -> last close, no fees, fully invested from bar 1).
A strategy that loses less than the market still has to say so
against that number, and one that loses *more* than simply holding
cannot hide behind "the market was down". Excess return is reported
in percentage points, never rounded into a win.

Sharpe/Sortino use daily equity-curve returns annualised with
sqrt(365) (crypto trades every day). They are None — not 0, not
infinity — when the curve has no variance to measure. Calmar is
total return / max drawdown, None when drawdown is zero.
"""

import math
import statistics


def buy_and_hold(bars, starting_balance=1000.0):
    """No-intervention baseline over the same bars: hold from bar 1."""
    if len(bars) < 2:
        raise ValueError("buy_and_hold needs at least 2 bars")
    first, last = bars[0]["close"], bars[-1]["close"]
    for name, value in (("first close", first), ("last close", last),
                        ("starting_balance", starting_balance)):
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value <= 0):
            raise ValueError(f"{name} must be a positive finite number, "
                             f"got {value!r}")
    return {
        "first_close": first,
        "last_close": last,
        "return_pct": round((last / first - 1) * 100, 2),
        "final_equity": round(starting_balance * last / first, 2),
    }


def _daily_returns(equity_curve):
    equities = [point["equity"] for point in equity_curve]
    returns = []
    for prev, cur in zip(equities, equities[1:]):
        if prev <= 0 or cur <= 0:
            raise ValueError(
                f"equity curve has non-positive equity: {prev!r} -> {cur!r}")
        returns.append(cur / prev - 1)
    return returns


def performance_metrics(result, bars):
    """Risk-adjusted + per-trade metrics and the benchmark verdict."""
    for key in ("total_return_pct", "max_drawdown_pct", "round_trip_pnl",
                "equity_curve", "starting_balance"):
        if key not in result:
            raise ValueError(f"result is missing {key!r}")
    benchmark = buy_and_hold(bars, result["starting_balance"])
    excess_pp = round(result["total_return_pct"] - benchmark["return_pct"], 2)

    returns = _daily_returns(result["equity_curve"])
    sharpe = sortino = None
    if len(returns) >= 2:
        stdev = statistics.pstdev(returns)
        if stdev > 0:
            sharpe = round(statistics.fmean(returns) / stdev
                           * math.sqrt(365), 3)
        downside = [min(r, 0.0) for r in returns]
        downside_dev = math.sqrt(statistics.fmean([d * d for d in downside]))
        if downside_dev > 0:
            sortino = round(statistics.fmean(returns) / downside_dev
                            * math.sqrt(365), 3)
    max_dd = result["max_drawdown_pct"]
    calmar = (round(result["total_return_pct"] / max_dd, 3)
              if max_dd > 0 else None)

    pnls = result["round_trip_pnl"]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    gross_win, gross_loss = sum(wins), -sum(losses)
    return {
        "benchmark": benchmark,
        "excess_return_pp": excess_pp,
        "beats_benchmark": excess_pp > 0,
        "sharpe_annualised": sharpe,
        "sortino_annualised": sortino,
        "calmar": calmar,
        "expectancy_usd": round(sum(pnls) / len(pnls), 2) if pnls else None,
        "profit_factor": (round(gross_win / gross_loss, 3)
                          if gross_loss > 0 else None),
        "avg_win_usd": round(gross_win / len(wins), 2) if wins else None,
        "avg_loss_usd": round(-gross_loss / len(losses), 2) if losses else None,
        "best_trade_usd": max(pnls) if pnls else None,
        "worst_trade_usd": min(pnls) if pnls else None,
        "exposure_pct": result.get("exposure_pct"),
    }
