"""Walk-forward evaluation + pre-flight checklist for honest backtests.

Why this exists: a single full-sample backtest number is easy to fool
yourself with. The plan levels were chosen while looking at some window
of history, so that window is in-sample by construction. This module
splits history into consecutive folds — a train window followed by a
test window — and reports both, so degradation from in-sample to
out-of-sample is visible instead of hidden inside one average.

Method (documented, so the result is reproducible and its limits are
clear):

- The plan is FIXED across folds. Nothing is re-fit per fold; this is a
  consistency check of one plan across periods, not an optimiser. If
  you want fitted levels, use the pre-registered protocol in
  ``scripts/refit_levels.py`` and judge it by its out-of-sample half.
- Test windows never overlap (default step = test length), so no bar
  is counted twice in the out-of-sample aggregate. A trailing partial
  fold is dropped, never padded.
- Each fold runs the plain ``backtest`` on its train slice and its
  test slice independently (fresh account, same starting balance), so
  fold returns are comparable and no position leaks across the split.
- Short test windows are noisy: a 30-bar fold may contain zero trades.
  Read the median and the worst fold, not the best one. Cherry-picking
  the best fold is exactly the failure this module exists to prevent.

``preflight`` runs the checks that should pass before any backtest
number is believed: plan validity, enough bars, parseable strictly
increasing unique dates, date gaps, OHLC consistency, and whether
fees are modelled at all. It returns findings instead of raising, so
a caller can show every problem at once; ``fail`` means do not trust
the run, ``warn`` means the number needs its caveat attached.
"""

from datetime import date

from .backtest import backtest
from .strategy import validate_plan

_SUMMARY_KEYS = ("total_return_pct", "trades", "win_rate_pct",
                 "max_drawdown_pct")


def _parse_date(value):
    """Parse a YYYY-MM-DD date string, or return None."""
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def preflight(bars, plan, fee_bps=0.0, min_bars=30):
    """Check inputs before believing a backtest. Returns a list of
    {"check", "status", "detail"} dicts; status is pass/warn/fail."""
    findings = []

    def add(check, status, detail):
        findings.append({"check": check, "status": status,
                         "detail": detail})

    # --- plan ---------------------------------------------------------
    try:
        validate_plan(plan)
        add("plan", "pass", "plan passes the allowlist validation")
    except (ValueError, TypeError) as exc:
        add("plan", "fail", f"invalid plan: {exc}")

    # --- bar count ----------------------------------------------------
    n = len(bars) if isinstance(bars, list) else 0
    if n < 2:
        add("bar_count", "fail",
            f"only {n} bar(s); a backtest needs at least 2")
    elif n < min_bars:
        add("bar_count", "warn",
            f"{n} bars is below the {min_bars}-bar floor; results "
            "will be dominated by noise")
    else:
        add("bar_count", "pass", f"{n} bars")

    # --- dates: parseable, strictly increasing, unique ----------------
    parsed = [_parse_date(b.get("date")) if isinstance(b, dict) else None
              for b in bars] if isinstance(bars, list) else []
    bad = [i for i, d in enumerate(parsed) if d is None]
    if bad:
        add("dates", "fail",
            f"{len(bad)} bar(s) have an unparseable date "
            f"(first at index {bad[0]})")
    elif any(parsed[i] <= parsed[i - 1] for i in range(1, len(parsed))):
        add("dates", "fail",
            "dates are not strictly increasing (duplicate or "
            "out-of-order bar) — the backtest would trade on "
            "scrambled history")
    elif parsed:
        add("dates", "pass",
            f"{parsed[0].isoformat()} .. {parsed[-1].isoformat()}, "
            "strictly increasing")

    # --- date gaps ------------------------------------------------------
    if parsed and not bad:
        gaps = [(parsed[i] - parsed[i - 1]).days
                for i in range(1, len(parsed))]
        big = [g for g in gaps if g > 3]
        if big:
            add("date_gaps", "warn",
                f"{len(big)} gap(s) longer than 3 days (largest "
                f"{max(big)}d); missing bars can hide stop-outs")
        else:
            add("date_gaps", "pass", "no gap longer than 3 days")

    # --- OHLC consistency ----------------------------------------------
    inconsistent = 0
    if isinstance(bars, list):
        for bar in bars:
            try:
                ok = (0 < bar["low"] <= bar["open"] <= bar["high"]
                      and 0 < bar["low"] <= bar["close"] <= bar["high"])
            except (KeyError, TypeError):
                ok = False
            if not ok:
                inconsistent += 1
    if inconsistent:
        add("ohlc", "fail",
            f"{inconsistent} bar(s) have missing or inconsistent "
            "OHLC values")
    elif n:
        add("ohlc", "pass", "every bar has consistent OHLC values")

    # --- fees ------------------------------------------------------------
    if not isinstance(fee_bps, (int, float)) or isinstance(fee_bps, bool):
        add("fees", "fail", f"fee_bps must be a number, got {fee_bps!r}")
    elif fee_bps < 0:
        add("fees", "fail", f"fee_bps is negative ({fee_bps}); a rebate "
                            "that large is a modelling error, not alpha")
    elif fee_bps == 0:
        add("fees", "warn",
            "fees are not modelled (fee_bps=0); real fills cost "
            "spread + fees, so returns are overstated")
    else:
        add("fees", "pass", f"fees modelled at {fee_bps} bps per side")

    return findings


