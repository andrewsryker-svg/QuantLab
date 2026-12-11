"""Dated, long-only portfolio returns from decimal simple asset returns."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import math
from typing import Sequence, Tuple


@dataclass(frozen=True)
class AssetReturns:
    asset: str
    observations: Sequence[Tuple[date, float]]


@dataclass(frozen=True)
class Portfolio:
    weights: Sequence[Tuple[str, float]]
    rebalancing: str = "daily"


@dataclass(frozen=True)
class ExcludedDate:
    day: date
    missing_assets: Tuple[str, ...]


@dataclass(frozen=True)
class ReturnPanel:
    assets: Tuple[str, ...]
    rows: Tuple[Tuple[date, Tuple[float, ...]], ...]
    excluded_dates: Tuple[ExcludedDate, ...]
    alignment_policy: str = "intersection"


@dataclass(frozen=True)
class PortfolioObservation:
    day: date
    portfolio_return: float
    weights: Tuple[Tuple[str, float], ...]


@dataclass(frozen=True)
class PortfolioResult:
    observations: Tuple[PortfolioObservation, ...]
    rebalancing: str
    alignment_policy: str
    excluded_dates: Tuple[ExcludedDate, ...]

    @property
    def dates(self) -> Tuple[date, ...]:
        return tuple(row.day for row in self.observations)

    @property
    def returns(self) -> Tuple[float, ...]:
        return tuple(row.portfolio_return for row in self.observations)


def _number(value, label):
    if isinstance(value, bool):
        raise ValueError(f"{label} must be finite and numeric")
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError) as error:
        raise ValueError(f"{label} must be finite and numeric") from error
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite and numeric")
    return result


def _asset_name(value):
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError("asset identifiers must be nonempty strings without surrounding whitespace")
    return value


def align_returns(series: Sequence[AssetReturns], *, policy: str = "intersection") -> ReturnPanel:
    """Align on shared dates; record every excluded date and missing asset."""
    if policy != "intersection":
        raise ValueError("alignment policy must be 'intersection'")
    if not series:
        raise ValueError("at least one asset series is required")
    names, columns = [], []
    for item in series:
        name = _asset_name(item.asset)
        if name in names:
            raise ValueError(f"duplicate asset identifier: {name}")
        names.append(name)
        values = {}
        for day, value in item.observations:
            if not isinstance(day, date) or isinstance(day, datetime):
                raise ValueError(f"invalid date for {name}")
            if day in values:
                raise ValueError(f"duplicate date for {name}: {day}")
            value = _number(value, f"return for {name} on {day}")
            if value < -1.0:
                raise ValueError(f"simple return below -1 for {name} on {day}")
            values[day] = value
        if not values:
            raise ValueError(f"missing asset data: {name}")
        columns.append(values)
    all_days = set().union(*(set(column) for column in columns))
    shared_days = set.intersection(*(set(column) for column in columns))
    if not shared_days:
        raise ValueError("asset series have no common dates")
    excluded = tuple(ExcludedDate(day, tuple(names[i] for i, col in enumerate(columns) if day not in col))
                     for day in sorted(all_days - shared_days))
    rows = tuple((day, tuple(column[day] for column in columns)) for day in sorted(shared_days))
    return ReturnPanel(tuple(names), rows, excluded, policy)


def portfolio_returns(portfolio: Portfolio, series: Sequence[AssetReturns], *,
                      alignment_policy: str = "intersection") -> PortfolioResult:
    """Calculate returns using beginning-of-period weights for each shared date."""
    if portfolio.rebalancing not in ("daily", "buy_and_hold"):
        raise ValueError("rebalancing must be 'daily' or 'buy_and_hold'")
    if not portfolio.weights:
        raise ValueError("portfolio must contain at least one asset")
    names, target = [], []
    for name, raw_weight in portfolio.weights:
        name = _asset_name(name)
        if name in names:
            raise ValueError(f"duplicate asset identifier: {name}")
        weight = _number(raw_weight, f"weight for {name}")
        if weight < 0.0 or weight > 1.0:
            raise ValueError("weights must be between 0 and 1; shorts and leverage are unsupported")
        names.append(name)
        target.append(weight)
    if not math.isclose(math.fsum(target), 1.0, rel_tol=0.0, abs_tol=1e-12):
        raise ValueError("weights must sum to one")
    panel = align_returns(series, policy=alignment_policy)
    if set(names) != set(panel.assets):
        raise ValueError("portfolio assets and asset data must match exactly")
    indices = [panel.assets.index(name) for name in names]
    weights = list(target)
    result = []
    for day, row in panel.rows:
        period_returns = [row[index] for index in indices]
        if portfolio.rebalancing == "daily":
            weights = list(target)
        value = math.fsum(weight * ret for weight, ret in zip(weights, period_returns))
        if not math.isfinite(value):
            raise ValueError(f"non-finite portfolio return on {day}")
        result.append(PortfolioObservation(day, value, tuple(zip(names, weights))))
        if portfolio.rebalancing == "buy_and_hold":
            grown = [weight * (1.0 + ret) for weight, ret in zip(weights, period_returns)]
            total = math.fsum(grown)
            if not math.isfinite(total) or total <= 0:
                raise ValueError(f"buy-and-hold portfolio wealth is nonpositive or non-finite on {day}")
            weights = [amount / total for amount in grown]
    return PortfolioResult(tuple(result), portfolio.rebalancing, panel.alignment_policy, panel.excluded_dates)
