# QuantLab — Development Handoff

**Current status:** C++20 GBM engine with terminal-price and multi-step path APIs, CLI, CMake/CTest build, automated tests, and an independent Python moment check. CMake 4.5.1 build and CTest have been verified.

## Mission

QuantLab is an educational and personal quantitative research platform. Keep the math explicit, the numerical engine reproducible, and each new layer purposeful. The current model is hypothetical and should not be described as a market forecast.

## Repository

```text
CMakeLists.txt
README.md
cpp-engine/
  include/monte_carlo.h
  src/main.cpp
  src/monte_carlo.cpp
  tests/test_monte_carlo.cpp
docs/CODEX_HANDOFF.md
python-research/
data/
```

## Implemented model

`quantlab::simulate_terminal_prices` simulates terminal values using GBM:

`S_T = S_0 exp((mu - 0.5 sigma^2)T + sigma sqrt(T) Z)`, with `Z ~ N(0,1)`.

Defaults: initial price 100, drift 0.05/year, volatility 0.20/year, horizon 1 year, 100,000 simulations, seed 42. Analytical expected price is `S_0 exp(mu T)`. The CLI sorts the terminal samples and selects order statistics at `floor(p * (N-1))` for its reported percentiles; this is a simple empirical quantile convention, not interpolation.

`quantlab::simulate_price_paths(config, steps)` returns `simulations` vectors with `steps + 1` prices each, including `S_0` at index zero. It uses `dt = T / steps` and a fresh standard normal shock at each step. Summed log increments yield the same theoretical terminal distribution as the terminal-only API. The path API rejects zero steps. Path output consumes memory proportional to `simulations * (steps + 1)`, so use terminal-only simulation when intermediate values are not needed.

Both simulation APIs throw `std::invalid_argument` for invalid settings, and `std::overflow_error` when a computed price is non-finite or nonpositive in floating-point arithmetic.

## Tests

`cpp-engine/tests/test_monte_carlo.cpp` checks terminal zero volatility, mean and variance within six theoretical standard errors, same-seed reproducibility, zero horizon, path shape and deterministic behavior, path terminal mean, path reproducibility and step validation, computed overflow, and representative invalid configurations. Explicit checks are used so `NDEBUG` cannot disable the tests.

## Build and verification

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build
ctest --test-dir build --output-on-failure
```

A direct `clang++ -std=c++20` fallback is documented in the root README. Keep generated build products in `build/` or `/tmp`; do not commit binaries.

## Python research status

`python-research/analyze_market_returns.py` parses the daily Fama/French factor archive using only the Python standard library. Its descriptive study includes distribution summaries, historical VaR/ES, rolling historical risk, a prior-only rolling VaR backtest, dependence diagnostics, decade summaries, and a circular moving-block bootstrap volatility interval. `python-research/tests/test_market_returns.py` covers archive validation, statistical helpers, bootstrap reproducibility, VaR logic, and chronological holdout leakage checks.

The 70/30 chronological VaR holdout compares three 95% one-day VaR rules: fixed empirical training quantile, expanding empirical quantile, and Gaussian EWMA. EWMA assumes zero conditional mean, initializes variance with training mean squared return, uses fixed lambda 0.94, and updates only after scoring a return: `v[t+1] = lambda*v[t] + (1-lambda)*r[t]^2`. With the local 1926-07-01 to 2026-10-30 archive (26,360 observations), the holdout has 18,452 training and 7,908 evaluation observations. Exception rates were 8.37% fixed historical, 7.32% expanding historical, and 5.82% EWMA against a nominal 5%. This single split is descriptive and does not establish model superiority or investment profitability.

## Factor analysis engine

`python-research/factor_regression.py` implements reusable OLS with a column-pivoted Householder QR solver, conventional coefficient standard errors and Student-t p-values, fit statistics, a separate daily FF5 parser, date alignment, and chronological holdout evaluation. `python-research/run_factor_models.py` runs CAPM and FF3 with the existing FF3/25-portfolio readers, or CAPM/FF3/FF5 with the separate official FF5 archive. `python-research/fetch_french_five_factors.py` downloads that six-column archive and records its SHA-256 and provenance manifest; the FF3 source is not treated as containing RMW or CMA. See [factor_analysis_engine.md](factor_analysis_engine.md) for equations, assumptions, data provenance, a reproducible snapshot experiment, and limitations.

The factor pipeline supports classical OLS inference and Newey-West/Bartlett HAC covariance with configurable or rule-of-thumb lags, finite-sample correction, and asymptotic normal p-values. Rolling factor regressions reuse the date-alignment and OLS/HAC components; each trailing fit uses only earlier matched observations and reports window boundaries, per-window estimates and fit statistics, plus descriptive first/last coefficient changes. The CLI emits CAPM/FF3 rolling output in FF3 mode and CAPM/FF3/FF5 in FF5 mode. Missing dates are inner-joined without imputation; invalid matched values and non-increasing dates are rejected. The universe runner evaluates all 25 portfolios with common chronological holdouts. Optional SciPy and Statsmodels reference tests report explicit skips when dependencies are unavailable. The full-matrix Statsmodels comparison remains unvalidated in environments without NumPy/Statsmodels; HAC does not resolve structural breaks, misspecification, or small-sample problems.

## Local UI

`python-research/build_dashboard.py` builds `work/quantlab_dashboard.html`, a dependency-free local workspace with a multivariable factor explorer, CSV import, risk benchmark view, and browser-side GBM terminal/path simulation. The browser uses the same GBM transition equation but a different seeded PRNG than the C++ engine. Rebuild after refreshing the local archive.

## Next milestone

The analyzer includes a five-block rolling-origin VaR evaluation, circular moving-block bootstrap intervals with 5/10/20/40 block-length sensitivity, and Christoffersen first-order exception-independence/conditional-coverage diagnostics. These are exploratory summaries; their asymptotic p-values are not calibrated for the dependent, heavy-tailed setting. For the factor engine, next add formal structural-break tests, uncertainty intervals for rolling coefficient paths, and replication against a second data provider. Keep the UI small while research interfaces mature. Independent checks should focus on analytical and forecast-evaluation properties, not equality of pseudorandom samples.
