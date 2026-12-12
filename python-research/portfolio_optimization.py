"""Long-only portfolio optimization using historical return estimates.

Returns and covariances are annualized arithmetically; estimates are not forecasts.
"""
from dataclasses import dataclass
import math

import numpy as np
from scipy.optimize import minimize, linprog

from portfolio import align_returns, AssetReturns, Portfolio, portfolio_returns
from portfolio_statistics import asset_statistics, covariance_volatility, realized_volatility, maximum_drawdown


@dataclass(frozen=True)
class Estimates:
    statistics: object
    expected_returns: tuple
    periods_per_year: int


@dataclass(frozen=True)
class OptimizationResult:
    success: bool
    message: str
    weights: tuple
    expected_return: float
    annualized_volatility: float
    variance: float
    sharpe_ratio: object
    constraint_error: float
    iterations: int


def estimate_returns(series, periods_per_year=252):
    """Estimate annual arithmetic means and sample covariance on shared dates."""
    if isinstance(periods_per_year, bool) or not isinstance(periods_per_year, int) or periods_per_year < 1:
        raise ValueError('periods_per_year must be a positive integer')
    panel = align_returns(series)
    stats = asset_statistics(panel)
    n = len(panel.rows)
    means = tuple(math.fsum(row[i] for _, row in panel.rows) / n * periods_per_year
                  for i in range(len(panel.assets)))
    return Estimates(stats, means, periods_per_year)


def minimum_variance(estimates, minimum=None, maximum=None, tolerance=1e-8):
    """Minimize variance with long-only fully invested bounded weights.

    SLSQP convergence and feasibility are both checked; no weights are normalized.
    """
    stats = estimates.statistics
    n = len(stats.assets)
    # Validate asset identifiers, annualization and expected-return dimensions as
    # well as the covariance and bounds before using the shared result fields.
    _inputs(estimates, minimum, maximum, tolerance)
    lower = np.asarray([0.0] * n if minimum is None else minimum, dtype=float)
    upper = np.asarray([1.0] * n if maximum is None else maximum, dtype=float)
    if lower.shape != (n,) or upper.shape != (n,) or not np.isfinite(lower).all() or not np.isfinite(upper).all():
        raise ValueError('weight bounds must be finite and match asset ordering')
    if np.any(lower < 0) or np.any(upper > 1) or np.any(lower > upper) or lower.sum() > 1 or upper.sum() < 1:
        raise ValueError('infeasible long-only weight bounds')
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError('tolerance must be finite and positive')
    cov = np.asarray(stats.covariance, dtype=float) * estimates.periods_per_year
    if cov.shape != (n, n) or not np.isfinite(cov).all() or not np.allclose(cov, cov.T, rtol=1e-10, atol=1e-14):
        raise ValueError('covariance must be finite and symmetric')
    scale = max(float(np.max(np.abs(cov))), 1e-30)
    if np.linalg.eigvalsh(cov).min() < -scale * 1e-10:
        raise ValueError('covariance must be positive semidefinite')
    initial = lower.copy()
    remaining = 1.0 - float(initial.sum())
    for i in range(n):
        amount = min(remaining, upper[i] - initial[i])
        initial[i] += amount
        remaining -= amount
    result = minimize(lambda w: float(w @ cov @ w) / scale, initial,
                      jac=lambda w: 2 * cov @ w / scale, method='SLSQP',
                      bounds=list(zip(lower, upper)),
                      constraints=[{'type': 'eq', 'fun': lambda w: float(np.sum(w) - 1),
                                    'jac': lambda w: np.ones(n)}],
                      options={'ftol': 1e-12, 'maxiter': 1000})
    w = result.x
    error = float(max(abs(w.sum() - 1), np.max(lower - w), np.max(w - upper), 0))
    success = bool(result.success and np.isfinite(w).all() and np.isfinite(result.fun) and error <= tolerance)
    weights = tuple((name, float(value)) for name, value in zip(stats.assets, w))
    if not success:
        return OptimizationResult(False, str(result.message), weights, math.nan, math.nan, math.nan, None, error, result.nit)
    volatility = covariance_volatility(stats, weights, estimates.periods_per_year).annualized
    expected = float(np.dot(w, estimates.expected_returns))
    return OptimizationResult(True, str(result.message), weights, expected, volatility,
                              volatility ** 2, expected / volatility if volatility > 0 else None,
                              error, result.nit)


