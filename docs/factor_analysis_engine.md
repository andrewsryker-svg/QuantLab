# QuantLab Factor Analysis Engine

This document describes the daily CAPM and Fama/French regression tools, their data, and the limits of their statistical interpretation. The implementation uses only the Python standard library at runtime.

## Models and equations

For each trading date, the dependent variable is the selected portfolio's simple return less the source's daily risk-free return:

\[
y_t = R_{p,t} - RF_t.
\]

CAPM estimates

\[
y_t = \alpha + \beta_M(MKT-RF)_t + \epsilon_t.
\]

The three-factor model adds the size and value factors:

\[
y_t = \alpha + \beta_M(MKT-RF)_t + \beta_S SMB_t + \beta_H HML_t + \epsilon_t.
\]

The five-factor model adds profitability and investment:

\[
y_t = \alpha + \beta_M(MKT-RF)_t + \beta_S SMB_t + \beta_H HML_t + \beta_R RMW_t + \beta_C CMA_t + \epsilon_t.
\]

The engine minimizes the residual sum of squares using column-pivoted Householder QR. It does not solve the normal equations. A rank-deficient design, non-finite value, inconsistent dimensions, or a sample too small to estimate residual variance raises an error. By default, coefficient standard errors use the conventional covariance \(\hat\sigma^2(X'X)^{-1}\), where \(\hat\sigma^2=SSE/(n-k)\), computed from the QR factorization. Two-sided p-values use the Student-t distribution with \(n-k\) residual degrees of freedom. With an intercept, \(R^2=1-SSE/\sum_t(y_t-\bar y)^2\), and adjusted \(R^2=1-(1-R^2)(n-1)/(n-k)\).

`OLSResult.covariance_matrix` is an immutable `p × p` tuple-of-tuples for the selected inference method. Its row and column order matches `OLSResult.estimates` exactly: intercept first when included, followed by predictors in `predictor_names` order. Entry `(i, j)` estimates covariance between coefficients `i` and `j`; diagonal `(i, i)` is the coefficient variance and equals that estimate's `standard_error ** 2` up to floating-point rounding. The off-diagonal entries describe estimated joint coefficient uncertainty. The matrix is computed in the original coefficient order after QR column pivoting is undone.

### Newey-West HAC inference

Pass `covariance="hac"` to `ols` or `--covariance hac` to a runner. The covariance uses the Bartlett kernel and Newey-West weighting:

\[
\widehat{\mathrm{Var}}(\hat\beta)=B\widehat{S}B,\quad B=(X'X)^{-1},\quad g_t=x_t\hat\epsilon_t,
\]

\[
\widehat{S}=\sum_{t=1}^n g_tg_t' + \sum_{\ell=1}^L\left(1-\frac{\ell}{L+1}\right)\sum_{t=\ell+1}^n\left(g_tg_{t-\ell}'+g_{t-\ell}g_t'\right).
\]

The implementation applies the common finite-sample multiplier \(n/(n-k)\) to \(\widehat S\) by default; set `hac_small_sample_correction=False` in `ols` to disable it. An explicit `hac_lags=L` uses lags 0 through L (lag zero is heteroskedasticity-robust without serial covariance terms). With no explicit lag, the Newey-West rule-of-thumb bandwidth is \(L=\lfloor4(n/100)^{2/9}\rfloor\), capped at \(n-1\). HAC standard errors use the same coefficient/score estimates as OLS, and t-statistics are coefficient divided by HAC standard error. HAC p-values use the two-sided asymptotic standard-normal reference; classical mode retains Student-t p-values. HAC is asymptotic and requires a suitable weak-dependence/stationarity approximation. It does not fix misspecification, endogeneity, structural breaks, or small-sample inference. `OLSResult.covariance_matrix` returns the full sandwich covariance \(B\widehat S B\) in either mode; HAC changes the estimated coefficient uncertainty, not the OLS coefficient estimates.

The intercept is alpha; factor coefficients are estimated loadings (betas). A p-value tests a zero coefficient under the selected covariance and reference-distribution assumptions. A small p-value is not evidence of causality, a profitable strategy, or a reliable future return. If a p-value is too small for IEEE double precision, the report marks it as numerically underflowed rather than presenting the displayed zero as exact.

## Data and provenance

The project uses the [Kenneth R. French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html), with its [daily three-factor archive](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_daily_TXT.zip), distinct [daily five-factor archive](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_5_Factors_2x3_daily_TXT.zip), and [daily 25 size/book-to-market portfolio archive](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/25_Portfolios_5x5_Daily_TXT.zip). The official five-factor page describes construction of the 2x3 factors from size, book-to-market, operating profitability, and investment sorts: [factor construction](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/f-f_5_factors_2x3.html).

The FF3 archive contains Mkt-RF, SMB, HML, and RF. It does **not** supply RMW or CMA. The five-factor mode therefore downloads and validates the separate archive with the six required columns: Mkt-RF, SMB, HML, RMW, CMA, RF. Source values are percentages; readers convert them to decimal daily returns. The 25-portfolio archive is parsed by the existing validated reader in `analyze_market_returns.py`. Portfolio index 24 is the value-weighted Big/High (largest size, highest book-to-market) portfolio; the command accepts any index from 0 through 24.

The readers require strictly increasing dates and reject malformed/non-finite rows and source missing-value sentinels. Portfolio rows containing a missing portfolio return are skipped by the established parser. The regression pipeline inner-joins portfolio and factor dates, uses the matched factor row's RF to form portfolio excess returns, and preserves chronological order. The data files are local and ignored by Git; JSON manifests are tracked and record source URL, retrieval timestamp, byte size, schema/units, and SHA-256. A source can revise history, so matching the manifest hash is necessary to reproduce the exact snapshot.

## Run the models

Fetch or refresh the inputs (the scripts write local archives and provenance manifests):

```bash
python3 python-research/fetch_french_25_portfolios.py
python3 python-research/fetch_french_factors.py
python3 python-research/fetch_french_five_factors.py
```

Fit CAPM and FF3 on the shared FF3/portfolio date range:

```bash
python3 python-research/run_factor_models.py --factor-set ff3 --portfolio 24 --output work/capm_ff3.json
```

Fit CAPM, FF3, and FF5 on the FF5/portfolio date range:

```bash
python3 python-research/run_factor_models.py --factor-set ff5 --portfolio 24 --output work/capm_ff5.json
```

Use HAC errors with a chosen maximum lag, or omit `--hac-lags` to use the documented rule of thumb:

```bash
python3 python-research/run_factor_models.py --factor-set ff5 --portfolio 24 --covariance hac --hac-lags 5 --output work/capm_ff5_hac.json
```

The default holdout is a chronological 70/30 split. Coefficients are fit on the first 70% only and held fixed for the final 30%. Holdout RMSE is the square root of mean squared prediction error. Holdout R-squared compares prediction SSE with a baseline that predicts the training-period mean for every test observation. No random shuffle or test-period refitting is used. Reports include full-sample fit, coefficient standard errors and p-values, residual Durbin-Watson and Ljung-Box diagnostics, and train/test dates and scores.

### Rolling factor regression

`rolling_window_analysis(days, y, x, ...)` reuses the same OLS and HAC engine for a sequence of fixed-length, trailing regressions. Its inputs must already be date-aligned: `days` are strictly increasing matched dates, `y` is the portfolio excess-return series, and rows of `x` contain the selected factors in the same order. The existing `run_factor_models.py` workflow performs this alignment and excess-return construction before invoking the rolling engine.

For a forecast/evaluation index `t`, each fit uses exactly the preceding `window` matched observations, `[t-window, t)`. The fitted window ends on `days[t-1]`; `days[t]` is excluded and is used only for the existing next-observation prediction/error metrics. `step` selects evaluation dates and does not reduce the observations in any fit. Each output record includes `window_start`, `window_end`, the compatibility fields `training_start` and `training_end`, `forecast_date`, the observation count, R-squared, adjusted R-squared, inference settings, and the complete named coefficient estimates. Each estimate contains alpha or factor coefficient, standard error, statistic, and p-value. `--output` writes the structured results as JSON under the report's `rolling_window` key.

The `window` is measured in matched observations, not calendar days. It must be at least the number of fitted coefficients plus one residual degree of freedom (for example, at least seven rows for FF5 with an intercept), and shorter than the sample so a later evaluation observation exists. A larger window usually produces smoother, slower-moving estimates; a smaller window responds more quickly but uses fewer observations per regression and can make estimates noisier. The choice should be set before evaluating the sample and reported with results.

Date alignment uses an inner join: dates present in only one input are omitted, never imputed or forward-filled. Both input date sequences must be strictly increasing and unique. Matched rows with malformed or non-finite values are rejected. Thus a missing trading date shortens the matched panel; it does not create a synthetic observation. The generic rolling API also rejects unequal array lengths, non-increasing dates, non-finite values, invalid steps/windows, and HAC lag values that are not smaller than the per-window observation count.

Pass `covariance="classical"` or `--covariance classical` for conventional per-window OLS inference, or choose HAC with `--covariance hac`. An explicit `--hac-lags L` applies that maximum lag within every window and requires `0 <= L < window`; if omitted, the existing Newey-West rule of thumb selects the lag from the fixed window length. These choices change standard errors, statistics, and p-values, not the OLS coefficient estimates. Classical inference assumes independent, homoskedastic errors; HAC uses the documented Bartlett kernel, correction, and asymptotic normal reference in [Newey-West HAC inference](#newey-west-hac-inference).

The coefficient stability summary reports mean, sample standard deviation, minimum, maximum, first estimate, last estimate, net change (last minus first), range, and sign changes for each coefficient. These are descriptive summaries of the estimated coefficient path, not forecasts of future factor exposures or formal structural-break tests. Adjacent windows overlap and their estimates are dependent; the summary does not provide a confidence interval for the path or adjust for repeated comparisons.

Example: five-year daily windows, approximately one-year spacing, FF5 with HAC inference and five lags:

```bash
python3 python-research/run_factor_models.py \
  --factor-set ff5 --portfolio 24 \
  --rolling-window 1260 --rolling-step 252 \
  --covariance hac --hac-lags 5 \
  --output work/ff5_rolling_big_high.json
```

The FF3 mode emits rolling CAPM and FF3 models; FF5 mode emits CAPM, FF3, and FF5. The historical sample in `work/quantlab_rolling_ff5.json` is a descriptive example, not evidence that past factor exposures predict future exposures or returns.

### All 25 portfolios

The `run_factor_universe.py` command produces one CSV row for each portfolio/model combination and a JSON provenance sidecar. Full-sample fit statistics are descriptive; the separate holdout coefficients are fitted only on the chronological training prefix.

```bash
python3 python-research/run_factor_universe.py --factor-set ff5 --output work/factor_universe_ff5.csv
```

The current snapshot run generated `work/factor_universe_ff5.csv` with 75 rows over 25 portfolios, CAPM/FF3/FF5, and 15,940 common dates from 1963-07-01 to 2026-10-30. On this snapshot, across portfolios, mean full-sample R-squared was 0.7409 (CAPM), 0.9054 (FF3), and 0.9090 (FF5); mean chronological holdout R-squared against each training mean was 0.7425, 0.9249, and 0.9279. Median holdout RMSE was 0.008276, 0.004166, and 0.004092 daily decimal return, respectively. These are averages/medians of 25 related portfolios from one data provider, not independent replications or evidence of investment profitability.

Run the complete Python test suite with:

```bash
python3 -m unittest discover -s python-research/tests -v
```

### Independent reference check

The production implementation has no NumPy/SciPy dependency. An additional test compares the OLS coefficients, standard errors, t-statistics, and p-values with an independent NumPy least-squares plus SciPy Student-t reference when SciPy is installed. It skips cleanly otherwise. To run that check in an isolated target:

```bash
python3 -m pip install --target /tmp/quantlab-scipy-reference scipy==1.13.1
PYTHONPATH=/tmp/quantlab-scipy-reference python3 -m unittest discover -s python-research/tests -v
```

The reference comparison was also run on the fetched historical FF3 and FF5 samples. Across CAPM and the corresponding full factor models, maximum absolute differences were below 2.1e-15 for coefficients, 8.8e-18 for standard errors, and 8.8e-12 for p-values. These checks validate this implementation against SciPy for the stated data and calculations; they do not validate the factor source's economic construction or the regression assumptions.

The HAC calculation has a separate optional test against Statsmodels' `OLS.fit(cov_type="HAC")`, including Bartlett weights, the same explicit lag, the finite-sample correction, standard errors, asymptotic normal statistics, and p-values. On the full 15,940-row historical FF5 sample at lag 5, maximum absolute differences versus Statsmodels were 2.57e-16 for standard errors, 5.38e-12 for standardized statistics, and 3.25e-12 for p-values. To run the independent HAC check:

```bash
python3 -m pip install --target /tmp/quantlab-statsmodels statsmodels==0.14.4
PYTHONPATH=/tmp/quantlab-statsmodels python3 -m unittest discover -s python-research/tests -v
```

The default standard-library-only suite skips the SciPy and Statsmodels comparisons when those packages are not installed. The expanded HAC reference test compares the complete coefficient covariance matrix, coefficient estimates, standard errors, z statistics, and p-values for heteroskedastic, serially correlated, and combined synthetic samples. It uses Statsmodels' Bartlett HAC estimator, explicit maximum lags, the same `n/(n-k)` correction setting, and `use_t=False` to match the engine's asymptotic normal p-values. Run the focused factor tests with:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s python-research/tests -p 'test_factor_regression.py' -v
```

For the covariance-matrix expansion verification run, NumPy and Statsmodels were not installed. Installing `statsmodels==0.14.4` from the configured package index failed because the package index was unreachable from this environment. Therefore the new full-matrix independent comparison was explicitly skipped and remains incomplete here. Previously recorded Statsmodels comparisons above predate the exposed covariance matrix and do not verify this new result field.

## Snapshot experiment and interpretation

For the retrieved snapshot (FF5 SHA-256 `793d56703fa2548211a23413e24867ec2be8e4b0a0855bd376a47b396c589fcc`), the index-24 Big/High portfolio has 15,940 matched daily observations from 1963-07-01 through 2026-10-30. The final 4,782 dates (2007-10-29 through 2026-10-30) are held out after training through 2007-10-26.

| Model | Full-sample R-squared | Holdout RMSE (daily decimal return) | Holdout R-squared vs training mean |
|---|---:|---:|---:|
| CAPM | 0.6598 | 0.01144 | 0.6491 |
| FF3 | 0.8427 | 0.00633 | 0.8926 |
| FF5 | 0.8524 | 0.00601 | 0.9031 |

On this one portfolio and split, FF5 reduces holdout RMSE relative to FF3 by about 5%. This is a descriptive benchmark result, not evidence that FF5 will outperform on another portfolio, period, or investment decision. The holdout is a single, long regime-mixed period; models are not retuned during it. All models use factors from the same source library, and the FF5 model has more parameters. The result does not test transaction costs, portfolio implementation, multiple testing, or economic utility.

## Assumptions and limits

- Classical standard errors and p-values assume a correctly specified linear conditional mean and independent, homoskedastic, normally distributed errors for exact finite-sample t inference. HAC allows conditional heteroskedasticity and weak autocorrelation through the chosen lag under large-sample regularity conditions, but is not reliable automatically for every sample or lag choice. Daily returns may also be heavy-tailed, nonstationary, or structurally unstable. Durbin-Watson and Ljung-Box are screening diagnostics, not corrections.
- Alpha is an intercept relative to the chosen factors and sample. It is not a guaranteed return or causal effect.
- An inner join removes dates unavailable in either source. Missing dates are not imputed. The selected dependent-variable portfolio is value-weighted and returns are simple, not log, returns.
- The fixed 70/30 holdout estimates one parameter vector. Rolling analysis refits trailing windows and reports coefficient variation, but neither workflow by itself corrects for repeated model/portfolio selection or provides structural-break inference.
- The factors and portfolio are from one provider. A separate vendor/data construction is needed for a source-independent replication.
- Current reports describe this snapshot only. Refreshing source data changes sample endpoints, coefficients, significance, fit, and hash.
