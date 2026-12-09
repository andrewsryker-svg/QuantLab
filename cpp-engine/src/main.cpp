
#include <algorithm>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <random>
#include <vector>

// QuantLab: Monte Carlo Simulation Engine
// Version 0.1.0

int main() {

    // Simulation parameters
    const double initial_price = 100.0;
    const double drift = 0.05;
    const double volatility = 0.20;
    const double time_horizon = 1.0;

    const int number_of_simulations = 100000;

    // Random number generator
    std::mt19937_64 generator(42);

    std::normal_distribution<double> normal(0.0, 1.0);

    std::vector<double> terminal_prices;
    terminal_prices.reserve(number_of_simulations);

    // Monte Carlo simulation
    for (int i = 0; i < number_of_simulations; ++i) {

        double z = normal(generator);

        double exponent =
            (drift - 0.5 * volatility * volatility)
            * time_horizon
            + volatility * std::sqrt(time_horizon) * z;

        double final_price = initial_price * std::exp(exponent);

        terminal_prices.push_back(final_price);
    }

    // Sort results for percentile calculations
    std::sort(terminal_prices.begin(), terminal_prices.end());

    // Calculate average
    double total = 0.0;

    for (double price : terminal_prices) {
        total += price;
    }

    double average = total / number_of_simulations;

    // Calculate probability of finishing above initial price
    int positive_outcomes = std::count_if(
        terminal_prices.begin(),
        terminal_prices.end(),
        [initial_price](double price) {
            return price > initial_price;
        }
    );

    double probability =
        100.0 * positive_outcomes / number_of_simulations;

    // Display results
    auto percentile = [&](double p) {
        std::size_t index = static_cast<std::size_t>(
            p * (terminal_prices.size() - 1)
        );

        return terminal_prices[index];
    };

    std::cout << std::fixed << std::setprecision(2);

    std::cout << "\n========== QUANTLAB ==========\n";

    std::cout << "Monte Carlo Simulation\n";
    std::cout << "Simulations: " << number_of_simulations << "\n";

    std::cout << "\n--- Results ---\n";

    std::cout << "Average final price: $" << average << "\n";
    std::cout << "Median final price:  $" << percentile(0.50) << "\n";

    std::cout << "5th percentile:      $" << percentile(0.05) << "\n";
    std::cout << "95th percentile:     $" << percentile(0.95) << "\n";

    std::cout << "Probability above initial price: "
              << probability << "%\n";

    std::cout << "\nTheoretical expected price: $"
              << initial_price * std::exp(drift * time_horizon)
              << "\n";

    std::cout << "==============================\n";

    return 0;
}
