"""Historical portfolio statistics for the portfolio module's dated data."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import math
from typing import Optional, Tuple

from portfolio import PortfolioResult, ReturnPanel, _number


@dataclass(frozen=True)
class AssetStatistics:
    assets: Tuple[str, ...]
    observations: int
    start_date: date
    end_date: date
    covariance: Tuple[Tuple[float, ...], ...]
    correlation: Tuple[Tuple[Optional[float], ...], ...]


@dataclass(frozen=True)
class Volatility:
    daily: float
    annualized: float
    periods_per_year: int
    observations: int
    start_date: date
    end_date: date
    method: str


@dataclass(frozen=True)
class RiskContributions:
    assets: Tuple[str, ...]
    weights: Tuple[float, ...]
    marginal: Tuple[Optional[float], ...]
    component: Tuple[Optional[float], ...]
    percentage: Tuple[Optional[float], ...]
    portfolio_volatility: float
    portfolio_variance: float
    reconciliation_error: Optional[float]


@dataclass(frozen=True)
class Drawdown:
    maximum_drawdown: float
    peak_date: Optional[date]
    trough_date: Optional[date]
    peak_wealth: float
    trough_wealth: float


def _dated_rows(rows, minimum):
    if len(rows) < minimum:
        raise ValueError(f"at least {minimum} observations required")
    previous = None
    for day, _ in rows:
        if not isinstance(day, date) or isinstance(day, datetime):
            raise ValueError("dates must be date values")
        if previous is not None and day <= previous:
            raise ValueError("dates must be strictly increasing and unique")
        previous = day


def _return(value):
    value = _number(value, "return")
    if value < -1:
        raise ValueError("simple return must be at least -1")
    return value


def _periods(value):
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError("periods_per_year must be a positive integer")
    return value


def asset_statistics(panel: ReturnPanel) -> AssetStatistics:
    """Sample covariance and correlation for a common-date return panel."""
    assets = panel.assets
    if not assets or any(not isinstance(a, str) or not a or a != a.strip() for a in assets) or len(set(assets)) != len(assets):
        raise ValueError("panel assets must be unique nonempty identifiers")
    _dated_rows(panel.rows, 2)
    columns = [[] for _ in assets]
    for _, row in panel.rows:
        if len(row) != len(assets):
            raise ValueError("panel row dimensions must match asset identifiers")
        for col, value in zip(columns, row):
            col.append(_return(value))
    n = len(panel.rows)
    means = [col[0] + math.fsum(value - col[0] for value in col) / n
             for col in columns]
    matrix = [[0.0] * len(assets) for _ in assets]
    for i in range(len(assets)):
        for j in range(i + 1):
            value = math.fsum((a - means[i]) * (b - means[j])
                              for a, b in zip(columns[i], columns[j])) / (n - 1)
            if not math.isfinite(value):
                raise ValueError("covariance calculation produced a non-finite value")
            matrix[i][j] = matrix[j][i] = value
    corr = []
    for i in range(len(assets)):
        row = []
        for j in range(len(assets)):
            if matrix[i][i] == 0 or matrix[j][j] == 0:
                row.append(None)
            else:
                row.append(matrix[i][j] / math.sqrt(matrix[i][i]) / math.sqrt(matrix[j][j]))
        corr.append(tuple(row))
    return AssetStatistics(tuple(assets), n, panel.rows[0][0], panel.rows[-1][0],
                           tuple(tuple(row) for row in matrix), tuple(corr))


def _volatility(variance, periods, n, start, end, method):
    if not math.isfinite(variance) or variance < 0:
        raise ValueError("portfolio variance must be finite and nonnegative")
    daily = math.sqrt(variance)
    annualized = daily * math.sqrt(_periods(periods))
    if not math.isfinite(annualized):
        raise ValueError("annualized volatility is non-finite")
    return Volatility(daily, annualized, periods, n, start, end, method)


def realized_volatility(result: PortfolioResult, periods_per_year: int = 252) -> Volatility:
    """Sample volatility of the portfolio's realized, period-specific returns."""
    rows = [(item.day, item.portfolio_return) for item in result.observations]
    _dated_rows(rows, 2)
    values = [_return(value) for _, value in rows]
    mean = values[0] + math.fsum(value - values[0] for value in values) / len(values)
    variance = math.fsum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return _volatility(variance, periods_per_year, len(rows), rows[0][0], rows[-1][0], "realized")


