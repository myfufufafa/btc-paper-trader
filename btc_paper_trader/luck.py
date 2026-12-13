"""Multiple-testing ("luck") checks for backtest selection.

Why this exists: picking the best of N backtests is itself a test.
At a 5% significance level, 20 worthless strategies already give a
64% chance that at least one *looks* like a winner, and the best of
81 grid combos (see ``scripts/refit_levels.py``) is expected to look
good even if every combo is noise. A Sharpe ratio quoted without the
number of trials behind it is therefore incomplete.

Method (standard formulas, re-derived here with the stdlib only —
``statistics.NormalDist`` supplies the normal CDF and its inverse):

- ``prob_at_least_one_false_win``: ``1 - (1 - alpha) ** N``.
- ``bonferroni_alpha``: per-test threshold ``alpha / N`` that keeps
  the family-wise error rate near ``alpha``.
- ``expected_max_sharpe`` (Bailey & Lopez de Prado): the Sharpe the
  luckiest of N unskilled trials is expected to display,
  ``SR0 = sr_std * [(1-g) * Phi^-1(1 - 1/N) + g * Phi^-1(1 - 1/(N*e))]``
  with ``g`` the Euler-Mascheroni constant and ``sr_std`` the standard
  deviation of the Sharpe estimates across trials.
- ``probabilistic_sharpe_ratio``: probability the true Sharpe beats a
  benchmark, corrected for skew/kurtosis of the returns.
- ``deflated_sharpe_ratio``: the PSR with the benchmark set to SR0 —
  significance *after* accounting for how many trials were run.

Limits, stated plainly:

- Trials are treated as independent. Grid combos run on the same bars
  are correlated, so the effective trial count is below N and these
  corrections are conservative (the luck hurdle is overstated, never
  understated). That is the safe direction for a selection check.
- The correction is only as honest as the trial count fed into it.
  Variations tried and quietly discarded still count; leaving them
  out makes the deflated Sharpe too optimistic.
- A deflated Sharpe near 1 does not prove an edge. It says the
  observed Sharpe is unlikely to be the lucky winner of N trials.
  It cannot see look-ahead bias, forgotten fees, or regime change —
  that is what ``walkforward.preflight`` and the out-of-sample
  protocol are for.
"""

import math
import statistics

_NORM = statistics.NormalDist()
_EULER_GAMMA = 0.5772156649015329


def _check_trials(n_trials):
    if isinstance(n_trials, bool) or not isinstance(n_trials, int):
        raise ValueError(f"n_trials must be an int, got {n_trials!r}")
    if n_trials < 1:
        raise ValueError(f"n_trials must be >= 1, got {n_trials}")
    return n_trials


def _check_alpha(alpha):
    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
        raise ValueError(f"alpha must be a number, got {alpha!r}")
    if not math.isfinite(alpha) or not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    return float(alpha)


def _check_finite(name, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number, got {value!r}")
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value}")
    return float(value)


def prob_at_least_one_false_win(n_trials, alpha=0.05):
    """P(at least one false winner among N tests) = 1 - (1-alpha)**N.

    20 backtests at alpha=0.05 -> 0.64; 81 grid combos -> 0.984.
    """
    n = _check_trials(n_trials)
    a = _check_alpha(alpha)
    return 1.0 - (1.0 - a) ** n


def expected_false_wins(n_trials, alpha=0.05):
    """Expected number of fake winners: N * alpha."""
    n = _check_trials(n_trials)
    a = _check_alpha(alpha)
    return n * a


def bonferroni_alpha(alpha, n_trials):
    """Per-test threshold alpha / N (family-wise error stays ~alpha)."""
    a = _check_alpha(alpha)
    n = _check_trials(n_trials)
    return a / n


def tests_for_false_win_prob(target_prob, alpha=0.05):
    """Trial count at which P(>=1 false win) reaches ``target_prob``."""
    target = _check_finite("target_prob", target_prob)
    if not 0.0 <= target < 1.0:
        raise ValueError(f"target_prob must be in [0, 1), got {target}")
    a = _check_alpha(alpha)
    return math.log(1.0 - target) / math.log(1.0 - a)


def expected_max_sharpe(n_trials, sr_std):
    """SR0: expected Sharpe of the luckiest of N unskilled trials.

    ``sr_std`` is the standard deviation of the per-trial Sharpe
    estimates (same period units as the Sharpe being judged).
    One trial has no selection effect, so SR0 is 0.
    """
    n = _check_trials(n_trials)
    sd = _check_finite("sr_std", sr_std)
    if sd < 0:
        raise ValueError(f"sr_std must be >= 0, got {sd}")
    if n == 1 or sd == 0.0:
        return 0.0
    g = _EULER_GAMMA
    a = _NORM.inv_cdf(1.0 - 1.0 / n)
    b = _NORM.inv_cdf(1.0 - 1.0 / (n * math.e))
    return sd * ((1.0 - g) * a + g * b)


