
#include "monte_carlo.h"

#include <cmath>
#include <random>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace quantlab {

namespace {

void validate_config(const SimulationConfig& config) {
    if (config.initial_price <= 0.0 ||
        !std::isfinite(config.initial_price) ||
        !std::isfinite(config.drift) ||
        !std::isfinite(config.volatility) ||
        config.volatility < 0.0 ||
        !std::isfinite(config.time_horizon) ||
        config.time_horizon < 0.0 ||
        config.simulations <= 0) {
        throw std::invalid_argument(
            "Invalid simulation configuration"
        );
    }
}

void validate_price(double price) {
    if (!std::isfinite(price) || price <= 0.0) {
        throw std::overflow_error(
            "Simulation produced a non-finite or nonpositive price"
        );
    }
}

}  // namespace

std::vector<double> simulate_terminal_prices(
    const SimulationConfig& config
) {
    validate_config(config);

    // Initialize random number generator
    std::mt19937_64 generator(config.seed);
    std::normal_distribution<double> normal(0.0, 1.0);

    std::vector<double> prices;
    prices.reserve(config.simulations);

    // Simulate final prices using
    // Geometric Brownian Motion
    for (int i = 0; i < config.simulations; ++i) {

        double z = normal(generator);

        double exponent =
            (config.drift -
             0.5 * config.volatility * config.volatility)
            * config.time_horizon
            + config.volatility
            * std::sqrt(config.time_horizon) * z;

        double final_price =
            config.initial_price * std::exp(exponent);

        validate_price(final_price);

        prices.push_back(final_price);
    }

    return prices;
}

std::vector<std::vector<double>> simulate_price_paths(
    const SimulationConfig& config,
    std::size_t steps
) {
    validate_config(config);
    if (steps == 0) {
        throw std::invalid_argument("Path must contain at least one step");
    }

    const double dt = config.time_horizon / static_cast<double>(steps);
    const double drift_per_step =
        (config.drift - 0.5 * config.volatility * config.volatility) * dt;
    const double diffusion_per_step = config.volatility * std::sqrt(dt);

    std::mt19937_64 generator(config.seed);
    std::normal_distribution<double> normal(0.0, 1.0);

    std::vector<std::vector<double>> paths;
    paths.reserve(static_cast<std::size_t>(config.simulations));

    for (int simulation = 0; simulation < config.simulations; ++simulation) {
        std::vector<double> path;
        path.reserve(steps + 1);
        path.push_back(config.initial_price);

        double price = config.initial_price;
        for (std::size_t step = 0; step < steps; ++step) {
            const double z = normal(generator);
            price *= std::exp(drift_per_step + diffusion_per_step * z);
            validate_price(price);
            path.push_back(price);
        }
        paths.push_back(std::move(path));
    }

    return paths;
}

}
