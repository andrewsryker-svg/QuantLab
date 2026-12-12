# Portfolio return engine

## Portfolio optimization

Install `requirements-optimization.txt` in the project virtual environment before using `portfolio_optimization`. The engine uses arithmetic sample means and the existing sample covariance on the intersection of asset dates. It multiplies both by periods per year (252 by default); volatility is the square root of annual variance. Missing dates are excluded by intersection without filling. At least two observations are needed for covariance.

The long-only weights sum to one and may have per-asset bounds. Minimum variance minimizes `w'Σw`; mean variance maximizes `μ'w - γ w'Σw / 2` for positive γ; target return minimizes variance at an exact annual return; maximum Sharpe maximizes `(μ'w-rf)/sqrt(w'Σw)`. SciPy SLSQP uses a 1e-12 objective tolerance and at most 1000 iterations; feasibility is checked separately. Covariance is not regularized. Singular and near-singular inputs can lead to nonunique or unstable allocations. The maximum Sharpe check treats eigenvalues below 1e-12 of covariance scale as negligible and can conservatively reject near-singular problems. It rejects cases without positive feasible excess return and cases with positive excess return at negligible risk.

`efficient_frontier` samples targets from the minimum-variance return to the maximum feasible return; each returned result carries its own success status. `evaluate_holdout` aligns dates, fits and optimizes the earlier chronological prefix, and applies the resulting daily-rebalanced weights to the later suffix. It returns the training estimates, optimized weights, dated holdout returns, annualized realized volatility, compounded return, drawdown, and excluded dates. Rebalancing assumes no costs. Historical estimated means and covariances are sensitive to sample selection; optimized allocations are not guaranteed future outcomes.

The dashboard's Portfolio Optimization tab uses selected Portfolio Builder holdings and optional ordered bounds. It shows training and holdout periods and frontier solver results. Launch the server with `.venv/bin/python python-research/dashboard_server.py` to make NumPy and SciPy available.

The dashboard plots annual expected return against annual volatility, marking the minimum-variance, maximum-Sharpe and selected portfolios when available. Its optimized, equal-weight and custom comparisons use identical matched holdout dates and daily rebalancing. Comparison annual returns are arithmetic sample means multiplied by periods per year, Sharpe subtracts the entered annual risk-free rate, and compounded return is reported separately. Equal or custom weights need not satisfy the optimizer's optional bounds but must be valid fully invested long-only weights.

`python-research/portfolio.py` builds dated decimal simple portfolio returns from already acquired asset returns. `AssetReturns` contains an asset identifier and `(date, return)` observations. `Portfolio` contains `(asset, weight)` pairs and a rebalancing policy. Identifiers must be unique and the portfolio's assets must exactly match the supplied data. Weights are finite, long-only, between zero and one, and must sum to one within an absolute tolerance of `1e-12`; they are never silently normalized. Short positions, leverage, and implicit cash are unsupported. An explicit cash asset may be supplied with its own returns.

`align_returns` uses the explicit `intersection` policy: it sorts and retains only dates available for every asset and reports each excluded date with the identifiers missing on that date. Dates must be unique within each asset. Missing values, non-finite returns, and simple returns below -1 are rejected; no interpolation or forward filling occurs. Each input return must already represent the same return period for all assets on a shared date. **Intersection does not aggregate returns over excluded dates:** a buy-and-hold result over an incomplete panel omits those periods and will not represent continuous wealth over the full calendar. Review `excluded_dates` and obtain complete, consistently defined data where needed.

`daily` restores the specified target weights at the beginning of every retained period and computes `sum(weight * return)`. `buy_and_hold` uses initial weights for the first period and updates each subsequent weight by `w_i * (1 + r_i) / sum_j(w_j * (1 + r_j))`. A total loss of portfolio wealth is rejected because subsequent weights are undefined. Each result records the weights used at the beginning of that period, the date, and the portfolio return. Result metadata includes policy and alignment exclusions. Both policies assume no transaction costs, taxes, financing costs, or slippage. Daily rebalancing in particular may imply substantial trading.

Example from the repository root:

