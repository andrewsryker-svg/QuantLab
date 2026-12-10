#include "monte_carlo.h"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

void require(bool condition, const std::string& message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

void expect_invalid_configuration(
    const quantlab::SimulationConfig& config,
    const std::string& description
) {
    bool threw_exception = false;

    try {
        (void)quantlab::simulate_terminal_prices(config);
    } catch (const std::invalid_argument&) {
        threw_exception = true;
    }

    require(threw_exception, description + " must be rejected");
}

template <typename Simulation>
void expect_overflow(Simulation&& simulation, const std::string& description) {
    bool threw_exception = false;
    try {
        simulation();
    } catch (const std::overflow_error&) {
        threw_exception = true;
    }
    require(threw_exception, description + " must report numerical overflow");
}

}  // namespace

int main() {
    using quantlab::SimulationConfig;
    using quantlab::simulate_price_paths;
    using quantlab::simulate_terminal_prices;

    try {
        // With zero volatility, the random shock vanishes and every draw is
        // exactly the deterministic drift-adjusted terminal price.
        {
            SimulationConfig config;
            config.volatility = 0.0;
            const auto prices = simulate_terminal_prices(config);
            const double expected = config.initial_price *
                std::exp(config.drift * config.time_horizon);

            require(prices.size() ==
                        static_cast<std::size_t>(config.simulations),
                    "Zero-volatility simulation returned wrong draw count");
            for (double price : prices) {
                require(std::abs(price - expected) < 1e-9,
                        "Zero-volatility result differs from deterministic value");
            }
            std::cout << "PASS: Zero volatility\n";
        }

        // The sample mean estimates E[S_T] = S_0 exp(mu T). Its standard
        // error is sqrt((E[S_T^2] - E[S_T]^2) / N); a 6-SE bound is a
        // conservative, principled check that still allows random variation.
        {
            SimulationConfig config;
            const auto prices = simulate_terminal_prices(config);
            double sum = 0.0;
            for (double price : prices) {
                sum += price;
            }
            const double sample_mean = sum / prices.size();
            const double theoretical_mean = config.initial_price *
                std::exp(config.drift * config.time_horizon);
            const double second_moment = config.initial_price *
                config.initial_price * std::exp(
                    (2.0 * config.drift + config.volatility * config.volatility) *
                    config.time_horizon);
            const double standard_error = std::sqrt(
                (second_moment - theoretical_mean * theoretical_mean) /
                config.simulations);

            require(std::abs(sample_mean - theoretical_mean) <=
                        6.0 * standard_error,
                    "Sample mean falls outside six theoretical standard errors");
            std::cout << "PASS: Expected average (within 6 standard errors)\n";
        }

        // For a lognormal GBM terminal price, Var(S_T) = E[S_T]^2 *
        // (exp(sigma^2 T) - 1). Use a fixed, moderate-volatility case and
        // compare sample variance with a tolerance from the fourth moment.
        {
            SimulationConfig config;
            config.initial_price = 80.0;
            config.drift = 0.03;
            config.volatility = 0.15;
            config.time_horizon = 1.5;
            config.simulations = 100000;
            const auto prices = simulate_terminal_prices(config);

            double sum = 0.0;
            double sum_squares = 0.0;
            for (double price : prices) {
                sum += price;
                sum_squares += price * price;
            }
            const double n = static_cast<double>(prices.size());
            const double sample_mean = sum / n;
            const double sample_variance =
                (sum_squares - n * sample_mean * sample_mean) / (n - 1.0);

            const double theoretical_mean = config.initial_price *
                std::exp(config.drift * config.time_horizon);
            const double theoretical_variance = theoretical_mean *
                theoretical_mean *
                (std::exp(config.volatility * config.volatility *
                          config.time_horizon) - 1.0);
            const double second_moment = theoretical_mean * theoretical_mean +
                theoretical_variance;
            const double fourth_moment = std::pow(config.initial_price, 4) *
                std::exp((4.0 * config.drift +
                          6.0 * config.volatility * config.volatility) *
                         config.time_horizon);
            const double variance_estimator_se = std::sqrt(
                std::max(0.0, fourth_moment - second_moment * second_moment) /
                n);

            require(std::abs(sample_variance - theoretical_variance) <=
                        6.0 * variance_estimator_se,
                    "Sample variance falls outside six theoretical standard errors");
            std::cout << "PASS: Expected terminal variance\n";
        }

        // A fixed seed makes repeated runs comparable on the same standard
        // library implementation, which is important for debugging.
        {
            SimulationConfig config;
            const auto first = simulate_terminal_prices(config);
            const auto second = simulate_terminal_prices(config);
            require(first == second,
                    "Identical seed and configuration must reproduce draws");
            std::cout << "PASS: Reproducibility\n";
        }

        // At T=0, all shocks have zero duration, so S_T equals S_0.
        {
            SimulationConfig config;
            config.time_horizon = 0.0;
            const auto prices = simulate_terminal_prices(config);
            for (double price : prices) {
                require(price == config.initial_price,
                        "Zero horizon must return the initial price");
            }
            std::cout << "PASS: Zero time horizon\n";
        }

        // A path stores S_0 plus one observation per step. With zero
        // volatility, every path follows the same deterministic drift.
        {
            SimulationConfig config;
            config.simulations = 8;
            config.volatility = 0.0;
            constexpr std::size_t steps = 12;
            const auto paths = simulate_price_paths(config, steps);

            require(paths.size() ==
                        static_cast<std::size_t>(config.simulations),
                    "Path simulation returned wrong path count");
            for (const auto& path : paths) {
                require(path.size() == steps + 1,
                        "Path must include initial value and each time step");
                require(path.front() == config.initial_price,
                        "Path must begin at initial price");
                for (std::size_t step = 0; step <= steps; ++step) {
                    const double time = config.time_horizon * step / steps;
                    const double expected = config.initial_price *
                        std::exp(config.drift * time);
                    require(std::abs(path[step] - expected) < 1e-9,
                            "Zero-volatility path differs from deterministic path");
                }
            }
            std::cout << "PASS: Path shape and deterministic path\n";
        }

        // The terminal value of a multi-step GBM path has the same analytical
        // distribution as a direct terminal draw. Compare its mean using the
        // same theoretical standard error as the terminal-only check.
        {
            SimulationConfig config;
            constexpr std::size_t steps = 24;
            const auto paths = simulate_price_paths(config, steps);
            double sum = 0.0;
            for (const auto& path : paths) {
                require(path.size() == steps + 1,
                        "Path has an unexpected number of points");
                sum += path.back();
            }

            const double sample_mean = sum / paths.size();
            const double theoretical_mean = config.initial_price *
                std::exp(config.drift * config.time_horizon);
            const double second_moment = config.initial_price *
                config.initial_price * std::exp(
                    (2.0 * config.drift + config.volatility * config.volatility) *
                    config.time_horizon);
            const double standard_error = std::sqrt(
                (second_moment - theoretical_mean * theoretical_mean) /
                config.simulations);
            require(std::abs(sample_mean - theoretical_mean) <=
                        6.0 * standard_error,
                    "Path terminal mean falls outside six standard errors");
            std::cout << "PASS: Path terminal expected average\n";
        }

        {
            SimulationConfig config;
            config.simulations = 4;
            const auto first = simulate_price_paths(config, 5);
            const auto second = simulate_price_paths(config, 5);
            require(first == second,
                    "Identical path seed and configuration must reproduce paths");

            bool rejected_zero_steps = false;
            try {
                (void)simulate_price_paths(config, 0);
            } catch (const std::invalid_argument&) {
                rejected_zero_steps = true;
            }
            require(rejected_zero_steps, "Zero path steps must be rejected");
            std::cout << "PASS: Path reproducibility and step validation\n";
        }

        // Inputs can be finite yet still imply prices beyond double's range.
        // The engine must fail explicitly instead of returning infinity.
        {
            SimulationConfig config;
            config.initial_price = std::numeric_limits<double>::max();
            config.drift = 1.0;
            config.volatility = 0.0;
            config.simulations = 1;
            expect_overflow(
                [&] { (void)simulate_terminal_prices(config); },
                "Terminal-price exponential overflow");

            config = SimulationConfig{};
            config.initial_price = std::numeric_limits<double>::max() / 2.0;
            config.drift = 1.0;
            config.volatility = 0.0;
            config.simulations = 1;
            expect_overflow(
                [&] { (void)simulate_price_paths(config, 2); },
                "Path-price overflow");
            std::cout << "PASS: Computed price overflow handling\n";
        }

        // Check representative invalid inputs, including non-finite values.
        {
            SimulationConfig config;
            config.volatility = -0.2;
            expect_invalid_configuration(config, "Negative volatility");

            config = SimulationConfig{};
            config.initial_price = 0.0;
            expect_invalid_configuration(config, "Nonpositive initial price");

            config = SimulationConfig{};
            config.simulations = 0;
            expect_invalid_configuration(config, "Zero simulation count");

            config = SimulationConfig{};
            config.time_horizon = -1.0;
            expect_invalid_configuration(config, "Negative time horizon");

            config = SimulationConfig{};
            config.drift = std::nan("");
            expect_invalid_configuration(config, "Non-finite drift");

            config = SimulationConfig{};
            config.volatility = std::numeric_limits<double>::infinity();
            expect_invalid_configuration(config, "Infinite volatility");
            std::cout << "PASS: Invalid configuration\n";
        }

        std::cout << "\nAll QuantLab tests passed!\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "FAIL: " << error.what() << '\n';
        return 1;
    }
}
