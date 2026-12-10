# VaR implementation and dataset comparison

## Purpose

Check the Python VaR implementation against a separate reference calculation, compare it on a second documented daily portfolio dataset, and measure sensitivity to the EWMA decay factor. This is a validation study of code and assumptions, not a trading strategy.

## Reproduce

```bash
python3 python-research/fetch_french_25_portfolios.py
python3 python-research/compare_var_research.py
python3 -m unittest discover -s python-research/tests -v
```

The generated machine-readable results are in `work/var_validation_study.json`. The raw archive and its manifest remain local under ignored `data/`; the manifest records the retrieval timestamp and SHA-256.

## Independent calculation check

The validation script contains a deliberately simple reference implementation that re-sorts the available history for every forecast. It is separate from the production evaluator's incremental sorted-list implementation. Both implementations use linearly interpolated empirical quantiles and flag an exception only when the realized return is strictly below the threshold. On the first 1,200 market-excess observations, both produced the same 70/30 holdout exception counts: fixed historical 52, expanding historical 48, and Gaussian EWMA 30. This checks implementation agreement on one fixture; it does not prove either method is statistically appropriate.

## Second dataset

The second series is the daily [Fama/French 25 portfolios sorted on size and book-to-market](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/25_Portfolios_5x5_Daily_TXT.zip). The source describes the cells as value-weighted portfolio returns. The study uses the arithmetic mean of all 25 cells each day, which is a synthetic daily rebalanced equal-weight composite, not a published index and not a directly investable portfolio. Rows with missing values in any cell are omitted so the constituent set stays balanced. Data are percent per day in the archive and converted to decimal returns for evaluation. The dataset is from the same French Data Library as the factor series; it is a distinct portfolio construction, not an independent vendor.

For five sequential non-overlapping rolling-origin forecast blocks, the 26,359 complete dates span 1926-07-01 to 2026-10-30. The first 13,179 observations initialize the models and 13,180 later observations are evaluated. Pooled 95% VaR exception rates were 5.28% expanding historical, 5.45% fixed historical at each origin, and 5.46% Gaussian EWMA (`lambda=0.94`) against a nominal 5%. The worst block rates were 9.33%, 10.13%, and 6.30%, respectively. The wide block variation shows that pooled coverage hides time variation.

Exception-rate uncertainty uses 1,000 circular moving-block bootstrap replications with 20-forecast blocks and seed `20261209`. Approximate percentile intervals were 4.70%–5.93% expanding historical, 4.83%–6.09% fixed historical, and 5.02%–5.91% EWMA. The resampling retains some local clustering in exceptions; it does not establish calibrated coverage because the available exception history is one dependent series and block length is a modeling choice.

## Decay sensitivity

On the market-excess series with the same five-fold protocol, pooled EWMA exception rates were 5.78% (`lambda=0.90`), 5.49% (0.94), 5.14% (0.97), and 4.58% (0.99). Worst-block rates were 6.83%, 6.22%, 5.77%, and 5.39%. At `lambda=0.94`, its 95% block-bootstrap interval was 5.02%–5.93%; the nominal 5% rate is just below this interval under the chosen block procedure, but this should not be treated as a calibrated rejection. Larger lambda values retain past variance longer and adapt more slowly to recent shocks. These comparisons are descriptive; choosing lambda after seeing the same sample would introduce model-selection bias. No parameter is declared optimal.

## Limitations

The two datasets share a provider, and the second series is a constructed portfolio composite. Neither is a broad independent replication across data vendors. The EWMA assumes a zero conditional mean and Gaussian conditional returns. Five blocks do not provide enough independent units for strong inference; the block-bootstrap interval is only an exploratory dependence-aware summary, and the study says nothing about transaction costs or profitability. Raw data are excluded from Git; users should review current source terms before any redistribution.

The production rolling-origin report also includes Christoffersen first-order independence diagnostics. In the market-excess evaluation, the independence likelihood-ratio statistics were 98.81 (expanding historical), 101.18 (fixed historical), and 25.90 (EWMA). These large values indicate that exception transitions depart from a simple independent Bernoulli pattern under the test's asymptotic reference. Because observations and rolling forecast rules are dependent and the innovations are heavy-tailed, the nominal chi-square p-values are not calibrated inference. Treat the statistic as evidence to inspect exception clustering, not proof that a model is profitable or unusable.

## Bootstrap block-length sensitivity

The report recomputes intervals at 5, 10, 20, and 40 forecast blocks, keeping 1,000 replications and the seed fixed. EWMA intervals are comparatively stable here; historical benchmark intervals widen as longer blocks preserve more serial structure.

| Dataset | Block length | Expanding historical | Fixed historical | EWMA Gaussian |
|---|---:|---:|---:|---:|
| Market excess | 5 | 5.34–6.31% | 5.52–6.50% | 5.05–5.90% |
| Market excess | 10 | 5.26–6.37% | 5.44–6.57% | 5.02–5.90% |
| Market excess | 20 | 5.17–6.53% | 5.36–6.75% | 5.02–5.93% |
| Market excess | 40 | 5.02–6.72% | 5.23–6.93% | 5.05–5.93% |
| Portfolio composite | 5 | 4.84–5.75% | 4.99–5.92% | 5.02–5.87% |
| Portfolio composite | 10 | 4.76–5.80% | 4.91–5.96% | 5.01–5.87% |
| Portfolio composite | 20 | 4.70–5.93% | 4.83–6.09% | 5.02–5.91% |
| Portfolio composite | 40 | 4.51–6.12% | 4.66–6.33% | 5.02–5.89% |

The EWMA interval's lower endpoint remains just above 5% in these runs, while historical intervals generally include 5%. This is not a robust rejection of nominal coverage: interval endpoints depend on resampling design, all windows come from the same market history, and the exceptions are demonstrably dependent. The useful conclusion is that uncertainty claims need to show block-length sensitivity explicitly.