```python
import sys
from datetime import date
sys.path.insert(0, 'python-research')
from portfolio import AssetReturns, Portfolio, portfolio_returns

assets = [AssetReturns('A', [(date(2024, 1, 2), 0.10), (date(2024, 1, 3), 0.10)]),
          AssetReturns('B', [(date(2024, 1, 2), -0.10), (date(2024, 1, 3), -0.10)])]
result = portfolio_returns(Portfolio([('A', 0.5), ('B', 0.5)], 'buy_and_hold'), assets)
print(result.dates, result.returns)  # first return 0.0; second approximately 0.01
print(result.observations[1].weights, result.excluded_dates)
```

`result.returns` can be passed as a sequence to the existing historical VaR/ES functions. For factor regression, first align `result.dates` to factor dates and subtract each matched risk-free return, then supply the resulting excess returns and factor matrix to `ols` or `rolling_window_analysis`. This engine does not fetch data or export generated datasets. Run tests with `python3 -m unittest discover -s python-research/tests -v`.

## Portfolio statistics

`portfolio_statistics.py` consumes the existing `ReturnPanel` and `PortfolioResult` objects. `asset_statistics(panel)` computes asset-return covariance as `sum((r_i - mean_i) * (r_j - mean_j)) / (n - 1)` using matched decimal returns. It requires at least two dates, retains asset ordering and the date range, and returns a symmetric matrix. Correlation divides covariance by the two sample standard deviations. If either asset has zero variance, correlation is undefined and its entry is `None`, including that asset's diagonal. This asset-return covariance differs from `OLSResult.covariance_matrix`, which describes uncertainty in estimated regression coefficients.

`realized_volatility(result)` calculates the sample standard deviation of the actual period returns already produced by the portfolio engine, including the drifting weights of buy-and-hold. `covariance_volatility(stats, weights)` calculates `sqrt(w' Σ w)` for a static set of named weights in exactly the matrix's asset order. For daily rebalanced target weights on the same dates, this equals the sample standard deviation of realized portfolio returns up to rounding. It does not generally equal the realized volatility of a buy-and-hold portfolio whose weights drift. Both functions annualize by multiplying daily volatility by `sqrt(periods_per_year)`, default 252. This scaling assumes the convention is appropriate for the return frequency and does not account for serial dependence or changing volatility.

`maximum_drawdown([(day, return), ...])` compounds wealth from 1, compares it with its running peak (including the initial wealth), and returns the most negative peak-to-trough fraction and associated dates and wealth values. If the peak is the initial wealth before the first observation, `peak_date` is `None`. If there is no drawdown, both dates are `None` and both reported wealth values are 1. Equal peaks and equal worst drawdowns retain the earliest occurrence. A -100% return gives a -1 drawdown and wealth remains zero thereafter. Values below -100%, non-finite returns, and non-chronological dates are rejected. This is a cumulative peak-to-trough measure, not the largest individual loss.

```python
from portfolio import align_returns
from portfolio_statistics import asset_statistics, covariance_volatility, realized_volatility, maximum_drawdown

panel = align_returns(assets)  # assets and result from the example above
stats = asset_statistics(panel)
static = covariance_volatility(stats, [('A', 0.5), ('B', 0.5)])
realized = realized_volatility(result)
drawdown = maximum_drawdown(zip(result.dates, result.returns))
print(stats.covariance, stats.correlation, static.daily, realized.annualized, drawdown)
```

These are historical sample statistics, not forecasts. Results depend on the sample, alignment, rebalancing policy, and return definitions; missing dates and omitted trading costs remain material limitations. Existing independent SciPy and full-matrix Statsmodels reference validations remain incomplete where their optional dependencies are unavailable; see [factor analysis validation](factor_analysis_engine.md).

## Volatility risk contributions

`risk_contributions(stats, weights)` decomposes the static daily covariance-based portfolio volatility. With weights `w`, sample asset-return covariance `Σ`, and `σ = sqrt(w'Σw)`, each asset's marginal contribution is `(Σw)i / σ`, its component contribution is `wi (Σw)i / σ`, and its percentage contribution is `wi (Σw)i / σ²` (a fraction; multiply by 100 for percent). The component contributions sum to `σ`; the reported reconciliation error is their sum minus `σ`. Weight identifiers must match the covariance order, and the existing long-only weight rules apply. The input is expected to be a valid symmetric positive semidefinite sample covariance from `asset_statistics`, with at least two observations.