def _check_window(name, value):
    if (not isinstance(value, int) or isinstance(value, bool)
            or value < 2):
        raise ValueError(f"{name} must be an int >= 2, got {value!r}")


def split_folds(bars, train_bars, test_bars, step=None):
    """Split ``bars`` into (train, test) folds.

    Fold k trains on bars[k*step : k*step+train] and tests on the
    next ``test_bars`` bars. ``step`` defaults to ``test_bars`` so
    test windows tile without overlap. A trailing partial fold is
    dropped. Returns a list of (train_slice, test_slice) lists.
    """
    _check_window("train_bars", train_bars)
    _check_window("test_bars", test_bars)
    if step is None:
        step = test_bars
    _check_window("step", step)
    folds = []
    start = 0
    while start + train_bars + test_bars <= len(bars):
        train = bars[start:start + train_bars]
        test = bars[start + train_bars:start + train_bars + test_bars]
        folds.append((train, test))
        start += step
    return folds


def _summarise(result):
    return {key: result[key] for key in _SUMMARY_KEYS}


def _median(values):
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def walk_forward(bars, plan, train_bars=90, test_bars=30, step=None,
                 **backtest_kwargs):
    """Run the fixed plan over consecutive train/test folds.

    Extra keyword arguments are forwarded to ``backtest`` (starting
    balance, risk, fees, filters...). Returns per-fold in-sample and
    out-of-sample summaries plus an aggregate whose headline numbers
    are the median and worst out-of-sample fold — never the best.
    """
    folds = split_folds(bars, train_bars, test_bars, step=step)
    if not folds:
        raise ValueError(
            f"not enough bars for one fold: need "
            f"{train_bars + test_bars}, got {len(bars)}")
    fold_rows = []
    for index, (train, test) in enumerate(folds):
        in_sample = backtest(train, plan, **backtest_kwargs)
        out_sample = backtest(test, plan, **backtest_kwargs)
        fold_rows.append({
            "fold": index,
            "train_period": [train[0]["date"], train[-1]["date"]],
            "test_period": [test[0]["date"], test[-1]["date"]],
            "in_sample": _summarise(in_sample),
            "out_of_sample": _summarise(out_sample),
        })
    oos_returns = [f["out_of_sample"]["total_return_pct"]
                   for f in fold_rows]
    is_returns = [f["in_sample"]["total_return_pct"] for f in fold_rows]
    mean_is = sum(is_returns) / len(is_returns)
    mean_oos = sum(oos_returns) / len(oos_returns)
    return {
        "train_bars": train_bars,
        "test_bars": test_bars,
        "step": step if step is not None else test_bars,
        "folds": fold_rows,
        "summary": {
            "folds": len(fold_rows),
            "positive_oos_folds": sum(1 for r in oos_returns if r > 0),
            "median_oos_return_pct": round(_median(oos_returns), 2),
            "worst_oos_return_pct": round(min(oos_returns), 2),
            "mean_is_return_pct": round(mean_is, 2),
            "mean_oos_return_pct": round(mean_oos, 2),
            # Positive = out-of-sample worse than in-sample, the
            # usual signature of levels fitted to the train window.
            "degradation_pct_points": round(mean_is - mean_oos, 2),
            "total_oos_trades": sum(
                f["out_of_sample"]["trades"] for f in fold_rows),
        },
    }
