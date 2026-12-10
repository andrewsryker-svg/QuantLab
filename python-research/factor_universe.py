"""Cross-sectional CAPM/FF3/FF5 comparisons for the full 25-portfolio panel."""
from __future__ import annotations

import math
from typing import Dict, List, Sequence

from factor_regression import chronological_holdout, ols

FACTOR_NAMES = ("MKT-RF", "SMB", "HML", "RMW", "CMA")
SIZE_LABELS = ("Small", "2", "3", "4", "Big")
VALUE_LABELS = ("Low", "2", "3", "4", "High")


def compare_25_portfolios(
    days,
    portfolio_excess_returns: Sequence[Sequence[float]],
    factors: Sequence[Sequence[float]],
    *,
    max_factors: int,
    training_fraction: float = 0.7,
    covariance: str = "classical",
    hac_lags=None,
) -> List[dict]:
    """Return one comparable in-sample/OOS result row per portfolio and model."""
    n = len(days)
    if len(portfolio_excess_returns) != n or len(factors) != n:
        raise ValueError("days, portfolio panel, and factor rows must have equal lengths")
    if max_factors not in (3, 5):
        raise ValueError("max_factors must be 3 or 5")
    if any(len(row) != 25 for row in portfolio_excess_returns):
        raise ValueError("each portfolio row must contain 25 returns")
    if any(len(row) < max_factors for row in factors):
        raise ValueError("factor rows do not contain all requested columns")
    if any(days[i] >= days[i + 1] for i in range(n - 1)):
        raise ValueError("days must be strictly increasing")
    try:
        finite = all(math.isfinite(float(value)) for row in portfolio_excess_returns for value in row)
        finite = finite and all(math.isfinite(float(row[j])) for row in factors for j in range(max_factors))
    except (TypeError, ValueError) as error:
        raise ValueError("portfolio and factor data must be finite") from error
    if not finite:
        raise ValueError("portfolio and factor data must be finite")
    models = (("CAPM", 1), ("FF3", 3)) + ((("FF5", 5),) if max_factors == 5 else ())
    rows = []
    for portfolio_index in range(25):
        y = [float(row[portfolio_index]) for row in portfolio_excess_returns]
        x = [list(row[:max_factors]) for row in factors]
        holdout = chronological_holdout(y, x, training_fraction, max_factors, covariance, hac_lags)
        size, value = divmod(portfolio_index, 5)
        for model, factor_count in models:
            in_sample = ols(y, [row[:factor_count] for row in x],
                            predictor_names=FACTOR_NAMES[:factor_count], covariance=covariance,
                            hac_lags=hac_lags)
            test = holdout[model]
            split = test["split_index"]
            errors = [y[split + i] - prediction for i, prediction in enumerate(test["predictions"])]
            row: Dict[str, object] = {
                "portfolio_index": portfolio_index,
                "size_group": SIZE_LABELS[size],
                "book_to_market_group": VALUE_LABELS[value],
                "model": model,
                "observations": n,
                "training_observations": split,
                "test_observations": n - split,
                "training_start": days[0].isoformat(),
                "training_end": days[split - 1].isoformat(),
                "test_start": days[split].isoformat(),
                "test_end": days[-1].isoformat(),
                "in_sample_r_squared": in_sample.r_squared,
                "in_sample_adjusted_r_squared": in_sample.adjusted_r_squared,
                "in_sample_rmse": math.sqrt(in_sample.sum_squared_residuals / n),
                "out_of_sample_rmse": test["rmse"],
                "out_of_sample_mae": math.fsum(abs(error) for error in errors) / len(errors),
                "out_of_sample_r_squared_vs_training_mean": test["out_of_sample_r_squared"],
                "covariance_type": covariance,
                "hac_lags": in_sample.hac_lags,
            }
            for fit_label, fit in (("in_sample", in_sample), ("training", test["fit"])):
                for estimate in fit.estimates:
                    row["%s_%s" % (fit_label, estimate.name)] = estimate.value
                    row["%s_se_%s" % (fit_label, estimate.name)] = estimate.standard_error
                    row["%s_p_%s" % (fit_label, estimate.name)] = estimate.p_value
                    row["%s_p_underflowed_%s" % (fit_label, estimate.name)] = (
                        estimate.p_value == 0.0 and estimate.t_statistic != 0.0
                    )
            rows.append(row)
    return rows