def covariance_volatility(stats: AssetStatistics, weights, periods_per_year: int = 252) -> Volatility:
    """Static-weight covariance volatility; named weights must match matrix order."""
    pairs = tuple(weights)
    if tuple(name for name, _ in pairs) != stats.assets:
        raise ValueError("weight identifiers and order must match covariance assets")
    values = [_number(value, "weight") for _, value in pairs]
    if any(value < 0 or value > 1 for value in values) or not math.isclose(math.fsum(values), 1, rel_tol=0, abs_tol=1e-12):
        raise ValueError("long-only weights must sum to one")
    n = len(values)
    if len(stats.covariance) != n or any(len(row) != n for row in stats.covariance):
        raise ValueError("covariance dimensions must match assets")
    terms = [values[i] * values[j] * stats.covariance[i][j] for i in range(n) for j in range(n)]
    variance = math.fsum(terms)
    tolerance = 1e-12 * math.fsum(abs(term) for term in terms)
    if variance < 0 and variance >= -tolerance:
        variance = 0.0
    return _volatility(variance, periods_per_year, stats.observations, stats.start_date, stats.end_date, "static_covariance")


def risk_contributions(stats: AssetStatistics, weights) -> RiskContributions:
    """Decompose static daily volatility; undefined entries are None at zero risk.

    Covariance must be a symmetric asset-return sample covariance. Reconciliation
    error is sum(component) minus portfolio volatility, in decimal return units.
    """
    pairs = tuple(weights)
    if not isinstance(stats.observations, int) or isinstance(stats.observations, bool) or stats.observations < 2:
        raise ValueError("at least 2 covariance observations required")
    # Reuse the existing ordering, weight, dimension and variance checks.
    volatility = covariance_volatility(stats, pairs, periods_per_year=1).daily
    n = len(stats.assets)
    matrix = stats.covariance
    for i in range(n):
        for j in range(n):
            a = _number(matrix[i][j], "covariance")
            b = _number(matrix[j][i], "covariance")
            if not math.isclose(a, b, rel_tol=1e-12, abs_tol=0.0):
                raise ValueError("asset covariance matrix must be symmetric")
    values = tuple(_number(value, "weight") for _, value in pairs)
    variance = volatility * volatility
    if volatility == 0:
        undefined = (None,) * n
        return RiskContributions(stats.assets, values, undefined, undefined, undefined,
                                 volatility, variance, None)
    products = tuple(math.fsum(matrix[i][j] * values[j] for j in range(n)) for i in range(n))
    marginal = tuple(value / volatility for value in products)
    component = tuple(values[i] * marginal[i] for i in range(n))
    percentage = tuple(value / volatility for value in component)
    if not all(math.isfinite(value) for value in marginal + component + percentage):
        raise ValueError("risk contributions are non-finite")
    error = math.fsum(component) - volatility
    scale = max(volatility, math.fsum(abs(value) for value in component))
    if abs(error) > 1e-10 * scale:
        raise ValueError("risk contributions do not reconcile to portfolio volatility")
    return RiskContributions(stats.assets, values, marginal, component, percentage,
                             volatility, variance, error)


def maximum_drawdown(rows) -> Drawdown:
    """Compound chronological (date, return) pairs from initial wealth 1."""
    rows = tuple(rows)
    _dated_rows(rows, 1)
    wealth = peak = 1.0
    peak_date = None
    worst = 0.0
    worst_peak_date = trough_date = None
    worst_peak_wealth = worst_trough_wealth = 1.0
    for day, raw_return in rows:
        value = _return(raw_return)
        wealth *= 1.0 + value
        if not math.isfinite(wealth):
            raise ValueError("compounded wealth is non-finite")
        if wealth > peak:
            peak, peak_date = wealth, day
        drawdown = wealth / peak - 1.0
        if drawdown < worst:
            worst = drawdown
            worst_peak_date, trough_date = peak_date, day
            worst_peak_wealth, worst_trough_wealth = peak, wealth
    return Drawdown(worst, worst_peak_date, trough_date, worst_peak_wealth, worst_trough_wealth)
