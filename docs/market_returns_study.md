# Daily market excess-return study

## Research question

How do the empirical distribution and short-run dependence of daily U.S. market excess returns compare with simple GBM-style assumptions of thin-tailed, independent increments?

## Data and provenance

- Source: Kenneth R. French Data Library, Fama/French 3 Factors [Daily].
- Direct archive: `https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_daily_TXT.zip`
- Variables in the downloaded file: `Mkt-RF`, `SMB`, `HML`, and `RF`.
- Study target: `Mkt-RF`, market return less risk-free return. It is not total market return or an index price.
- Source units: percentage points per day. The analysis divides by 100 and operates on decimal simple returns.
- Retrieval time, byte count, archive hash, and exact URL are captured in the local ignored JSON manifest next to the archive.
- The archive header reports use of the 202610 CRSP database. The observed dates span 1926-07-01 through 2026-10-30 (26,360 observations).
- French Library notes: daily factor history is available from July 1926 and source return data may be revised; factor construction and the change from CRSP FIZ to CIZ are documented on the [library page](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html) and [factor notes](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/f-f_factors.html).

Raw data is not committed. Its use and redistribution terms must be checked before publishing or bundling the archive.

## Method

The dependency-free parser checks the ZIP structure, expected file count, schema, valid calendar dates, finite values, source missing-value sentinels, and strictly increasing dates. The source file appends a monthly table after the daily section; parsing stops at the blank separator after daily rows.

Metrics are descriptive:

- Mean and sample standard deviation of daily returns.
- Simple annualized mean (`252 * daily mean`) and annualized volatility (`sqrt(252) * daily standard deviation`). These are conventions, not compounded forecasts.
- Moment skewness and excess kurtosis.
- Linearly interpolated 1%, 5%, 50%, 95%, and 99% quantiles.
- Mean of returns at or below the empirical 5th percentile.
- Historical 95% and 99% one-day VaR and Expected Shortfall (ES), reported as positive losses. VaR uses the linear-interpolated return quantile; ES averages observed returns at or below that cutoff.
- Rolling 252-observation historical VaR and ES, summarized by their 10%, 50%, 90%, and 99% quantiles.
- A prior-only rolling historical VaR backtest: each observation is tested against the lower-tail cutoff estimated from the previous 252 observations, with exception counts and consecutive-run diagnostics.
- A chronological 70/30 holdout comparing fixed training-sample historical VaR, expanding historical VaR, and a zero-mean Gaussian EWMA VaR forecast. EWMA variance starts at the training sample mean of squared returns, then updates after each scored day as `v[t+1] = 0.94*v[t] + 0.06*r[t]^2`; its VaR loss is the Gaussian lower-tail quantile times the forecast standard deviation.
- A five-fold rolling-origin VaR evaluation. The first half of the observations initializes models; the remaining half is evaluated in five consecutive, non-overlapping blocks. Models are reinitialized at each origin using only the history available at that point.
- A Kupiec unconditional-coverage likelihood-ratio diagnostic for the exception rate, with its independent-exception assumption stated explicitly.
- Lag-one autocorrelation of returns, absolute returns, and squared returns.
- Ljung–Box portmanteau statistic through lag 10 on squared returns, with an asymptotic chi-square reference tail probability.
- Summary moments and the pairwise correlation matrix for `Mkt-RF`, `SMB`, and `HML`.
- Rolling 21-observation sample volatility for `Mkt-RF`, annualized with `sqrt(252)`; report 10%, 50%, 90%, and 99% quantiles of that volatility series.
- Calendar-decade groups with observation counts, date bounds, annualized volatility, excess kurtosis, tail quantiles, worst-5% mean, absolute-return lag-one autocorrelation, and squared-return Ljung–Box diagnostics.
- A 95% percentile interval for full-sample annualized volatility using 500 circular moving-block bootstrap replications, 20-trading-day blocks, and seed `20261209`.

No stationarity claim, formal significance test, causal claim, strategy, or forecast is made. Autocorrelation of absolute or squared returns is a diagnostic for volatility clustering, not a standalone inferential test.

The block bootstrap resamples circular contiguous blocks to retain some local serial dependence. Each replication concatenates complete 20-observation blocks; because 26,360 is divisible by 20, each replicate has exactly 26,360 observations. Its percentile interval is conditional on the observed sample, assumes that sample is representative of the process being summarized, and is sensitive to block length. It cannot account for unobserved future regimes and is not a forecast interval.