def _inputs(estimates, minimum, maximum, tolerance):
    stats = estimates.statistics
    n = len(stats.assets)
    if not n or len(set(stats.assets)) != n:
        raise ValueError('assets must be nonempty and unique')
    if isinstance(estimates.periods_per_year, bool) or not isinstance(estimates.periods_per_year, int) or estimates.periods_per_year < 1:
        raise ValueError('periods_per_year must be a positive integer')
    if isinstance(tolerance, bool) or not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError('tolerance must be finite and positive')
    mu = np.asarray(estimates.expected_returns, dtype=float)
    lower = np.asarray([0.] * n if minimum is None else minimum, dtype=float)
    upper = np.asarray([1.] * n if maximum is None else maximum, dtype=float)
    if any(x.shape != (n,) or not np.isfinite(x).all() for x in (mu, lower, upper)):
        raise ValueError('expected returns and bounds must be finite and match asset ordering')
    if np.any(lower < 0) or np.any(upper > 1) or np.any(lower > upper) or lower.sum() > 1 or upper.sum() < 1:
        raise ValueError('infeasible long-only weight bounds')
    cov = np.asarray(stats.covariance, dtype=float) * estimates.periods_per_year
    if cov.shape != (n, n) or not np.isfinite(cov).all() or not np.allclose(cov, cov.T, rtol=1e-10, atol=1e-14):
        raise ValueError('covariance must be finite and symmetric')
    scale = max(float(np.max(np.abs(cov))), 1e-30)
    if np.linalg.eigvalsh(cov).min() < -scale * 1e-10:
        raise ValueError('covariance must be positive semidefinite')
    return mu, cov, lower, upper, scale


def _extreme(mu, lower, upper, reverse=False):
    w = lower.copy()
    left = 1.0 - float(w.sum())
    for i in np.argsort(-mu if reverse else mu):
        take = min(left, upper[i] - w[i])
        w[i] += take
        left -= take
    return w


