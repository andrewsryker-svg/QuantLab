"""Dependency-free OLS and daily Fama/French factor-model utilities.

Classical standard errors and finite-sample t tests assume a full-rank design
and independent, homoskedastic, normally distributed errors. Bartlett/Newey-West
HAC errors allow weak serial dependence and heteroskedasticity asymptotically,
but do not fix structural changes or model misspecification.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
from pathlib import Path
from statistics import mean, stdev
import zipfile
from typing import Dict, List, Optional, Sequence, Tuple


class RankDeficientError(ValueError):
    """Raised when regressors are linearly dependent to working precision."""


@dataclass(frozen=True)
class Estimate:
    name: str
    value: float
    standard_error: float
    t_statistic: float
    p_value: float


@dataclass(frozen=True)
class OLSResult:
    """OLS output; covariance_matrix follows the ordering in ``estimates``.

    The matrix is the estimated covariance of the coefficient vector. Its
    diagonal entries are the squared coefficient standard errors.
    """

    estimates: Tuple[Estimate, ...]
    fitted_values: Tuple[float, ...]
    residuals: Tuple[float, ...]
    r_squared: float
    adjusted_r_squared: float
    observations: int
    residual_degrees_of_freedom: int
    residual_standard_error: float
    sum_squared_residuals: float
    covariance_type: str = "classical"
    hac_lags: Optional[int] = None
    hac_small_sample_correction: bool = False
    inference_reference: str = "Student-t"
    covariance_matrix: Tuple[Tuple[float, ...], ...] = ()


def _beta_fraction(a: float, b: float, x: float) -> float:
    """Lentz continued fraction for the incomplete beta function."""
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    tiny = 1e-300
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    result = d
    for m in range(1, 1001):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        result *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        result *= delta
        if abs(delta - 1.0) <= 3e-14:
            return result
    raise ArithmeticError("incomplete beta continued fraction did not converge")


def _regularized_beta(x: float, a: float, b: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log1p(-x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _beta_fraction(a, b, x) / a
    return 1.0 - front * _beta_fraction(b, a, 1.0 - x) / b


def _two_sided_t_p_value(t_value: float, degrees_freedom: int) -> float:
    if math.isinf(t_value):
        return 0.0
    x = degrees_freedom / (degrees_freedom + t_value * t_value)
    return _regularized_beta(x, degrees_freedom / 2.0, 0.5)


def _two_sided_normal_p_value(z_value: float) -> float:
    if math.isinf(z_value):
        return 0.0
    return math.erfc(abs(z_value) / math.sqrt(2.0))


def automatic_hac_lags(observations: int) -> int:
    """Newey-West (1994) rule-of-thumb bandwidth, capped at n-1."""
    if not isinstance(observations, int) or isinstance(observations, bool) or observations < 2:
        raise ValueError("observations must be at least two for HAC lag selection")
    return min(observations - 1, int(math.floor(4.0 * (observations / 100.0) ** (2.0 / 9.0))))


def ols(
    y: Sequence[float],
    predictors: Sequence[Sequence[float]],
    *,
    predictor_names: Optional[Sequence[str]] = None,
    include_intercept: bool = True,
    covariance: str = "classical",
    hac_lags: Optional[int] = None,
    hac_small_sample_correction: bool = True,
) -> OLSResult:
    """Fit OLS by column-pivoted Householder QR (no normal equations).

    ``predictors`` is row-major: one sequence of explanatory-variable values
    per observation. The intercept is included by default. Rank-deficient,
    non-finite, dimensionally invalid, and underdetermined inputs are rejected.
    ``covariance="classical"`` preserves homoskedastic OLS inference. Use
    ``covariance="hac"`` for Bartlett/Newey-West HAC inference; omitted lags
    use :func:`automatic_hac_lags`. HAC p-values use the asymptotic normal
    reference rather than the classical finite-sample Student-t reference.
    """
    n = len(y)
    if n == 0:
        raise ValueError("y must contain observations")
    if len(predictors) != n:
        raise ValueError("predictors must have one row per y observation")
    q = len(predictors[0]) if predictors else 0
    if any(len(row) != q for row in predictors):
        raise ValueError("predictors rows must have equal lengths")
    if predictor_names is None:
        predictor_names = tuple("x%d" % (i + 1) for i in range(q))
    if len(predictor_names) != q or len(set(predictor_names)) != q:
        raise ValueError("predictor_names must uniquely name each predictor")
    names = (["intercept"] if include_intercept else []) + list(predictor_names)
    p = len(names)
    if p == 0:
        raise ValueError("at least one design column is required")
    if n <= p:
        raise ValueError("need more observations than fitted coefficients")
    if covariance not in ("classical", "hac"):
        raise ValueError("covariance must be 'classical' or 'hac'")
    if covariance == "classical" and hac_lags is not None:
        raise ValueError("hac_lags requires covariance='hac'")
    if not isinstance(hac_small_sample_correction, bool):
        raise ValueError("hac_small_sample_correction must be a boolean")
    selected_hac_lags = None
    if covariance == "hac":
        selected_hac_lags = automatic_hac_lags(n) if hac_lags is None else hac_lags
        if (not isinstance(selected_hac_lags, int) or isinstance(selected_hac_lags, bool)
                or selected_hac_lags < 0 or selected_hac_lags >= n):
            raise ValueError("hac_lags must be an integer from 0 through observations - 1")
    values = list(y) + [v for row in predictors for v in row]
    if not all(math.isfinite(float(v)) for v in values):
        raise ValueError("y and predictors must contain only finite values")

    design = [[1.0] if include_intercept else [] for _ in range(n)]
    for i, row in enumerate(predictors):
        design[i].extend(float(value) for value in row)
    a = [row[:] for row in design]
    qty = [float(value) for value in y]
    permutation = list(range(p))
    initial_norm = max((math.hypot(*(a[i][j] for i in range(n))) for j in range(p)), default=0.0)
    tolerance = math.ulp(1.0) * max(n, p) * initial_norm

    for k in range(p):
        pivot = max(range(k, p), key=lambda j: math.hypot(*(a[i][j] for i in range(k, n))))
        pivot_norm = math.hypot(*(a[i][pivot] for i in range(k, n)))
        if pivot_norm <= tolerance:
            raise RankDeficientError("design matrix is rank deficient")
        if pivot != k:
            for row in a:
                row[k], row[pivot] = row[pivot], row[k]
            permutation[k], permutation[pivot] = permutation[pivot], permutation[k]
        x0 = a[k][k]
        alpha = -math.copysign(pivot_norm, x0)
        vector = [a[i][k] for i in range(k, n)]
        vector[0] -= alpha
        denominator = math.fsum(v * v for v in vector)
        if denominator == 0.0:
            raise RankDeficientError("design matrix is rank deficient")
        scale = 2.0 / denominator
        for j in range(k, p):
            dot = scale * math.fsum(vector[r] * a[k + r][j] for r in range(len(vector)))
            for r, v in enumerate(vector):
                a[k + r][j] -= dot * v
        dot_y = scale * math.fsum(vector[r] * qty[k + r] for r in range(len(vector)))
        for r, v in enumerate(vector):
            qty[k + r] -= dot_y * v
        a[k][k] = alpha
        for i in range(k + 1, n):
            a[i][k] = 0.0

    pivoted = [0.0] * p
    for i in range(p - 1, -1, -1):
        pivoted[i] = (qty[i] - math.fsum(a[i][j] * pivoted[j] for j in range(i + 1, p))) / a[i][i]
    beta = [0.0] * p
    for i, original in enumerate(permutation):
        beta[original] = pivoted[i]

    fitted = [math.fsum(design[i][j] * beta[j] for j in range(p)) for i in range(n)]
    residuals = [float(y[i]) - fitted[i] for i in range(n)]
    sse = math.fsum(r * r for r in residuals)
    dof = n - p
    sigma2 = sse / dof

    # R^-1's rows provide the diagonal of (X'X)^-1 as row-wise squared norms.
    inverse_r = [[0.0] * p for _ in range(p)]
    for col in range(p):
        for i in range(p - 1, -1, -1):
            rhs = 1.0 if i == col else 0.0
            rhs -= math.fsum(a[i][j] * inverse_r[j][col] for j in range(i + 1, p))
            inverse_r[i][col] = rhs / a[i][i]
    bread_pivoted = [[math.fsum(inverse_r[i][k] * inverse_r[j][k] for k in range(p))
                      for j in range(p)] for i in range(p)]
    bread = [[0.0] * p for _ in range(p)]
    for i, original_i in enumerate(permutation):
        for j, original_j in enumerate(permutation):
            bread[original_i][original_j] = bread_pivoted[i][j]

    if covariance == "classical":
        covariance_matrix = [[sigma2 * bread[i][j] for j in range(p)] for i in range(p)]
        inference_reference = "Student-t"
    else:
        # Newey-West meat: lag-zero score covariance plus Bartlett-weighted
        # symmetric lagged score cross-products, in chronological row order.
        scores = [[design[t][j] * residuals[t] for j in range(p)] for t in range(n)]
        meat = [[math.fsum(scores[t][i] * scores[t][j] for t in range(n))
                 for j in range(p)] for i in range(p)]
        for lag in range(1, selected_hac_lags + 1):
            weight = 1.0 - lag / float(selected_hac_lags + 1)
            for t in range(lag, n):
                for i in range(p):
                    for j in range(p):
                        cross = weight * scores[t][i] * scores[t - lag][j]
                        meat[i][j] += cross
                        meat[j][i] += cross
        correction = n / float(dof) if hac_small_sample_correction else 1.0
        covariance_matrix = [[
            correction * math.fsum(bread[i][a] * meat[a][b] * bread[b][j]
                                   for a in range(p) for b in range(p))
            for j in range(p)] for i in range(p)]
        inference_reference = "asymptotic normal"
    se = [math.sqrt(max(0.0, covariance_matrix[i][i])) for i in range(p)]
    estimates = []
    for name, value, standard_error in zip(names, beta, se):
        t_value = value / standard_error if standard_error > 0.0 else (math.copysign(math.inf, value) if value else 0.0)
        p_value = (_two_sided_t_p_value(t_value, dof) if covariance == "classical"
                   else _two_sided_normal_p_value(t_value))
        estimates.append(Estimate(name, value, standard_error, t_value, p_value))

    center = math.fsum(float(value) for value in y) / n if include_intercept else 0.0
    tss = math.fsum((float(value) - center) ** 2 for value in y)
    if tss == 0.0:
        r_squared = 1.0 if sse <= tolerance * tolerance else 0.0
    else:
        r_squared = 1.0 - sse / tss
    adjusted = 1.0 - (1.0 - r_squared) * ((n - 1) if include_intercept else n) / dof
    return OLSResult(tuple(estimates), tuple(fitted), tuple(residuals), r_squared, adjusted,
                     n, dof, math.sqrt(sigma2), sse, covariance, selected_hac_lags,
                     hac_small_sample_correction if covariance == "hac" else False,
                     inference_reference,
                     tuple(tuple(value for value in row) for row in covariance_matrix))


@dataclass(frozen=True)
class DailyFactorObservation:
    day: date
    market_excess: float
    smb: float
    hml: float
    rmw: float
    cma: float
    risk_free: float


FIVE_FACTOR_COLUMNS = ("Mkt-RF", "SMB", "HML", "RMW", "CMA", "RF")


def parse_daily_five_factor_archive(path: Path) -> Tuple[List[DailyFactorObservation], str]:
    """Parse the official daily FF5 archive; percent units become decimals."""
    with zipfile.ZipFile(path) as archive:
        members = [name for name in archive.namelist() if name.endswith(".txt")]
        if len(members) != 1:
            raise ValueError("Expected one text file in five-factor archive")
        lines = archive.read(members[0]).decode("utf-8-sig").splitlines()
    header_index = next((i for i, line in enumerate(lines) if line.split() == list(FIVE_FACTOR_COLUMNS)), None)
    if header_index is None:
        raise ValueError("Could not find daily FF5 columns %r" % (FIVE_FACTOR_COLUMNS,))
    result: List[DailyFactorObservation] = []
    previous = None
    for line_number, line in enumerate(lines[header_index + 1:], header_index + 2):
        fields = line.split()
        if not fields:
            if result:
                break
            continue
        if len(fields) != 7 or len(fields[0]) != 8 or not fields[0].isdigit():
            if result:
                break
            raise ValueError("Malformed daily FF5 row at line %d" % line_number)
        try:
            day = date(int(fields[0][:4]), int(fields[0][4:6]), int(fields[0][6:8]))
            raw = [float(v) for v in fields[1:]]
        except ValueError as error:
            raise ValueError("Invalid daily FF5 row at line %d" % line_number) from error
        if not all(math.isfinite(v) for v in raw) or any(v <= -99.0 for v in raw):
            raise ValueError("Non-finite or missing FF5 value at line %d" % line_number)
        if previous is not None and day <= previous:
            raise ValueError("FF5 dates are not strictly increasing at line %d" % line_number)
        v = [x / 100.0 for x in raw]
        result.append(DailyFactorObservation(day, *v))
        previous = day
    if len(result) < 2:
        raise ValueError("Five-factor archive must contain at least two daily rows")
    return result, members[0]


def align_portfolio_returns(portfolio_rows, factor_rows) -> Tuple[List[date], List[float], List[List[float]]]:
    """Return one excess-return series (portfolio 24 by default) and factors."""
    days, returns, x = align_portfolio_panel(portfolio_rows, factor_rows)
    return days, [row[24] for row in returns], x


def align_portfolio_panel(portfolio_rows, factor_rows) -> Tuple[List[date], List[List[float]], List[List[float]]]:
    """Inner-join chronologically dated 25-portfolio rows to factors.

    Dates absent from either input are omitted (no imputation). A matched row
    with malformed or non-finite values is rejected. Portfolio returns are
    converted to excess returns by subtracting the matched date's RF.
    """
    factor_values_by_day: Dict[date, List[float]] = {}
    previous_factor_day = None
    for factor in factor_rows:
        day = getattr(factor, "day", None)
        if not isinstance(day, date):
            raise ValueError("factor rows must have a date-valued day field")
        if previous_factor_day is not None and day <= previous_factor_day:
            raise ValueError("factor dates must be strictly increasing and unique")
        try:
            factor_values = [
                float(factor.market_excess), float(factor.smb), float(factor.hml),
                float(getattr(factor, "rmw", 0.0)), float(getattr(factor, "cma", 0.0)),
                float(factor.risk_free),
            ]
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError("factor rows must contain numeric factor and risk-free values") from error
        if not all(math.isfinite(value) for value in factor_values):
            raise ValueError("factor rows must contain finite values")
        factor_values_by_day[day] = factor_values
        previous_factor_day = day

    aligned_days, returns, x = [], [], []
    previous_portfolio_day = None
    for day, portfolios in portfolio_rows:
        if not isinstance(day, date):
            raise ValueError("portfolio rows must have date-valued dates")
        if previous_portfolio_day is not None and day <= previous_portfolio_day:
            raise ValueError("portfolio dates must be strictly increasing and unique")
        previous_portfolio_day = day
        try:
            portfolio_values = [float(value) for value in portfolios]
        except (TypeError, ValueError) as error:
            raise ValueError("portfolio rows must contain numeric returns") from error
        if len(portfolio_values) != 25 or not all(math.isfinite(value) for value in portfolio_values):
            raise ValueError("portfolio rows must contain 25 finite returns")
        factor_values = factor_values_by_day.get(day)
        if factor_values is None:
            continue
        aligned_days.append(day)
        risk_free = factor_values[5]
        returns.append([value - risk_free for value in portfolio_values])
        x.append(factor_values[:5])
    if len(aligned_days) < 3:
        raise ValueError("fewer than three dates overlap between portfolios and factors")
    return aligned_days, returns, x


def chronological_holdout(y: Sequence[float], x: Sequence[Sequence[float]], training_fraction: float = 0.7,
                          max_factors: int = 5, covariance: str = "classical",
                          hac_lags: Optional[int] = None) -> dict:
    """Fit only the chronological prefix and score the remaining observations."""
    if len(y) != len(x) or not 0.0 < training_fraction < 1.0:
        raise ValueError("y/x lengths must match and training_fraction must be in (0, 1)")
    if max_factors not in (3, 5):
        raise ValueError("max_factors must be 3 or 5")
    if any(len(row) < max_factors for row in x):
        raise ValueError("each x row must contain all selected factor columns")
    try:
        finite = all(math.isfinite(float(value)) for value in y) and all(
            math.isfinite(float(row[j])) for row in x for j in range(max_factors)
        )
    except (TypeError, ValueError) as error:
        raise ValueError("y and x must contain only finite values") from error
    if not finite:
        raise ValueError("y and x must contain only finite values")
    split = int(len(y) * training_fraction)
    if split < max_factors + 2 or len(y) - split < 1:
        raise ValueError("split must leave enough training rows for the largest model and one test row")
    names = ("MKT-RF", "SMB", "HML", "RMW", "CMA")
    train_y, train_x = y[:split], x[:split]
    results = {}
    models = (("CAPM", 1), ("FF3", 3)) + ((("FF5", 5),) if max_factors == 5 else ())
    for model, columns in models:
        fit = ols(train_y, [row[:columns] for row in train_x], predictor_names=names[:columns],
                  covariance=covariance, hac_lags=hac_lags)
        predictions = [fit.estimates[0].value + math.fsum(fit.estimates[j + 1].value * x[i][j] for j in range(columns)) for i in range(split, len(y))]
        errors = [float(y[i]) - prediction for i, prediction in zip(range(split, len(y)), predictions)]
        train_mean = math.fsum(float(v) for v in train_y) / split
        baseline_sse = math.fsum((float(y[i]) - train_mean) ** 2 for i in range(split, len(y)))
        sse = math.fsum(error * error for error in errors)
        results[model] = {"fit": fit, "split_index": split, "predictions": predictions,
                          "rmse": math.sqrt(sse / len(errors)),
                          "out_of_sample_r_squared": 1.0 - sse / baseline_sse if baseline_sse else None}
    return results


def rolling_window_analysis(
    days: Sequence[date],
    y: Sequence[float],
    x: Sequence[Sequence[float]],
    *,
    window: int,
    predictor_names: Sequence[str],
    step: int = 1,
    covariance: str = "classical",
    hac_lags: Optional[int] = None,
) -> dict:
    """Estimate trailing factor models and score each following observation.

    Input rows must already be date-aligned and contain portfolio excess returns
    in ``y``. For forecast index ``t``, each OLS fit uses rows ``[t-window, t)``;
    date ``t`` is excluded. ``step`` spaces forecast/evaluation dates and never
    thins the observations inside an estimation window. The window must leave at
    least one residual degree of freedom and one later observation to score.
    """
    n = len(y)
    if len(days) != n or len(x) != n:
        raise ValueError("days, y, and x must have the same number of rows")
    if not predictor_names or len(set(predictor_names)) != len(predictor_names):
        raise ValueError("predictor_names must be non-empty and unique")
    if not isinstance(window, int) or isinstance(window, bool):
        raise ValueError("window must be an integer number of observations")
    minimum_window = len(predictor_names) + 2  # intercept, factors, and >=1 residual df
    if window < minimum_window or window >= n:
        raise ValueError(
            "window must be at least %d and shorter than the %d-row sample"
            % (minimum_window, n)
        )
    if not isinstance(step, int) or isinstance(step, bool) or step < 1:
        raise ValueError("step must be a positive integer")
    if covariance not in ("classical", "hac"):
        raise ValueError("covariance must be 'classical' or 'hac'")
    if covariance == "classical" and hac_lags is not None:
        raise ValueError("hac_lags requires covariance='hac'")
    if covariance == "hac" and hac_lags is not None:
        if not isinstance(hac_lags, int) or isinstance(hac_lags, bool):
            raise ValueError("hac_lags must be an integer")
        if hac_lags < 0 or hac_lags >= window:
            raise ValueError("hac_lags must be from 0 through window_observations - 1")
    if any(not isinstance(day, date) for day in days):
        raise ValueError("days must contain date values")
    if any(days[i] >= days[i + 1] for i in range(n - 1)):
        raise ValueError("days must be strictly increasing and unique")
    if any(len(row) < len(predictor_names) for row in x):
        raise ValueError("each x row must contain every named predictor")
    try:
        finite = all(math.isfinite(float(value)) for value in y) and all(
            math.isfinite(float(row[j])) for row in x for j in range(len(predictor_names))
        )
    except (TypeError, ValueError) as error:
        raise ValueError("y and x must contain only finite values") from error
    if not finite:
        raise ValueError("y and x must contain only finite values")

    records = []
    squared_errors = []
    absolute_errors = []
    baseline_squared_errors = []
    for forecast_index in range(window, n, step):
        start = forecast_index - window
        fit = ols(y[start:forecast_index],
                  [row[:len(predictor_names)] for row in x[start:forecast_index]],
                  predictor_names=predictor_names, covariance=covariance, hac_lags=hac_lags)
        prediction = fit.estimates[0].value + math.fsum(
            fit.estimates[j + 1].value * x[forecast_index][j]
            for j in range(len(predictor_names))
        )
        error = float(y[forecast_index]) - prediction
        train_mean = math.fsum(float(value) for value in y[start:forecast_index]) / window
        squared_errors.append(error * error)
        absolute_errors.append(abs(error))
        baseline_squared_errors.append((float(y[forecast_index]) - train_mean) ** 2)
        records.append({
            "training_start": days[start],
            "training_end": days[forecast_index - 1],
            "window_start": days[start],
            "window_end": days[forecast_index - 1],
            "observations": fit.observations,
            "forecast_date": days[forecast_index],
            "actual": float(y[forecast_index]),
            "prediction": prediction,
            "residual": error,
            "estimates": fit.estimates,
            "r_squared": fit.r_squared,
            "adjusted_r_squared": fit.adjusted_r_squared,
            "covariance_type": fit.covariance_type,
            "hac_lags": fit.hac_lags,
        })
    if not records:
        raise ValueError("window and step leave no rolling forecast dates")

    names = [estimate.name for estimate in records[0]["estimates"]]
    stability = {}
    for coefficient_index, name in enumerate(names):
        values = [record["estimates"][coefficient_index].value for record in records]
        signs = [1 if value > 0 else -1 if value < 0 else 0 for value in values]
        nonzero_signs = [sign for sign in signs if sign]
        stability[name] = {
            "mean": mean(values),
            "sample_standard_deviation": stdev(values) if len(values) > 1 else 0.0,
            "minimum": min(values),
            "maximum": max(values),
            "first_estimate": values[0],
            "last_estimate": values[-1],
            "net_change": values[-1] - values[0],
            "range": max(values) - min(values),
            "sign_changes": sum(left != right for left, right in zip(nonzero_signs, nonzero_signs[1:])),
            "nonzero_sign_observations": len(nonzero_signs),
        }
    total_sse = math.fsum(squared_errors)
    total_baseline_sse = math.fsum(baseline_squared_errors)
    return {
        "window_observations": window,
        "step_observations": step,
        "forecast_count": len(records),
        "covariance_type": covariance,
        "hac_lags": records[0]["hac_lags"],
        "out_of_sample_rmse": math.sqrt(total_sse / len(records)),
        "out_of_sample_mae": math.fsum(absolute_errors) / len(records),
        "out_of_sample_r_squared_vs_rolling_training_mean": (
            1.0 - total_sse / total_baseline_sse if total_baseline_sse else None
        ),
        "coefficient_stability": stability,
        "records": records,
    }
