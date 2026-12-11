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