def _solve(estimates, kind, minimum=None, maximum=None, tolerance=1e-8,
           risk_aversion=1.0, target=None, risk_free_rate=0.0):
    mu, cov, lower, upper, scale = _inputs(estimates, minimum, maximum, tolerance)
    n = len(mu)
    low = _extreme(mu, lower, upper)
    high = _extreme(mu, lower, upper, True)
    low_return, high_return = float(mu @ low), float(mu @ high)
    if kind == 'mean_variance':
        if isinstance(risk_aversion, bool) or not math.isfinite(risk_aversion) or risk_aversion <= 0:
            raise ValueError('risk_aversion must be finite and positive')
        magnitude = max(float(np.max(np.abs(mu))), risk_aversion * scale, 1e-30)
        objective = lambda w: float((.5 * risk_aversion * (w @ cov @ w) - mu @ w) / magnitude)
    elif kind == 'target':
        if isinstance(target, bool) or target is None or not math.isfinite(target):
            raise ValueError('target must be a finite annual return')
        if target < low_return - tolerance or target > high_return + tolerance:
            raise ValueError(f'target is infeasible; feasible return range is [{low_return}, {high_return}]')
        objective = lambda w: float(w @ cov @ w / scale)
    elif kind == 'sharpe':
        if isinstance(risk_free_rate, bool) or not math.isfinite(risk_free_rate):
            raise ValueError('risk_free_rate must be finite')
        if high_return <= risk_free_rate:
            raise ValueError('no feasible portfolio has positive expected excess return')
        eigenvalues, eigenvectors = np.linalg.eigh(cov)
        positive = eigenvalues > scale * 1e-12
        null_constraints = eigenvectors[:, positive].T
        a_eq = np.vstack([np.ones(n), null_constraints])
        b_eq = np.r_[1., np.zeros(null_constraints.shape[0])]
        null_result = linprog(-mu, A_eq=a_eq, b_eq=b_eq, bounds=list(zip(lower, upper)), method='highs')
        if null_result.success and float(mu @ null_result.x) > risk_free_rate + tolerance:
            weights = tuple((name, float(value)) for name, value in zip(estimates.statistics.assets, null_result.x))
            return OptimizationResult(False, 'positive excess return at zero or numerically negligible volatility; Sharpe is undefined',
                                      weights, float(mu @ null_result.x), 0., 0., None, 0., null_result.nit)
        if null_result.status not in (0, 2):
            raise RuntimeError('zero-volatility feasibility check failed: ' + null_result.message)
        objective = lambda w: -float((mu @ w - risk_free_rate) / math.sqrt(max(float(w @ cov @ w), scale * 1e-24)))
    else:
        raise ValueError('unknown objective')
    constraints = [{'type': 'eq', 'fun': lambda w: float(w.sum() - 1)}]
    initial = (low + high) / 2
    if kind == 'target' and high_return - low_return > tolerance:
        fraction = min(1., max(0., (target - low_return) / (high_return - low_return)))
        initial = low * (1 - fraction) + high * fraction
        constraints.append({'type': 'eq', 'fun': lambda w: float((mu @ w - target) / max(high_return - low_return, 1e-30))})
    elif kind == 'target' and abs(target - low_return) > tolerance:
        raise ValueError('target is infeasible')
    if kind == 'sharpe':
        initial = high
    result = minimize(objective, initial, method='SLSQP', bounds=list(zip(lower, upper)),
                      constraints=constraints, options={'ftol': 1e-12, 'maxiter': 1000})
    w = np.asarray(result.x)
    error = float(max(abs(w.sum() - 1), np.max(lower - w), np.max(w - upper),
                      abs(mu @ w - target) if kind == 'target' else 0, 0))
    weights = tuple((name, float(value)) for name, value in zip(estimates.statistics.assets, w))
    success = bool(result.success and np.isfinite(w).all() and np.isfinite(result.fun) and error <= tolerance)
    if not success:
        return OptimizationResult(False, str(result.message), weights, math.nan, math.nan, math.nan, None, error, result.nit)
    vol = covariance_volatility(estimates.statistics, weights, estimates.periods_per_year).annualized
    expected = float(mu @ w)
    if kind == 'sharpe' and (vol <= math.sqrt(scale) * 1e-12 or expected <= risk_free_rate):
        return OptimizationResult(False, 'Sharpe ratio undefined at zero volatility or nonpositive excess return', weights,
                                  expected, vol, vol ** 2, None, error, result.nit)
    return OptimizationResult(True, str(result.message), weights, expected, vol, vol ** 2,
                              (expected - risk_free_rate) / vol if vol > 0 else None, error, result.nit)


def mean_variance(estimates, risk_aversion=1.0, minimum=None, maximum=None, tolerance=1e-8):
    """Maximize annual expected return minus half risk_aversion times variance."""
    return _solve(estimates, 'mean_variance', minimum, maximum, tolerance, risk_aversion=risk_aversion)


def target_return(estimates, target, minimum=None, maximum=None, tolerance=1e-8):
    """Minimize annual variance for an exact annual expected return target."""
    return _solve(estimates, 'target', minimum, maximum, tolerance, target=target)


def maximum_sharpe(estimates, risk_free_rate=0.0, minimum=None, maximum=None, tolerance=1e-8):
    """Maximize annual excess return divided by annual volatility."""
    return _solve(estimates, 'sharpe', minimum, maximum, tolerance, risk_free_rate=risk_free_rate)