For example, with two uncorrelated assets having covariance `[[0.04, 0], [0, 0.09]]` and weights `A=0.6, B=0.4`, portfolio variance is `0.0288` and volatility is approximately `0.169706`. Marginal contributions are approximately `0.141421` and `0.212132`; component contributions are approximately `0.084853` each, or 50% each. Their sum is the total portfolio volatility. Asset A's standalone volatility is `0.2` and B's is `0.3`; these are not their contributions to the combined portfolio.

An asset can have a negative contribution even with positive weight if its covariance with the rest of the portfolio is sufficiently negative: a small increase in that exposure reduces total volatility locally. A zero weight has zero component contribution when total volatility is positive, though its marginal contribution may be nonzero. When portfolio volatility is zero, division by zero makes marginal, component, and percentage contributions undefined; the API returns `None` for each and for reconciliation error, rather than inventing zeros. Singular covariance matrices are allowed. The calculations describe a static set of weights and historical covariance, not future realized risk or a decomposition of a drifting buy-and-hold path.

```python
from portfolio_statistics import risk_contributions
contributions = risk_contributions(stats, [('A', 0.5), ('B', 0.5)])
print(contributions.component, contributions.percentage, contributions.reconciliation_error)
```

## Portfolio VaR and Expected Shortfall

`portfolio_tail_risk.py` accepts a dated `PortfolioResult`. `historical_tail_risk(result, confidence_level)` reuses the existing historical estimator. For `n` sorted returns and `α = 1 - confidence`, it linearly interpolates at zero-based position `α(n-1)`. VaR is the negative of that return cutoff; historical ES is the negative arithmetic mean of **all** observations at or below the cutoff, including ties. This threshold-conditional convention can include more than an `α` fraction of the sample and differs from fractional-quantile-weighted ES. It requires at least two observations.

`gaussian_tail_risk` fits a normal return distribution using the sample mean `μ` and sample standard deviation `σ` (denominator `n-1`). With `z = Φ⁻¹(α)` and standard normal density `φ`, its VaR is `-μ - σz` and ES is `-μ + σφ(z)/α`. If volatility is zero both are `-μ`. This is a static, one-period normal model; it can assign probability to impossible simple returns below -100%, and does not model fat tails, changing volatility, or dependence.

All values are **decimal loss thresholds**, so `0.05` denotes a 5% loss. They are signed: if even the modeled lower-tail returns are gains, a VaR or ES value can be negative. No value is clipped to zero. Confidence must be strictly between zero and one and representable away from numerical boundaries. These are historical sample estimates, not guaranteed future losses.

`historical_var_backtest(result, window=..., confidence_level=...)` reuses the existing rolling historical backtest. For each evaluated date, it estimates the cutoff only from the preceding `window` returns; a breach requires the realized return to be **strictly below** the cutoff. Its structured result reports the evaluation count, breach count and dates, observed and expected rates as fractions, and their difference. The window needs at least two observations and one later evaluation date. Rolling forecasts are out of sample relative to each individual fit, but overlapping windows, ties, small tails, changing distributions, and prior model selection limit interpretation. Repeated returns create dependencies; breach rates alone do not establish calibration.

```python
from portfolio_tail_risk import historical_tail_risk, gaussian_tail_risk, historical_var_backtest
# Extend the earlier two-date example to provide a later evaluation observation.
assets = [AssetReturns(a.asset, list(a.observations) + [(date(2024, 1, 4), 0.0)]) for a in assets]
result = portfolio_returns(Portfolio([('A', 0.5), ('B', 0.5)], 'buy_and_hold'), assets)
historical = historical_tail_risk(result, confidence_level=0.95)
gaussian = gaussian_tail_risk(result, confidence_level=0.99)
backtest = historical_var_backtest(result, window=2, confidence_level=0.95)
print(historical.var_loss, historical.expected_shortfall_loss)
print(gaussian.var_loss, gaussian.expected_shortfall_loss, backtest.breach_dates)
```

