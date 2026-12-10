#!/usr/bin/env python3
"""Independent, dependency-free validation of QuantLab's GBM moments.

This script uses Python's random module rather than the C++ implementation or
NumPy. It checks that sampled GBM terminal prices have mean and variance close
to their analytical values; results are estimates, so six standard errors are
allowed. This is a model validation exercise, not a market forecast.
"""

from __future__ import annotations

import math
import random


def simulate_terminal_prices(
    *,
    initial_price: float,
    drift: float,
    volatility: float,
    time_horizon: float,
    simulations: int,
    seed: int,
) -> list[float]:
    """Generate terminal GBM prices independently using Python's PRNG."""
    rng = random.Random(seed)
    drift_term = (drift - 0.5 * volatility * volatility) * time_horizon
    diffusion_scale = volatility * math.sqrt(time_horizon)
    return [
        initial_price * math.exp(drift_term + diffusion_scale * rng.gauss(0.0, 1.0))
        for _ in range(simulations)
    ]


def validate_moments() -> None:
    initial_price = 100.0
    drift = 0.05
    volatility = 0.20
    time_horizon = 1.0
    simulations = 100_000

    prices = simulate_terminal_prices(
        initial_price=initial_price,
        drift=drift,
        volatility=volatility,
        time_horizon=time_horizon,
        simulations=simulations,
        seed=42,
    )

    sample_mean = math.fsum(prices) / simulations
    sample_variance = math.fsum((price - sample_mean) ** 2 for price in prices) / (
        simulations - 1
    )

    theoretical_mean = initial_price * math.exp(drift * time_horizon)
    theoretical_variance = theoretical_mean**2 * (
        math.exp(volatility**2 * time_horizon) - 1.0
    )
    second_moment = theoretical_mean**2 + theoretical_variance
    fourth_moment = initial_price**4 * math.exp(
        (4.0 * drift + 6.0 * volatility**2) * time_horizon
    )
    mean_standard_error = math.sqrt(theoretical_variance / simulations)
    variance_standard_error = math.sqrt(
        max(0.0, fourth_moment - second_moment**2) / simulations
    )

    if abs(sample_mean - theoretical_mean) > 6.0 * mean_standard_error:
        raise AssertionError("Sample mean falls outside six theoretical standard errors")
    if abs(sample_variance - theoretical_variance) > 6.0 * variance_standard_error:
        raise AssertionError("Sample variance falls outside six theoretical standard errors")

    print("PASS: Python GBM mean within six standard errors")
    print("PASS: Python GBM variance within six standard errors")
    print(f"Sample mean:             ${sample_mean:.4f}")
    print(f"Theoretical mean:        ${theoretical_mean:.4f}")
    print(f"Sample variance:          {sample_variance:.4f}")
    print(f"Theoretical variance:     {theoretical_variance:.4f}")
    print("Note: Python and C++ use different PRNGs, so individual draws differ.")


if __name__ == "__main__":
    validate_moments()
