# QuantLab

The [QuantLab Intelligence design and local archive guide](docs/intelligence_architecture.md) covers Federal Register backfill, evidence history, policy timelines, AI analysis and review, and local archive search. The deterministic mock provider runs without credentials. See the [hosted architecture](docs/hosted_architecture.md) and [deployment roadmap](docs/deployment_roadmap.md) for the proposed cloud setup.

The intelligence CLI uses SQLite by default. The optional PostgreSQL backend and SQLite import are documented in the [archive setup and migration guide](docs/hosted_architecture.md#local-postgresql-setup-and-archive-import).

For the local authenticated API, install `requirements-api.txt`, configure the identity issuer and role map, and run `PYTHONPATH=python-research python3 -m uvicorn intelligence.api:create_app --factory --host 127.0.0.1 --port 8766 --no-proxy-headers --no-access-log`. This API and the authenticated fixture use the same port, so run one at a time. See the [API guide](docs/api.md).

QuantLab is an open-source quantitative research project for exploring financial models with clear mathematics, reproducible experiments, and carefully tested code. It is intended as both an educational portfolio project and a useful personal research tool.

QuantLab combines a C++20 Monte Carlo engine with Python tools for factor regression, portfolio construction, historical risk, tail-risk analysis, and performance attribution. The local dashboard provides an interactive interface to these research modules. The simulations and historical estimates are research tools, not market forecasts or investment advice.

## Current capabilities

- Simulates a configurable number of terminal prices with a reproducible seed.
- Simulates complete GBM paths with a configurable number of steps.
- Reports the sample mean, median, 5th and 95th percentiles, and fraction of outcomes above the starting price.
- Prints the analytical expected terminal price for comparison.
- Checks deterministic, statistical, reproducibility, and invalid-input behavior.
- Builds dated portfolios from the French Library's 25 size/book-to-market return series.
- Calculates covariance, realized volatility, drawdowns, VaR, Expected Shortfall, and volatility contributions.
- Fits CAPM, Fama-French 3-factor and 5-factor models, including rolling exposure and return attribution tools.
- Provides CLI research workflows and an interactive local dashboard, implemented with Python's standard library and browser-native charts.

The terminal-price API is useful for distribution statistics without storing intermediate values. The path API returns each simulation as `steps + 1` prices, including the initial value at time zero. The research layer and dashboard reuse this engine alongside the Python analytics.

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

## Standalone data explorer

Build the self-contained QuantLab workspace from the bundled French daily factor archive:

```bash
python3 python-research/build_dashboard.py
open work/quantlab_dashboard.html
```

This optional generated HTML workspace provides a multi-variable data explorer and historical risk benchmark view. A browser-local CSV can be opened without uploading it. Its legacy GBM panel is retained for exploration; its JavaScript simulation uses a different seeded random-number generator from the C++ engine. For quantitative research and reproducible C++ simulations, use the local research dashboard below.

## Intelligence web workspace

Run the local signed-token fixture with `PYTHONPATH=python-research:python-research/tests .venv/bin/python web/dev_fixture.py` after installing `requirements-api.txt`. Open [the intelligence workspace](http://127.0.0.1:8766). See the [frontend guide](docs/frontend.md) for archive connectivity, authentication, testing and packaging.

## Interactive research dashboard

To run portfolio optimization, create a local environment with Python 3.9 and install the pinned numerical dependencies:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-optimization.txt
```

The existing research tools continue to work with the standard library. Statsmodels is a separate optional dependency for the independent HAC reference check and is not installed by these requirements.

Launch the dashboard with `.venv/bin/python python-research/dashboard_server.py` to use portfolio optimization. Select holdings in Portfolio Builder, then use Portfolio Optimization to set bounds and an objective and inspect the training estimate, frontier and chronological holdout. See [portfolio optimization methods and assumptions](docs/portfolio_engine.md#portfolio-optimization).

QuantLab now includes a local research application that calls the existing Python analytics and C++ Monte Carlo engine. It uses the bundled self-contained HTML/CSS/JavaScript interface and Python's standard-library HTTP server; no third-party dashboard or plotting packages are required. The dashboard supports French Library 25 size/book-to-market portfolio construction with explicit weights and rebalancing, historical risk and covariance analysis, CAPM/FF3/FF5 fit and attribution, rolling exposures, and C++ GBM simulation. The Monte Carlo samples are generated by the C++ engine; Python serves and formats its JSON output.

Build the C++ executable and launch the local dashboard:

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build
python3 python-research/dashboard_server.py
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). The server binds only to the local loopback interface. Download the French daily portfolio and factor archives first if they are absent; fetch commands are listed in the research sections above. The dashboard uses the existing local provenance snapshots and does not write reports or raw data into the repository.

The builder currently selects from the 25 published value-weighted size/book-to-market portfolio series, not individual securities. Weights are validated and never silently normalized. Return panels use common dates. Risk statistics are historical estimates; the parametric VaR/ES assumes Gaussian returns. Attribution presents retrospective full-sample or fixed chronological holdout analysis, and arithmetic contribution sums are not compounded returns. The Monte Carlo tab runs the C++ GBM model with a visible seed; seeded output reproducibility depends on the compiler's C++ standard-library random implementation. Factor reference checks against SciPy and Statsmodels remain optional and are skipped when those packages are unavailable. See [portfolio engine details](docs/portfolio_engine.md) and [factor model details](docs/factor_analysis_engine.md).

Architecture: `dashboard.html` handles controls and charts, `dashboard_server.py` loads the existing local archives and invokes portfolio, risk, tail-risk, regression, and attribution APIs, while `cpp-engine` remains responsible for Monte Carlo paths and terminal samples. Existing command-line research workflows remain available and unchanged.

Visual walkthrough: the top navigation moves between **Overview**, **Portfolio Builder**, **Risk Analysis**, **Factor Analysis**, and **Monte Carlo**. The overview pairs a compounded wealth curve with volatility, drawdown, and VaR/ES cards. Risk and factor pages pair labeled tables with dated charts; the Monte Carlo page puts its parameter controls above C++-generated paths and a terminal-price histogram.

## Render intelligence pilot

See the [deployment runbook](docs/render_deployment.md) for the proposed Blueprint, local and hosted verification, environment configuration, and approved archive migration.

## Unified quantitative research

The authenticated intelligence website now also includes the [quantitative workspace](docs/quantitative_workspace.md), with C++ simulations, portfolio construction and optimization, factor models, risk and backtesting. Use the existing local fixture on port 8766 to explore both workspaces together.

The [release readiness report](docs/release_readiness.md) records the local verification and the remaining Linux, Auth0 and Render gates.
