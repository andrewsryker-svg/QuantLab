#!/usr/bin/env python3
"""Independent reference check, second dataset comparison, and EWMA sensitivity."""
from __future__ import annotations

import json
import math
import statistics
import sys
from pathlib import Path
from statistics import NormalDist

from analyze_market_returns import (
    DEFAULT_ARCHIVE, parse_archive, parse_daily_portfolio_archive,
    rolling_origin_var_evaluation,
)

ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO_ARCHIVE = ROOT / "data" / "25_Portfolios_5x5_Daily_TXT.zip"


def reference_holdout(values, training_fraction=0.70, confidence=0.95, decay=0.94):
    """Deliberately simple O(n^2) reference; re-sorts history for every forecast."""
    split = int(len(values) * training_fraction)
    alpha = 1.0 - confidence
    z = NormalDist().inv_cdf(alpha)
    def q(sorted_values):
        position = alpha * (len(sorted_values) - 1)
        low = int(position)
        high = min(low + 1, len(sorted_values) - 1)
        weight = position - low
        return sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight
    initial = sorted(values[:split])
    fixed = q(initial)
    variance = statistics.fmean(x * x for x in values[:split])
    flags = {"fixed": [], "expanding": [], "ewma": []}
    for i in range(split, len(values)):
        history = sorted(values[:i])
        expanding = q(history)
        r = values[i]
        flags["fixed"].append(r < fixed)
        flags["expanding"].append(r < expanding)
        flags["ewma"].append(r < z * math.sqrt(variance))
        variance = decay * variance + (1.0 - decay) * r * r
    return {name: sum(sequence) for name, sequence in flags.items()}


def summarized(values):
    evaluation = rolling_origin_var_evaluation(values, folds=5)
    return {
        "observations": len(values),
        "start_index_training": evaluation["initial_training_observations"],
        "evaluation_observations": evaluation["evaluation_observations"],
        "pooled_exception_rates_percent": {
            name: result["exception_rate_percent"]
            for name, result in evaluation["aggregate_benchmarks"].items()
        },
        "worst_fold_exception_rates_percent": {
            name: result["worst_fold_exception_rate_percent"]
            for name, result in evaluation["aggregate_benchmarks"].items()
        },
        "exception_rate_block_bootstrap_95_percent_intervals": {
            name: result["exception_rate_block_bootstrap_95_percent_interval"]
            for name, result in evaluation["aggregate_benchmarks"].items()
        },
        "christoffersen_independence": {
            name: result["christoffersen_independence"]
            for name, result in evaluation["aggregate_benchmarks"].items()
        },
        "fold_rates": [
            {name: result["exception_rate_percent"] for name, result in fold["benchmarks"].items()}
            for fold in evaluation["fold_results"]
        ],
    }


def main():
    market, _ = parse_archive(DEFAULT_ARCHIVE)
    market_returns = [x.market_excess for x in market]
    portfolios, _ = parse_daily_portfolio_archive(PORTFOLIO_ARCHIVE)
    composite = [statistics.fmean(row) for _, row in portfolios]

    # Independent oracle check on identical first 1,200 source observations.
    check = market_returns[:1200]
    actual = rolling_origin_var_evaluation(check, folds=5)
    expected = reference_holdout(check, training_fraction=0.50)
    actual_counts = {
        "expanding": actual["aggregate_benchmarks"]["expanding_historical"]["exception_count"],
        "fixed": actual["aggregate_benchmarks"]["fixed_training_historical"]["exception_count"],
        "ewma": actual["aggregate_benchmarks"]["ewma_gaussian"]["exception_count"],
    }
    # The oracle's single holdout uses the production default 70/30 split; separately
    # cross-check the same 70/30 calculation to avoid comparing different protocols.
    holdout = __import__("analyze_market_returns").chronological_var_holdout(
        check, training_fraction=0.70, confidence_level=0.95
    )
    reference = reference_holdout(check)
    production_counts = {
        "fixed": holdout["benchmarks"]["fixed_training_historical"]["exception_count"],
        "expanding": holdout["benchmarks"]["expanding_historical"]["exception_count"],
        "ewma": holdout["benchmarks"]["ewma_gaussian"]["exception_count"],
    }
    if production_counts != reference:
        raise AssertionError(f"Independent reference mismatch: {production_counts} != {reference}")

    sensitivity = {}
    for decay in (0.90, 0.94, 0.97, 0.99):
        result = rolling_origin_var_evaluation(market_returns, folds=5, ewma_decay=decay)
        ewma = result["aggregate_benchmarks"]["ewma_gaussian"]
        sensitivity[str(decay)] = {
            "pooled_exception_rate_percent": ewma["exception_rate_percent"],
            "worst_fold_exception_rate_percent": ewma["worst_fold_exception_rate_percent"],
        }
    block_sensitivity = {}
    for dataset_name, values in (("market_excess", market_returns), ("portfolio_composite", composite)):
        block_sensitivity[dataset_name] = {}
        for length in (5, 10, 20, 40):
            result = rolling_origin_var_evaluation(
                values, folds=5, bootstrap_block_length=length
            )
            block_sensitivity[dataset_name][str(length)] = {
                name: benchmark["exception_rate_block_bootstrap_95_percent_interval"]["interval_percent"]
                for name, benchmark in result["aggregate_benchmarks"].items()
            }
    report = {
        "independent_reference_check": {
            "series": "French Mkt-RF first 1,200 observations",
            "training_fraction": 0.70,
            "confidence_level": 0.95,
            "production_exception_counts": production_counts,
            "reference_exception_counts": reference,
            "passed": True,
            "quantile_rule": "linear interpolation between order statistics; strict return < threshold",
        },
        "second_dataset": {
            "name": "25 value-weighted size/book-to-market portfolios, equal-weighted daily composite",
            "source": "Kenneth R. French Data Library; this is a distinct dataset from the same provider",
            "returns_are_percentages": False,
            "method_note": "Arithmetic mean of 25 daily portfolio returns; implies daily rebalancing and is not a published index.",
            "evaluation": summarized(composite),
        },
        "ewma_decay_sensitivity_market_excess": sensitivity,
        "bootstrap_block_length_sensitivity": block_sensitivity,
        "limitations": [
            "The independent check compares a simple re-sorting reference to the production implementation on one fixed sample.",
            "The second portfolio dataset shares its provider with the French factor series; it adds a distinct portfolio construction, not an independent vendor.",
            "The equal-weighted composite is synthetic, daily rebalanced, and not directly investable.",
            "Bootstrap intervals are exploratory and sensitive to block length; they are not calibrated coverage tests.",
        ],
    }
    out = ROOT / "work" / "var_validation_study.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(f"Independent reference check passed: {production_counts}")
    print(f"Second dataset dates: {portfolios[0][0]} to {portfolios[-1][0]} ({len(portfolios):,})")
    print(f"Study: {out}")


if __name__ == "__main__":
    main()
