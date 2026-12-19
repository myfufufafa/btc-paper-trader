"""BTC paper trader — breakout + dip-buy strategy, paper money only.

No real money, no exchange account, no API keys. The strategy runs on
public price data; every trade is simulated in a paper account.
"""

from .backtest import backtest
from .luck import (
    bonferroni_alpha,
    deflated_sharpe_ratio,
    expected_max_sharpe,
    grid_luck_summary,
    prob_at_least_one_false_win,
)
from .paper import PaperAccount
from .prices import fetch_daily_ohlc, fetch_price_checked
from .risk import qty_for_risk
from .stress import parse_bps_list, stress_grid
from .strategy import PlanStrategy
from .walkforward import preflight, split_folds, walk_forward

__all__ = [
    "PlanStrategy",
    "PaperAccount",
    "qty_for_risk",
    "backtest",
    "preflight",
    "split_folds",
    "walk_forward",
    "prob_at_least_one_false_win",
    "bonferroni_alpha",
    "expected_max_sharpe",
    "deflated_sharpe_ratio",
    "grid_luck_summary",
    "parse_bps_list",
    "stress_grid",
    "fetch_daily_ohlc",
    "fetch_price_checked",
]

__version__ = "0.8.0"
