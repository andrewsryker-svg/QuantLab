#include "monte_carlo.h"

#include <algorithm>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <string>
#include <vector>

int main(int argc, char** argv) {
    quantlab::SimulationConfig config;
    std::size_t steps = 63;
    bool dashboard = argc > 1 && std::string(argv[1]) == "--dashboard-json";
    if (dashboard) {
        if (argc != 9) {
            std::cerr << "usage: quantlab --dashboard-json S0 MU SIGMA T N SEED STEPS\n";
            return 2;
        }
        try {
            config.initial_price = std::stod(argv[2]);
            config.drift = std::stod(argv[3]);
            config.volatility = std::stod(argv[4]);
            config.time_horizon = std::stod(argv[5]);
            config.simulations = std::stoi(argv[6]);
            config.seed = std::stoull(argv[7]);
            steps = static_cast<std::size_t>(std::stoull(argv[8]));
        } catch (...) {
            std::cerr << "invalid simulation parameters\n";
            return 2;
        }
        if (config.simulations > 20000 || steps == 0 || steps > 252 ||
            config.seed > 9007199254740991ULL) {
            std::cerr << "dashboard limits: simulations <= 20000, steps 1..252, seed <= 2^53-1\n";
            return 2;
        }
        try {
            const auto paths = quantlab::simulate_price_paths(config, steps);
            const auto prices = quantlab::simulate_terminal_prices(config);
            auto sorted = prices;
            std::sort(sorted.begin(), sorted.end());
            auto quantile = [&](double p) { return sorted[static_cast<std::size_t>(p * (sorted.size() - 1))]; };
            std::cout << std::setprecision(17) << "{\"seed\":" << config.seed
                      << ",\"simulations\":" << config.simulations << ",\"steps\":" << steps
                      << ",\"mean\":" << std::accumulate(prices.begin(), prices.end(), 0.0) / prices.size()
                      << ",\"median\":" << quantile(.5) << ",\"p05\":" << quantile(.05)
                      << ",\"p95\":" << quantile(.95) << ",\"theoretical_mean\":"
                      << config.initial_price * std::exp(config.drift * config.time_horizon)
                      << ",\"terminals\":[";
            for (std::size_t i = 0; i < prices.size(); ++i) { if (i) std::cout << ','; std::cout << prices[i]; }
            std::cout << "],\"paths\":[";
            const std::size_t shown = std::min<std::size_t>(paths.size(), 12);
            for (std::size_t i = 0; i < shown; ++i) {
                if (i) std::cout << ',';
                std::cout << '[';
                for (std::size_t j = 0; j < paths[i].size(); ++j) {
                    if (j) std::cout << ',';
                    std::cout << paths[i][j];
                }
                std::cout << ']';
            }
            std::cout << "]}\n";
            return 0;
        } catch (const std::exception& error) {
            std::cerr << error.what() << '\n';
            return 1;
        }
    }
    // Preserve the original default terminal-price workflow.
    std::vector<double> prices =
        quantlab::simulate_terminal_prices(config);
    // Sort prices for percentile calculations
    std::sort(prices.begin(), prices.end());

    // Calculate average
    double total = std::accumulate(
        prices.begin(), prices.end(), 0.0
    );

    double average = total / prices.size();

    // Calculate probability of a positive return
    int positive_outcomes = std::count_if(
        prices.begin(),
        prices.end(),
        [&](double price) {
            return price > config.initial_price;
        }
    );

    double probability =
        100.0 * positive_outcomes / prices.size();

    // Calculate percentiles
    auto percentile = [&](double p) {
        std::size_t index =
            static_cast<std::size_t>(
                p * (prices.size() - 1)
            );

        return prices[index];
    };

    // Display results
    std::cout << std::fixed
              << std::setprecision(2);

    std::cout << "\n========== QUANTLAB ==========\n";
    std::cout << "Monte Carlo Simulation\n";
    std::cout << "Simulations: "
              << config.simulations << "\n";

    std::cout << "\n--- Results ---\n";

    std::cout << "Average final price: $"
              << average << "\n";

    std::cout << "Median final price:  $"
              << percentile(0.50) << "\n";

    std::cout << "5th percentile:      $"
              << percentile(0.05) << "\n";

    std::cout << "95th percentile:     $"
              << percentile(0.95) << "\n";

    std::cout << "Probability above initial price: "
              << probability << "%\n";

    std::cout << "\nTheoretical expected price: $"
              << config.initial_price *
                 std::exp(config.drift *
                          config.time_horizon)
              << "\n";

    std::cout << "==============================\n";
    return 0;
}
