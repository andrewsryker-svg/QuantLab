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

## Next milestone

Expand the Python research layer with distribution summaries and plots, then consider a dashboard after the numerical interfaces are stable. Keep independent checks focused on analytical properties, not equality of pseudorandom samples.