def probabilistic_sharpe_ratio(sr, sr_benchmark, n_obs,
                               skew=0.0, kurtosis=3.0):
    """P(true Sharpe > benchmark) for a per-period Sharpe ``sr``.

    ``n_obs`` is the number of return observations behind ``sr``;
    ``kurtosis`` is the raw kurtosis (3 for a normal distribution).
    """
    sr = _check_finite("sr", sr)
    bench = _check_finite("sr_benchmark", sr_benchmark)
    if isinstance(n_obs, bool) or not isinstance(n_obs, int) or n_obs < 2:
        raise ValueError(f"n_obs must be an int >= 2, got {n_obs!r}")
    skew = _check_finite("skew", skew)
    kurtosis = _check_finite("kurtosis", kurtosis)
    var = 1.0 - skew * sr + (kurtosis - 1.0) / 4.0 * sr ** 2
    if var <= 0:
        raise ValueError(
            "invalid skew/kurtosis for this Sharpe (variance term <= 0)")
    z = (sr - bench) * math.sqrt(n_obs - 1) / math.sqrt(var)
    return _NORM.cdf(z)


def deflated_sharpe_ratio(sr, n_trials, sr_std, n_obs,
                          skew=0.0, kurtosis=3.0):
    """PSR against SR0: significance after multiple testing.

    Near 1 = the observed Sharpe is unlikely to be mere selection
    luck; near 0.5 = indistinguishable from the luckiest noise trial.
    """
    sr0 = expected_max_sharpe(n_trials, sr_std)
    return probabilistic_sharpe_ratio(sr, sr0, n_obs,
                                      skew=skew, kurtosis=kurtosis)


def sharpe_ratio(returns):
    """Per-period Sharpe of a return series (mean / sample stdev).

    A flat series (all zeros — a strategy that never traded) has
    Sharpe 0 by convention here; a constant non-zero series would
    imply infinite Sharpe and is rejected as a modelling error.
    """
    vals = [_check_finite("return", r) for r in returns]
    if len(vals) < 2:
        raise ValueError(f"need at least 2 returns, got {len(vals)}")
    sd = statistics.stdev(vals)
    if sd == 0.0:
        if statistics.fmean(vals) == 0.0:
            return 0.0
        raise ValueError(
            "returns have zero variance but non-zero mean; "
            "Sharpe would be infinite — check the equity curve")
    return statistics.fmean(vals) / sd


def equity_returns(equities):
    """Simple per-bar returns from an equity series (oldest first)."""
    vals = [_check_finite("equity", e) for e in equities]
    if len(vals) < 2:
        raise ValueError(f"need at least 2 equity points, got {len(vals)}")
    out = []
    for prev, cur in zip(vals, vals[1:]):
        if prev <= 0:
            raise ValueError(f"equity must be positive, got {prev}")
        out.append(cur / prev - 1.0)
    return out


def grid_luck_summary(trial_sharpes, best_sharpe, n_obs, alpha=0.05):
    """Luck check for a selected best-of-N result.

    ``trial_sharpes`` is every trial's per-period Sharpe (the full
    grid, not just the winner — its spread sets ``sr_std``);
    ``best_sharpe`` is the selected trial's Sharpe; ``n_obs`` the
    return observations behind each Sharpe. Returns a plain dict so
    callers can print or serialise it without this module deciding
    the verdict wording.
    """
    sharpes = [_check_finite("trial_sharpe", s) for s in trial_sharpes]
    if not sharpes:
        raise ValueError("trial_sharpes must not be empty")
    best = _check_finite("best_sharpe", best_sharpe)
    a = _check_alpha(alpha)
    n = len(sharpes)
    sr_std = statistics.stdev(sharpes) if n > 1 else 0.0
    sr0 = expected_max_sharpe(n, sr_std)
    dsr = deflated_sharpe_ratio(best, n, sr_std, n_obs)
    return {
        "trials": n,
        "alpha": a,
        "prob_at_least_one_false_win":
            prob_at_least_one_false_win(n, a),
        "expected_false_wins": expected_false_wins(n, a),
        "bonferroni_alpha": bonferroni_alpha(a, n),
        "sr_std": sr_std,
        "expected_max_sharpe": sr0,
        "best_sharpe": best,
        "deflated_sharpe_ratio": dsr,
        # Conventional 95% bar, reported as a flag — not a proof.
        "beats_luck_hurdle": dsr >= 0.95,
    }
