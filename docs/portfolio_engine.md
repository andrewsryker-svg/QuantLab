# Portfolio return engine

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