The Ljung–Box test evaluates a joint zero-autocorrelation null through the selected lag. For squared returns it is commonly used as a volatility-dependence diagnostic. The chi-square p-value is asymptotic; extreme heavy tails can affect its calibration. A reported underflow means the probability is below the floating-point range, not literally zero. Treat it as evidence of dependence in this sample, not as proof of a model or of future predictability.

Historical VaR and ES use empirical market excess returns. A 95% VaR loss of 1.58% means the interpolated 5th-percentile daily excess return is -1.58%. ES averages observations at or below the cutoff; with discrete empirical samples, the realized tail count may differ slightly from exactly 5% or 1%. Rolling windows overlap and are retrospective estimates, not forward-looking forecasts. A market-excess-return loss is not the same as a total-return portfolio loss.

The rolling VaR evaluation uses only the previous 252 observations to set each next-day threshold, avoiding look-ahead within each forecast. It remains an in-sample historical evaluation over a single long dataset; thresholds and evaluation observations form strongly overlapping windows. The Kupiec test compares the observed exception rate with the nominal rate under an independent Bernoulli exception assumption. Since rolling forecasts and returns can be dependent, its asymptotic p-value is only a rough diagnostic here, not calibrated evidence. This is useful for research iteration and software verification, but not independent out-of-sample validation.

The chronological holdout reserves the last 30% of observations for scoring after setting model rules on the earlier 70%. On each day, every model forecasts before the realized return is added to its state. The fixed historical benchmark always uses the training sample; the expanding historical benchmark adds prior holdout returns; EWMA uses only the preceding EWMA state and updates variance after scoring the day. EWMA uses a fixed decay factor of 0.94 and a Gaussian conditional distribution with zero conditional mean. The decay factor is a conventional benchmark setting, not optimized on this holdout. Exception rates are descriptive; no independence-based significance test is reported because financial returns and exception sequences can be dependent.

## Snapshot results

| Measure | Result |
|---|---:|
| Daily mean | 0.03099% |
| Annualized simple mean | 7.8095% |
| Daily volatility | 1.0768% |
| Annualized volatility | 17.0936% |
| Moment skewness | -0.1587 |
| Moment excess kurtosis | 16.1266 |
| 1% daily quantile | -3.0700% |
| 5% daily quantile | -1.5800% |
| Worst 5% mean | -2.5798% |
| Lag-one ACF, raw returns | 0.0458 |
| Lag-one ACF, absolute returns | 0.2987 |
| Lag-one ACF, squared returns | 0.2594 |
| Correlation: `Mkt-RF` with `SMB` | -0.1325 |
| Correlation: `Mkt-RF` with `HML` | 0.1388 |
| Rolling 21-day annualized volatility, median | 11.181% |
| Rolling 21-day annualized volatility, 90th percentile | 24.274% |
| Rolling 21-day annualized volatility, 99th percentile | 53.361% |
| Full-sample annualized volatility, block-bootstrap 95% interval (20-day blocks) | 16.247%–18.068% |
| Historical 95% one-day VaR loss | 1.580% |
| Historical 95% one-day ES loss | 2.580% |
| Historical 99% one-day VaR loss | 3.070% |
| Historical 99% one-day ES loss | 4.493% |
| Rolling 252-day 95% VaR loss, median | 1.300% |
| Rolling 252-day 95% ES loss, median | 1.824% |
| Rolling 252-day 95% ES loss, 99th percentile | 6.201% |
| Rolling 252-day 95% VaR backtest exceptions | 1,446 / 26,108 (5.539%) |
| Expected exceptions at nominal 5% | 1,305.4 |
| Longest consecutive exception run | 5 |
| Kupiec unconditional-coverage LR statistic | 15.43 |

### Chronological VaR holdout (70% training / 30% holdout)

The split contains 18,452 training observations and 7,908 holdout observations. All three VaR rules target 5% exceptions (95% VaR). Historical benchmarks use the empirical 5th percentile; EWMA uses its one-step conditional standard deviation with the standard-normal 5th-percentile multiplier.

| Benchmark | First forecast VaR loss | Holdout exceptions | Exception rate | Longest exception run |
|---|---:|---:|---:|---:|
| Expanding historical | 1.44% | 579 / 7,908 | 7.32% | 4 |
| Fixed training historical | 1.44% | 662 / 7,908 | 8.37% | 4 |
| EWMA Gaussian (`lambda=0.94`) | 1.68% | 460 / 7,908 | 5.82% | 3 |

