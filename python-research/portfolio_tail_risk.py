"""Portfolio tail risk built on QuantLab's existing return and VaR routines."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
from statistics import NormalDist
from typing import Tuple

from analyze_market_returns import historical_var_expected_shortfall, rolling_var_backtest
from portfolio import PortfolioResult, _number
from portfolio_statistics import _dated_rows, _return, realized_volatility


@dataclass(frozen=True)
class TailRisk:
    method: str
    confidence_level: float
    observations: int
    start_date: date
    end_date: date
    var_loss: float
    expected_shortfall_loss: float
    tail_observations: int | None = None


@dataclass(frozen=True)
class HistoricalBacktest:
    confidence_level: float
    window: int
    evaluation_observations: int
    breach_count: int
    observed_breach_rate: float
    expected_breach_rate: float
    breach_rate_difference: float
    breach_dates: Tuple[date, ...]
    evaluation_start: date
    evaluation_end: date


def _confidence(value):
    value = _number(value, 'confidence_level')
    tail = 1.0 - value
    if not 0 < value < 1 or not 0 < tail < 1:
        raise ValueError('confidence_level must be strictly between 0 and 1 away from numerical boundaries')
    return value


def _series(result: PortfolioResult, minimum=2):
    rows = [(item.day, item.portfolio_return) for item in result.observations]
    _dated_rows(rows, minimum)
    return tuple(day for day, _ in rows), [_return(value) for _, value in rows]


def historical_tail_risk(result: PortfolioResult, confidence_level: float = 0.95) -> TailRisk:
    """Historical VaR and threshold-conditional ES in decimal loss units."""
    confidence = _confidence(confidence_level)
    days, values = _series(result)
    estimate = historical_var_expected_shortfall(values, confidence)
    return TailRisk('historical', confidence, len(values), days[0], days[-1],
                    estimate['var_loss_percent'] / 100.0,
                    estimate['expected_shortfall_loss_percent'] / 100.0,
                    estimate['tail_observations'])


def gaussian_tail_risk(result: PortfolioResult, confidence_level: float = 0.95) -> TailRisk:
    """Gaussian VaR and ES with sample mean and sample standard deviation."""
    confidence = _confidence(confidence_level)
    days, values = _series(result)
    mean = values[0] + math.fsum(value - values[0] for value in values) / len(values)
    sigma = realized_volatility(result, periods_per_year=1).daily
    alpha = 1.0 - confidence
    z = NormalDist().inv_cdf(alpha)
    density = math.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi)
    var_loss = -(mean + sigma * z)
    es_loss = -mean + sigma * density / alpha
    if not math.isfinite(var_loss) or not math.isfinite(es_loss):
        raise ValueError('Gaussian tail risk is non-finite')
    return TailRisk('gaussian', confidence, len(values), days[0], days[-1], var_loss, es_loss)


def historical_var_backtest(result: PortfolioResult, *, window: int,
                            confidence_level: float = 0.95) -> HistoricalBacktest:
    """Score each date against a historical VaR estimated on its prior window."""
    confidence = _confidence(confidence_level)
    days, values = _series(result, minimum=3)
    if not isinstance(window, int) or isinstance(window, bool) or not 2 <= window < len(values):
        raise ValueError('window must be an integer from 2 through observations - 1')
    report = rolling_var_backtest(values, window=window, confidence_level=confidence)
    total = report['evaluation_observations']
    count = report['exception_count']
    observed, expected = count / total, 1.0 - confidence
    breach_dates = tuple(days[item['index']] for item in report['exceptions'])
    return HistoricalBacktest(confidence, window, total, count, observed, expected,
                              observed - expected, breach_dates, days[window], days[-1])
