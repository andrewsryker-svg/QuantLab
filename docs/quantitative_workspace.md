# Quantitative research workspace

The unified QuantLab site has separate Quantitative Research and Intelligence Research navigation within one authenticated application. The original standalone quantitative dashboard also uses the same markup, chart module and Python research functions. A scoped web component shares the layout without an iframe. Quantitative calculations never consume intelligence analyses or change a portfolio without an explicit user input.

## Inventory and workflow

| Section | Original research capabilities now available in the unified site |
| --- | --- |
| Overview | Compounded growth, selected model and allocation, annualized volatility, drawdown, historical and Gaussian 95%/99% tail measures. Calculate a portfolio in Portfolio Construction to populate the research views. |
| Monte Carlo Simulations | Initial value, annual drift and volatility, horizon in years, number of paths, steps and a seed. Displays mean, theoretical mean, median, 5th-to-95th percentile, example paths and the terminal distribution. Select a path and inspect values with the step slider. |
| Portfolio Construction | Twenty-five French size and book-to-market portfolios, explicit long-only weights, daily rebalancing or buy-and-hold, and side-by-side policy comparison. |
| Portfolio Optimization | Global minimum variance, mean variance, target return and maximum Sharpe, per-asset bounds, risk aversion, target and risk-free rate, efficient frontier and selected allocations. |
| Risk Analysis | Annualized and daily volatility, maximum drawdown, sample covariance and correlation, historical and Gaussian VaR and Expected Shortfall, and marginal, component and percentage risk contributions. |
| Factor Models | CAPM, FF3 and FF5, coefficients, standard errors, p-values, fit statistics, rolling coefficients, return attribution and actual versus estimated returns. |
| Backtesting | Prior-only historical VaR breach coverage and dates, plus the optimizer's chronological evaluation against equal-weight and custom benchmarks. |

Choose holdings and weights in Portfolio Construction, choose a factor model and calculate. Portfolio Optimization uses those selected holdings and independent custom benchmark weights. The plotted frontier connects only contiguous successful points. The historical dashboard's information is available in both entry points, with Backtesting separated into its own view.

## Monte Carlo engine

The browser sends decimals, not percentages. As an example, annual volatility of 20% is entered as `0.20`. The API supports 1–20,000 paths, 1–252 steps, positive initial value and horizon, nonnegative volatility, and an integer seed from zero through 2⁵³−1. The hosted endpoint additionally bounds price, cumulative drift and scaled volatility to avoid numerically unstable inputs. It rejects unexpected request fields.

The server invokes the existing C++ executable as `quantlab --dashboard-json S0 MU SIGMA T N SEED STEPS` with a fixed executable and argument list. The engine returns up to 12 illustrative paths and a separate terminal sample of the requested size. The terminal histogram is a visualization of those C++ values. The same executable and parameters reproduce the output. Different compiler and library builds can differ. GBM assumes constant drift and volatility and does not model jumps or predict investment outcomes.

## Architecture and API

- `GET /api/v1/quant/assets` exposes available asset labels and data readiness to viewers.
- `POST /api/v1/quant/research` returns portfolio, factor, attribution and risk results.
- `POST /api/v1/quant/compare` compares daily rebalancing with buy-and-hold.
- `POST /api/v1/quant/optimize` returns allocations, frontier and chronological benchmark metrics.
- `POST /api/v1/quant/monte-carlo` runs C++ and returns seeded paths and terminal statistics.

POST operations require researcher access or higher. FastAPI validates typed bodies and uses separate nonblocking process-local slots for historical calculations and C++ work. The C++ subprocess has a 45-second timeout. Requests exceeding the slot capacity receive a busy response. The browser shows status while requests run. It does not claim progress percentages. The same Auth0 token and FastAPI subject role map protect both research areas.

## Data and interpretation

The historical calculations read the existing daily French Library size/book-to-market and FF5 ZIP snapshots. Source dates, existing manifests and return conventions remain unchanged. Use `QUANTLAB_MARKET_DATA_DIR` for another approved local snapshot directory. Without snapshots, the browser can still run the simulator. For local archives, follow the dataset-fetch instructions in the [README](../README.md). Verify the source's terms before redistributing archives.

The optimizer fits on the first 70% of matched dates and evaluates frozen allocations on the remaining 30%. Equal-weight and custom comparisons use the same dates and daily rebalancing. No commissions, slippage, taxes or market impact are modeled. Historical fitting and repeated strategy selection can overfit. VaR coverage uses only prior observations for each evaluation. Factor attribution applies exposures to observed factor returns in the evaluation period and is retrospective. These arithmetic contributions are distinct from compounded portfolio wealth.

## Run and verify locally

Build C++ with `cmake -S . -B build && cmake --build build`. Install the API and numerical dependencies into the project environment using `requirements-api.txt` and `requirements-optimization.txt`. Follow the [frontend guide](frontend.md) to start the local fixture at port 8766. Its researcher or reviewer token can run quantitative operations. Set `QUANTLAB_ENGINE` only if the executable lives outside the default build directory. The localhost standalone dashboard still starts with `.venv/bin/python python-research/dashboard_server.py` on port 8765.

Run the Python suite and CTest, then package static files with `sh web/build.sh /tmp/quantlab-unified-dist` using a fresh destination. Integration tests compare API responses with direct engine and Python calculations, check fixed-seed repeatability and validation, and test whether a running simulation leaves the archive responsive.

## Render image

The existing Blueprint continues to use the shared Dockerfile. The image adds the C++20 engine, runs CTest in the compiler stage, and installs pinned NumPy and SciPy. CPU-heavy numerical libraries run with one thread by default. Runtime limits and access controls apply in the web process. The image does not copy any local archive, credentials or raw data.

For the hosted pilot, keep `QUANTLAB_FETCH_FRENCH_DATA=0` and leave `QUANTLAB_MARKET_DATA_DIR` unset. The [official French Data Library usage statement](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html) prohibits data redistribution, including in distributed software; all three snapshots and source series stay local. The hosted demo can use Monte Carlo and the empty intelligence archive. Synthetic market fixtures are independent, but cannot be shown publicly under the existing French-source label. A separately authorized, accurately labeled synthetic or expressly licensed data mode is required before enabling hosted historical research. See [market data rights](hosted_pilot_checklist.md#e-market-data-rights-and-permitted-demo-scope).
