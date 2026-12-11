"""Arithmetic factor attribution of dated portfolio returns using existing OLS."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
from typing import Optional, Tuple

from factor_regression import OLSResult, ols
from portfolio import PortfolioResult, _number
from portfolio_statistics import _dated_rows, _return

FACTOR_SPECS = (
    ("MKT-RF", "market_excess"), ("SMB", "smb"), ("HML", "hml"),
    ("RMW", "rmw"), ("CMA", "cma"),
)
MODEL_COUNTS = {"CAPM": 1, "FF3": 3, "FF5": 5}


@dataclass(frozen=True)
class AttributionRecord:
    day: date
    actual_return: float
    risk_free: float
    alpha: float
    factors: Tuple[Tuple[str, float], ...]
    residual: float
    predicted_return: float
    reconciliation_error: float


@dataclass(frozen=True)
class AttributionTotals:
    actual_return: float
    risk_free: float
    alpha: float
    factors: Tuple[Tuple[str, float], ...]
    residual: float
    reconciliation_error: float


@dataclass(frozen=True)
class AttributionResult:
    model: str
    mode: str
    fit: OLSResult
    estimation_start: date
    estimation_end: date
    evaluation_start: date
    evaluation_end: date
    records: Tuple[AttributionRecord, ...]
    totals: AttributionTotals
    portfolio_dates_without_factors: Tuple[date, ...]
    factor_dates_without_portfolio: Tuple[date, ...]


def factor_attribution(portfolio: PortfolioResult, factors, *, model: str = "FF3",
                       training_fraction: Optional[float] = None,
                       evaluation_start: Optional[date] = None,
                       evaluation_end: Optional[date] = None,
                       covariance: str = "classical", hac_lags: Optional[int] = None) -> AttributionResult:
    """Attribute actual returns using full-sample or fixed-prefix factor exposures.

    In-sample fitting is retrospective. If training_fraction is provided, fit only
    the chronological prefix and attribute the later suffix. Optional inclusive
    evaluation bounds select a subset of the applicable evaluation period.
    """
    if model not in MODEL_COUNTS:
        raise ValueError("model must be CAPM, FF3, or FF5")
    specs = FACTOR_SPECS[:MODEL_COUNTS[model]]
    rows = [(item.day, item.portfolio_return) for item in portfolio.observations]
    _dated_rows(rows, 1)
    portfolio_values = {day: _return(value) for day, value in rows}
    factor_rows = tuple(factors)
    _dated_rows([(getattr(row, 'day', None), row) for row in factor_rows], 1)
    factor_values = {}
    for row in factor_rows:
        try:
            values = tuple(_number(getattr(row, field), f"factor {name}") for name, field in specs)
            risk_free = _number(row.risk_free, "risk-free return")
        except AttributeError as error:
            raise ValueError(f"factor data missing required field: {error}") from error
        factor_values[row.day] = (risk_free, values)
    common = sorted(portfolio_values.keys() & factor_values.keys())
    if not common:
        raise ValueError("portfolio and factor data have no overlapping dates")
    if training_fraction is None:
        split = len(common)
        mode = "in_sample"
        eval_days = common
    else:
        fraction = _number(training_fraction, "training_fraction")
        if not 0 < fraction < 1:
            raise ValueError("training_fraction must be strictly between 0 and 1")
        split = int(len(common) * fraction)
        if split >= len(common):
            raise ValueError("training split must leave evaluation observations")
        mode = "out_of_sample"
        eval_days = common[split:]
    if split < len(specs) + 2:
        raise ValueError("insufficient observations to estimate the selected model")
    for name, bound in (("evaluation_start", evaluation_start), ("evaluation_end", evaluation_end)):
        if bound is not None:
            _dated_rows([(bound, 0)], 1)
    if evaluation_start is not None and evaluation_end is not None and evaluation_start > evaluation_end:
        raise ValueError("evaluation_start must not be after evaluation_end")
    eval_days = [day for day in eval_days if (evaluation_start is None or day >= evaluation_start)
                 and (evaluation_end is None or day <= evaluation_end)]
    if not eval_days:
        raise ValueError("selected evaluation period has no matched observations")
    train_days = common[:split]
    x = [factor_values[day][1] for day in train_days]
    y = [portfolio_values[day] - factor_values[day][0] for day in train_days]
    fit = ols(y, x, predictor_names=tuple(name for name, _ in specs),
              covariance=covariance, hac_lags=hac_lags)
    alpha = fit.estimates[0].value
    betas = tuple(est.value for est in fit.estimates[1:])
    records = []
    for day in eval_days:
        actual = portfolio_values[day]
        rf, factor_row = factor_values[day]
        contributions = tuple((specs[i][0], betas[i] * factor_row[i]) for i in range(len(specs)))
        predicted = math.fsum([rf, alpha] + [value for _, value in contributions])
        residual = actual - predicted
        error = actual - math.fsum([rf, alpha, residual] + [value for _, value in contributions])
        if not all(math.isfinite(value) for value in (predicted, residual, error)):
            raise ValueError("attribution calculation produced non-finite values")
        scale = max(1.0, abs(actual), abs(predicted), abs(residual))
        if abs(error) > 1e-12 * scale:
            raise ArithmeticError("attribution does not reconcile")
        records.append(AttributionRecord(day, actual, rf, alpha, contributions, residual, predicted, error))
    actual_total = math.fsum(r.actual_return for r in records)
    rf_total = math.fsum(r.risk_free for r in records)
    alpha_total = math.fsum(r.alpha for r in records)
    factor_totals = tuple((name, math.fsum(r.factors[i][1] for r in records))
                          for i, (name, _) in enumerate(specs))
    residual_total = math.fsum(r.residual for r in records)
    total_error = actual_total - math.fsum([rf_total, alpha_total, residual_total]
                                         + [value for _, value in factor_totals])
    totals = AttributionTotals(actual_total, rf_total, alpha_total, factor_totals,
                               residual_total, total_error)
    return AttributionResult(model, mode, fit, train_days[0], train_days[-1], eval_days[0], eval_days[-1],
                             tuple(records), totals,
                             tuple(sorted(portfolio_values.keys() - factor_values.keys())),
                             tuple(sorted(factor_values.keys() - portfolio_values.keys())))