EWMA had the exception rate nearest the nominal 5% rate in this particular holdout. This is a useful benchmark result, not proof of superior forecasting: only one chronological split is used, the return process is dependent and heavy-tailed, and EWMA's conditional Gaussian and zero-mean assumptions are simplifications. No parameter was selected using the holdout and no investment profitability is measured. Stronger evaluation should add multiple rolling-origin splits and dependence-aware uncertainty before treating small differences as meaningful.

### Rolling-origin VaR evaluation

The rolling-origin check initializes from the first 13,180 observations, then evaluates the remaining 13,180 observations in five consecutive, non-overlapping blocks. At each block boundary, the historical and EWMA models are reinitialized using prior data; forecasts within a block are scored before the realized return is incorporated. The table reports pooled exceptions and the worst fold's exception rate.

| Benchmark | Exceptions | Pooled rate | Worst fold rate | Nominal rate |
|---|---:|---:|---:|---:|
| Expanding historical | 767 / 13,180 | 5.82% | 8.23% | 5% |
| Fixed historical at each origin | 793 / 13,180 | 6.02% | 9.07% | 5% |
| EWMA Gaussian (`lambda=0.94`) | 723 / 13,180 | 5.49% | 6.22% | 5% |

EWMA remains closest in pooled coverage, and its worst-fold exception rate is lower than those of the historical benchmarks in this experiment. This still does not demonstrate statistical superiority: exception rates are dependent, the blocks cover only one historical series, and no dependence-robust uncertainty interval is calculated. The result motivates further validation, not a trading rule.

These snapshot numbers are produced by `python-research/analyze_market_returns.py` and should be regenerated from the local archive and manifest. A higher lag-one ACF for magnitudes than for raw returns is consistent with volatility clustering in this sample. Large excess kurtosis indicates a distribution with substantially heavier tails than a Gaussian with the same variance. These descriptive comparisons alone do not establish statistical significance or predict future returns.

The factor correlation matrix is descriptive and computed on the entire available sample. Rolling volatility uses overlapping windows, so its quantiles are not independent observations. High rolling-volatility quantiles show time variation in realized volatility; they are not estimates of a future volatility forecast.

For block-length sensitivity, 300-replication checks produced intervals of 16.467%–17.865% with 10-day blocks, 16.227%–18.085% with 20-day blocks, and 15.937%–18.226% with 40-day blocks. These checks use the same seed and resampling algorithm; differences reflect block choices and Monte Carlo resampling variation.

The 252-day rolling historical VaR exception rate (5.539%) exceeds its nominal 5% target in this sample. The Kupiec likelihood-ratio statistic is approximately 15.43 (asymptotic chi-square p-value about 0.000086) under its independent-exception null, but overlapping rolling windows and dependent returns violate assumptions behind the standard reference distribution. Treat it as a diagnostic, not a reliable significance claim. Better forecast evaluation requires prespecified holdout data, benchmark models, and dependence-aware uncertainty methods.

## Decade comparison

Selected decade summaries from the current snapshot:

| Period | Observations | Annualized volatility | Excess kurtosis | ACF lag 1, absolute returns |
|---|---:|---:|---:|---:|
| 1930–1939 | 2,988 | 27.74% | 6.26 | 0.189 |
| 1970–1979 | 2,526 | 13.29% | 2.52 | 0.220 |
| 2000–2009 | 2,515 | 22.30% | 6.83 | 0.230 |
| 2010–2019 | 2,516 | 15.21% | 4.37 | 0.204 |
| 2020–2026-10-30 | 1,717 | 20.67% | 12.88 | 0.352 |

These statistics show why whole-history averages can hide major changes in market behavior. The current decade is incomplete; calendar bins have unequal lengths; and the ACFs and moments have sampling uncertainty. This is an exploratory comparison, not a formal structural-break or regime-switching test.

The squared-return Ljung–Box statistic is elevated in every decade in this snapshot, and lag-one absolute-return autocorrelation is positive in each decade (approximately 0.138–0.597). This suggests the full-sample volatility-dependence signal is not driven by only one decade. The 1920s group is partial, the current decade is partial, decade tests are repeated exploratory diagnostics, and their asymptotic p-values are sensitive to heavy tails. Do not interpret them as calibrated probabilities of a future event.

## Reproduce

```bash
python3 python-research/fetch_french_factors.py
python3 python-research/analyze_market_returns.py
python3 -m unittest discover -s python-research/tests -v
```
