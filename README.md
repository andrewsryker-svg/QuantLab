# QuantLab

QuantLab is an open-source quantitative research project for exploring financial models with clear mathematics, reproducible experiments, and carefully tested code. It is intended as both an educational portfolio project and a useful personal research tool.

The current release is a small C++20 Monte Carlo engine. It simulates terminal asset prices under Geometric Brownian Motion (GBM). It is a mathematical model, not a market forecast or investment advice.

## Current capabilities

- Simulates a configurable number of terminal prices with a reproducible seed.
- Simulates complete GBM paths with a configurable number of steps.
- Reports the sample mean, median, 5th and 95th percentiles, and fraction of outcomes above the starting price.
- Prints the analytical expected terminal price for comparison.
- Checks deterministic, statistical, reproducibility, and invalid-input behavior.

The terminal-price API is useful for distribution statistics without storing intermediate values. The path API returns each simulation as `steps + 1` prices, including the initial value at time zero. Python research and a visualization dashboard are future stages.

## Model

For initial price `S_0`, annual drift `mu`, annual volatility `sigma`, horizon `T`, and standard normal draw `Z`, the engine calculates:

```text
S_T = S_0 * exp((mu - 0.5 * sigma^2) * T + sigma * sqrt(T) * Z)
```

The `-0.5 * sigma^2` term makes the expected terminal price `E[S_T] = S_0 * exp(mu * T)`. Defaults are `S_0 = 100`, `mu = 0.05`, `sigma = 0.20`, `T = 1`, 100,000 simulations, and seed 42. The model’s median is `S_0 * exp((mu - 0.5*sigma^2)*T)`.

For a path with `M` steps, the engine uses `dt = T / M` and applies one independent standard normal shock per step:

```text
S_(t+dt) = S_t * exp((mu - 0.5 * sigma^2) * dt + sigma * sqrt(dt) * Z)
```

`simulate_price_paths(config, M)` returns one vector per simulation, each containing `M + 1` values. The initial value is at index 0; the terminal value is at index `M`. More steps give more time points, while the exact GBM formula keeps the analytical terminal distribution consistent for any positive step count.

Both simulation functions reject invalid settings with `std::invalid_argument`. If finite inputs produce a price that is non-finite or nonpositive in floating-point arithmetic, the engine throws `std::overflow_error` rather than returning an invalid sample.

## Build and run (CMake)

Requires CMake 3.20+ and a C++20 compiler. On macOS, Apple Command Line Tools provide Apple Clang.

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build
./build/quantlab
ctest --test-dir build --output-on-failure
```

To customize parameters, edit the `SimulationConfig` values in `cpp-engine/src/main.cpp` and rebuild. The library API is in `cpp-engine/include/monte_carlo.h`.

## Build and run (direct compiler)

If CMake is not installed, compile with Apple Clang or another C++20 compiler:

```bash
clang++ -std=c++20 -O2 -Wall -Wextra -Wpedantic \
  -Icpp-engine/include \
  cpp-engine/src/main.cpp cpp-engine/src/monte_carlo.cpp \
  -o /tmp/quantlab
/tmp/quantlab

clang++ -std=c++20 -O2 -Wall -Wextra -Wpedantic \
  -Icpp-engine/include \
  cpp-engine/tests/test_monte_carlo.cpp cpp-engine/src/monte_carlo.cpp \
  -o /tmp/quantlab_tests
/tmp/quantlab_tests
```

The tests use explicit checks rather than `assert`, so they remain active in release builds. Statistical tests allow six theoretical standard errors to account for expected Monte Carlo variation; the variance check uses the lognormal fourth moment to estimate its uncertainty. Path checks cover dimensions, initial value, zero-volatility deterministic evolution, reproducibility, step validation, and terminal mean. Extreme finite inputs verify explicit overflow reporting.

## Independent Python check

The standard-library-only research script independently samples the same GBM formula and compares the sample mean and variance with their analytical values:

```bash
python3 python-research/validate_gbm.py
```

Python and C++ use different random number generators, so their exact samples are expected to differ. The comparison is statistical, not draw-by-draw.

## Repository layout

```text
cpp-engine/      C++ model library, CLI, and tests
python-research/ Independent analysis and validation
data/            Local datasets (ignored by Git except data/.gitkeep)
docs/            Project handoff and design notes
```

## Development direction

1. Preserve the tested terminal-price API and path API.
2. Expand independent Python analysis with distribution summaries and plots.
3. Study where historical returns depart from GBM assumptions, using a documented dataset and reproducible methodology.
4. Consider an interactive dashboard after the research layer is stable.

See [docs/CODEX_HANDOFF.md](docs/CODEX_HANDOFF.md) for current implementation details, test coverage, and the next engineering milestone.

## Daily market-return study

The first empirical research workflow uses the daily Fama/French 3-factor archive from the [Kenneth R. French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html). It analyzes `Mkt-RF`, the market excess return, rather than treating that factor as an index price or total market return. Source values are percentages; the analyzer converts them to decimal simple returns before calculating statistics.

Fetch a local snapshot and provenance manifest, then analyze it:

```bash
python3 python-research/fetch_french_factors.py
python3 python-research/analyze_market_returns.py
python3 -m unittest discover -s python-research/tests -v
```

The report includes daily and conventionally annualized mean/volatility, moment skewness and excess kurtosis, interpolated quantiles, historical VaR/Expected Shortfall, rolling 252-day historical risk, a prior-only rolling VaR exception count and Kupiec coverage diagnostic, a 70/30 chronological VaR holdout, and a five-fold rolling-origin evaluation comparing historical quantiles with a zero-mean Gaussian EWMA benchmark. It also reports lag-one autocorrelation for raw, absolute, and squared market returns, Ljung–Box diagnostics on squared returns, summaries and correlations for all three factors, rolling 21-day volatility quantiles, and calendar-decade comparisons. Dependence tests are exploratory asymptotic diagnostics; heavy tails affect their calibration. Decade groups are not formal regime tests. Risk measures are backward-looking estimates on market excess returns, not portfolio loss forecasts. The EWMA comparisons use a fixed 0.94 decay factor and do not establish investment performance. Raw data and provenance are kept under `data/`, which is ignored by Git; the manifest records the source URL, retrieval time, archive hash, and units. Verify current source terms before redistributing downloaded data.

This factor file is a research return series; it is not OHLCV data for individual securities. The source notes that its daily history starts in 1926 and that the CRSP input format changed in the January 2025 release. See the [factor construction notes](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/f-f_factors.html). The current downloaded snapshot ends October 30, 2026, so results do not cover later dates.

To write a machine-readable report locally without printing it to the terminal:

```bash
python3 python-research/analyze_market_returns.py --output work/market_returns_report.json
```

The VaR implementation cross-check and second-dataset study can be reproduced with:

```bash
python3 python-research/fetch_french_25_portfolios.py
python3 python-research/compare_var_research.py
```

See [the validation study](docs/var_validation_study.md) for provenance, results, assumptions, and limitations. Both downloaded archives remain local and are ignored by Git.

## Local research interface

Build the self-contained QuantLab workspace from the bundled French daily factor archive:

```bash
python3 python-research/build_dashboard.py
open work/quantlab_dashboard.html
```

The interface has a multi-variable data explorer, historical risk benchmark view, and interactive GBM Monte Carlo lab. The data explorer can also open a local CSV file in your browser; files are read locally and are not uploaded. CSV columns should include numeric variables and optionally a date column. Its correlation matrix shows up to 12 selected variables at once. The browser Monte Carlo lab uses the same GBM equation as the C++ engine but a different seeded random-number generator, so its samples differ from C++ outputs.