def efficient_frontier(estimates, points=10, minimum=None, maximum=None, tolerance=1e-8):
    """Return target-return solver results from minimum-variance return to maximum feasible return."""
    if isinstance(points, bool) or not isinstance(points, int) or points < 2:
        raise ValueError('points must be an integer of at least 2')
    mu, _, lower, upper, _ = _inputs(estimates, minimum, maximum, tolerance)
    start = minimum_variance(estimates, minimum, maximum, tolerance)
    if not start.success:
        raise RuntimeError('minimum variance optimization failed: ' + start.message)
    end = float(mu @ _extreme(mu, lower, upper, True))
    return tuple(target_return(estimates, float(t), minimum, maximum, tolerance)
                 for t in np.linspace(start.expected_return, end, points))


@dataclass(frozen=True)
class HoldoutEvaluation:
    estimates: Estimates
    optimization: OptimizationResult
    training_start: object
    training_end: object
    holdout_start: object
    holdout_end: object
    portfolio: object
    annualized_volatility: float
    cumulative_return: float
    maximum_drawdown: float
    excluded_dates: tuple


def evaluate_holdout(series, training_fraction=0.7, method='minimum_variance',
                     periods_per_year=252, **options):
    """Fit on a chronological prefix; evaluate fixed daily weights on its suffix."""
    if isinstance(training_fraction, bool) or not math.isfinite(training_fraction) or not 0 < training_fraction < 1:
        raise ValueError('training_fraction must be strictly between zero and one')
    panel = align_returns(series)
    split = int(len(panel.rows) * training_fraction)
    if split < 2 or len(panel.rows) - split < 2:
        raise ValueError('training and holdout must each contain at least two observations')
    def columns(rows):
        return [AssetReturns(name, [(day, row[i]) for day, row in rows])
                for i, name in enumerate(panel.assets)]
    estimates = estimate_returns(columns(panel.rows[:split]), periods_per_year)
    methods = {'minimum_variance': minimum_variance, 'mean_variance': mean_variance,
               'target_return': target_return, 'maximum_sharpe': maximum_sharpe}
    if method not in methods:
        raise ValueError('unknown optimization method')
    result = methods[method](estimates, **options)
    if not result.success:
        raise RuntimeError('optimization failed: ' + result.message)
    portfolio = portfolio_returns(Portfolio(result.weights, 'daily'), columns(panel.rows[split:]))
    volatility = realized_volatility(portfolio, periods_per_year).annualized
    drawdown = maximum_drawdown(zip(portfolio.dates, portfolio.returns)).maximum_drawdown
    cumulative = math.prod(1 + value for value in portfolio.returns) - 1
    return HoldoutEvaluation(estimates, result, panel.rows[0][0], panel.rows[split-1][0],
                             panel.rows[split][0], panel.rows[-1][0], portfolio,
                             volatility, cumulative, drawdown, panel.excluded_dates)


def compare_holdout(series, weights, holdout_start, risk_free_rate=0.0, periods_per_year=252):
    """Evaluate named fixed target weights on the same aligned holdout dates."""
    if isinstance(risk_free_rate, bool) or not math.isfinite(risk_free_rate):
        raise ValueError('risk_free_rate must be finite')
    panel = align_returns(series)
    if tuple(name for name, _ in weights) != panel.assets:
        raise ValueError('weight identifiers and order must match assets')
    rows = [row for row in panel.rows if row[0] >= holdout_start]
    if len(rows) < 2:
        raise ValueError('holdout must contain at least two observations')
    assets = [AssetReturns(name, [(day, row[i]) for day, row in rows])
              for i, name in enumerate(panel.assets)]
    result = portfolio_returns(Portfolio(weights, 'daily'), assets)
    annual_return = math.fsum(result.returns) / len(result.returns) * periods_per_year
    vol = realized_volatility(result, periods_per_year).annualized
    return {'weights': tuple(weights), 'start': result.dates[0], 'end': result.dates[-1],
            'observations': len(result.returns), 'annual_return': annual_return,
            'annualized_volatility': vol, 'sharpe_ratio': (annual_return-risk_free_rate)/vol if vol else None,
            'cumulative_return': math.prod(1 + x for x in result.returns)-1,
            'maximum_drawdown': maximum_drawdown(zip(result.dates,result.returns)).maximum_drawdown}
