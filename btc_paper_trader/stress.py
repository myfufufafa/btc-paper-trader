"""Execution-cost stress test: fee x slippage grid, declared up front.

A backtest that only survives at zero cost is not a result, it is an
artefact of the cost assumption. This module re-runs the *same* backtest
(same bars, same plan, same sizing rules) over a pre-declared grid of
fee and slippage assumptions and reports every cell — the point is the
degradation across the grid, not the best cell. Picking the cheapest
cell after seeing the table would be the same selection bias the
luck-check module exists to catch, so the grid is an input, every cell
is returned, and the summary is anchored to the lowest-cost corner
(the baseline), never to the maximum.

Slippage here is adverse-only (see ``backtest``): buys fill above the
signal price, sells fill below it. Triggers (SL/TP levels, entry
signals) are unchanged, so the trade count is identical in every cell;
only fill prices and fees move.
"""

import math

from .backtest import backtest

DEFAULT_FEES_BPS = (0.0, 5.0, 10.0, 25.0)
DEFAULT_SLIPPAGES_BPS = (0.0, 5.0, 10.0, 25.0)
MAX_BPS = 1000.0  # 10% per fill: beyond this it is not a cost model


def _check_bps(value, name):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or not 0 <= value <= MAX_BPS):
        raise ValueError(
            f"{name} must be a finite number in [0, {MAX_BPS:g}] bps, "
            f"got {value!r}")
    return float(value)


def parse_bps_list(text, name="bps list"):
    """Parse ``"0,5,10"`` into a sorted, de-duplicated tuple of floats.

    Fail-closed: empty text, empty items, non-numbers, negatives and
    absurd values are errors, not silently dropped — a typo in the grid
    must not quietly shrink the stress test.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"{name} must be a non-empty comma list, "
                         f"got {text!r}")
    values = []
    for item in text.split(","):
        item = item.strip()
        if not item:
            raise ValueError(f"{name} has an empty item: {text!r}")
        try:
            value = float(item)
        except ValueError:
            raise ValueError(
                f"{name} item is not a number: {item!r}") from None
        values.append(_check_bps(value, name))
    return tuple(sorted(set(values)))


def _check_grid(values, name):
    if isinstance(values, (str, bytes)) or not values:
        raise ValueError(f"{name} must be a non-empty sequence of bps "
                         f"values, got {values!r}")
    checked = [_check_bps(v, name) for v in values]
    return tuple(sorted(set(checked)))


def stress_grid(bars, plan, fees_bps=DEFAULT_FEES_BPS,
                slippages_bps=DEFAULT_SLIPPAGES_BPS, **backtest_kwargs):
    """Run ``backtest`` over every (fee, slippage) cell of the grid.

    Extra keyword arguments are forwarded to ``backtest`` unchanged
    (starting balance, risk, trend filter, ...); ``fee_bps`` and
    ``slippage_bps`` themselves are owned by the grid and rejected if
    passed twice. Returns ``{"rows": [...], "baseline": row,
    "worst": row, "degradation_pct_points": float}`` where each row is
    ``{fee_bps, slippage_bps, final_equity, total_return_pct, trades,
    max_drawdown_pct}``. Rows are ordered fee-major, then slippage, so
    the table reads cheapest-first. ``degradation_pct_points`` is the
    baseline return minus the worst cell's return.
    """
    for owned in ("fee_bps", "slippage_bps"):
        if owned in backtest_kwargs:
            raise ValueError(
                f"{owned} is set by the stress grid, do not pass it "
                f"separately")
    fees = _check_grid(fees_bps, "fees_bps")
    slippages = _check_grid(slippages_bps, "slippages_bps")
    rows = []
    for fee in fees:
        for slippage in slippages:
            result = backtest(bars, plan, fee_bps=fee,
                              slippage_bps=slippage, **backtest_kwargs)
            rows.append({
                "fee_bps": fee,
                "slippage_bps": slippage,
                "final_equity": result["final_equity"],
                "total_return_pct": result["total_return_pct"],
                "trades": result["trades"],
                "max_drawdown_pct": result["max_drawdown_pct"],
            })
    baseline = rows[0]  # lowest fee, lowest slippage (both sorted)
    worst = min(rows, key=lambda r: r["total_return_pct"])
    return {
        "rows": rows,
        "baseline": baseline,
        "worst": worst,
        "degradation_pct_points": round(
            baseline["total_return_pct"] - worst["total_return_pct"], 2),
    }