Here `result` extends the portfolio from the earlier example by one date. The two-observation window is for illustration only and is far too small for reliable tail estimation. Data alignment, weight drift, and excluded-date limitations described above also apply. The optional SciPy and Statsmodels reference checks remain incomplete when their dependencies are unavailable; these portfolio tail-risk calculations have not received an independent SciPy reference validation in that environment.

## Portfolio factor attribution

`factor_attribution(portfolio, factors, model=...)` explains each matched date in decimal simple-return units:

`actual return = RF + alpha + Σ(beta_i × factor_i) + residual`.

`predicted_return` is `RF + alpha + Σ(beta_i × factor_i)`; the residual is actual minus predicted, so it is known only after the actual return is observed. Records include each named factor, the actual and predicted return, RF, alpha, residual, and reconciliation error. CAPM uses MKT-RF; FF3 adds SMB and HML; FF5 adds RMW and CMA from the **separate official FF5 archive**. Market factor data already represent market excess returns, so RF is subtracted only from the portfolio return when fitting and added once in attribution. Factors are selected by named fields in the stated order.

The default is `in_sample`: coefficients are fitted over the entire matched sample and the resulting attribution is retrospective. An optional inclusive `evaluation_start` and `evaluation_end` selects records to summarize but does not restrict that in-sample fit. With `training_fraction=0.7`, coefficients are estimated once on the first `floor(0.7 × matched observations)` dates and applied unchanged to the later dates. Optional evaluation bounds then select dates within that later period. The result gives the actual estimation and evaluation date ranges, the OLS fit and its inference settings, and both sets of dates excluded by the inner join. Unmatched dates are not filled; invalid or non-increasing data are rejected. If earlier portfolio construction dropped dates, inspect its own `excluded_dates` too.

Totals sum daily arithmetic contributions, not compounded returns: summed RF, alpha, factor and residual contributions reconcile to the sum of daily actual returns within floating-point error. They cannot be interpreted as the return on compounded wealth. Individual contributions can be negative or exceed the total; they describe the fitted model and are not causal proof of a factor's economic effect. Fitted exposures can change, omitted factors and source revisions matter, and out-of-sample residuals include model error. Reconciliation is an accounting identity, not evidence of predictive accuracy. No transaction costs are modeled. The OLS engine's classical or HAC inference and its limitations remain as documented in [factor analysis](factor_analysis_engine.md); the optional SciPy and Statsmodels reference checks remain incomplete when dependencies are unavailable.

This example builds a portfolio from two of the existing French 25 portfolio series and uses official FF5 factors. First retrieve the data using `python3 python-research/fetch_french_25_portfolios.py` and `python3 python-research/fetch_french_five_factors.py`; the local manifests record source and snapshot hashes.

```python
import sys
from pathlib import Path
sys.path.insert(0, 'python-research')
from analyze_market_returns import parse_daily_portfolio_archive
from factor_regression import parse_daily_five_factor_archive
from portfolio import AssetReturns, Portfolio, portfolio_returns
from portfolio_attribution import factor_attribution

rows, _ = parse_daily_portfolio_archive(Path('data/25_Portfolios_5x5_Daily_TXT.zip'))
factors, _ = parse_daily_five_factor_archive(Path('data/F-F_Research_Data_5_Factors_2x3_daily_TXT.zip'))
assets = [AssetReturns('small_low', [(day, values[0]) for day, values in rows]),
          AssetReturns('big_high', [(day, values[24]) for day, values in rows])]
portfolio = portfolio_returns(Portfolio([('small_low', 0.4), ('big_high', 0.6)]), assets)
report = factor_attribution(portfolio, factors, model='FF5', training_fraction=0.7)
print(report.estimation_start, report.estimation_end, report.evaluation_start, report.evaluation_end)
print(report.totals)
```

To use official FF3 factors for CAPM or FF3, call `parse_archive` from `analyze_market_returns.py` on `data/F-F_Research_Data_Factors_daily_TXT.zip` (fetch it with `fetch_french_factors.py`) and pass those observations instead. FF3 observations do not contain RMW or CMA and are rejected for FF5.
