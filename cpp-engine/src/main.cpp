
#include "monte_carlo.h"

#include <algorithm>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <vector>

int main() {

    // Configure our simulation
    quantlab::SimulationConfig config;

    // Run the Monte Carlo engine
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
