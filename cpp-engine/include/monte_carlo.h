

#pragma once

#include <cstdint>
#include <cstddef>
#include <stdexcept>
#include <vector>

namespace quantlab {

struct SimulationConfig {
    double initial_price = 100.0;
    double drift = 0.05;
    double volatility = 0.20;
    double time_horizon = 1.0;
    int simulations = 100000;
    std::uint64_t seed = 42;
};

std::vector<double> simulate_terminal_prices(
    const SimulationConfig& config
);

// Returns one vector per simulation. Each vector contains the initial price
// followed by one price for each time step (steps + 1 values total).
// Throws std::invalid_argument for invalid configuration or zero steps, and
// std::overflow_error if a computed price is not finite and positive.
std::vector<std::vector<double>> simulate_price_paths(
    const SimulationConfig& config,
    std::size_t steps
);

}
