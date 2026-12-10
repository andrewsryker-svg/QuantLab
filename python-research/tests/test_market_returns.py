"""Unit tests for the dependency-free French daily factor reader."""
from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyze_market_returns import (
    analyze,
    chi_square_survival,
    ljung_box,
    historical_var_expected_shortfall,
    rolling_var_backtest,
    chronological_var_holdout,
    rolling_origin_var_evaluation,
    moving_block_bootstrap_proportion_interval,
    christoffersen_independence,
    christoffersen_conditional_coverage,
    moving_block_bootstrap_volatility_interval,
    parse_archive,
)


class MarketReturnReaderTests(unittest.TestCase):
    def make_archive(self, text: str) -> Path:
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        archive_path = Path(temporary_directory.name) / "factors.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("factors.txt", text)
        return archive_path

    def test_header_units_and_daily_rows(self) -> None:
        path = self.make_archive(
            "metadata\n Mkt-RF SMB HML RF\n"
            "20240102 1.00 -0.20 0.30 0.01\n"
            "20240103 -1.00 0.20 -0.30 0.01\n"
            "20240104 0.50 0.10 -0.10 0.01\n\n"
            " Monthly Returns\n202401 0.5 0.0 0.0 0.1\n"
        )
        observations, member = parse_archive(path)
        self.assertEqual(member, "factors.txt")
        self.assertEqual(len(observations), 3)
        self.assertAlmostEqual(observations[0].market_excess, 0.01)
        self.assertAlmostEqual(observations[1].market_excess, -0.01)
        self.assertAlmostEqual(observations[0].smb, -0.002)
        self.assertAlmostEqual(observations[0].hml, 0.003)
        report = analyze(observations)
        self.assertEqual(report["observations"], 3)
        self.assertAlmostEqual(
            report["market_excess_return"]["volatility_daily_percent"],
            1.04083299973,
            places=8,
        )
        self.assertIn("factor_correlations", report)
        self.assertEqual(report["rolling_market_volatility"]["window_trading_days"], 3)
        self.assertEqual(report["decade_summaries"]["2020"]["observations"], 3)
        self.assertEqual(report["decade_summaries"]["2020"]["start_date"], "2024-01-02")
        self.assertEqual(report["decade_summaries"]["2020"]["end_date"], "2024-01-04")
        self.assertEqual(
            report["decade_summaries"]["2020"]["ljung_box_squared_returns_lag10"]["max_lag"],
            2,
        )
        self.assertEqual(
            report["market_volatility_block_bootstrap"]["replications"], 500
        )
        self.assertEqual(
            report["market_excess_return"]["ljung_box_squared_returns_lag10"]["max_lag"],
            2,
        )

    def test_block_bootstrap_is_reproducible_and_bounded(self) -> None:
        values = [0.01, -0.02, 0.005, 0.03, -0.01, 0.002] * 10
        first = moving_block_bootstrap_volatility_interval(
            values, block_length=4, replications=100, seed=17
        )
        second = moving_block_bootstrap_volatility_interval(
            values, block_length=4, replications=100, seed=17
        )
        self.assertEqual(first, second)
        lower, upper = first["annualized_volatility_percent_interval"]
        self.assertGreater(lower, 0.0)
        self.assertGreaterEqual(upper, lower)

    def test_block_bootstrap_rejects_bad_parameters(self) -> None:
        with self.assertRaisesRegex(ValueError, "block_length"):
            moving_block_bootstrap_volatility_interval(
                [0.1, 0.2], block_length=1, replications=10, seed=1
            )
        with self.assertRaisesRegex(ValueError, "replications"):
            moving_block_bootstrap_volatility_interval(
                [0.1, 0.2], block_length=2, replications=1, seed=1
            )

    def test_chi_square_survival_known_values(self) -> None:
        self.assertAlmostEqual(chi_square_survival(0.0, 3), 1.0)
        self.assertAlmostEqual(chi_square_survival(3.841458820694, 1), 0.05, places=8)

    def test_ljung_box_detects_constructed_serial_dependence(self) -> None:
        values = [float(i % 5) for i in range(100)]
        result = ljung_box(values, 5)
        self.assertGreater(result["statistic"], 100.0)
        self.assertLess(result["p_value_chi_square_approx"], 1e-10)

    def test_historical_var_and_expected_shortfall_sign_and_tail(self) -> None:
        returns = [-0.10, -0.05, -0.02, 0.01, 0.03]
        result = historical_var_expected_shortfall(returns, 0.80)
        self.assertAlmostEqual(result["var_loss_percent"], 6.0)
        self.assertAlmostEqual(result["expected_shortfall_loss_percent"], 10.0)
        self.assertEqual(result["tail_observations"], 1)

    def test_var_rejects_invalid_confidence_level(self) -> None:
        with self.assertRaisesRegex(ValueError, "confidence_level"):
            historical_var_expected_shortfall([0.1, -0.1], 1.0)

    def test_rolling_var_backtest_uses_prior_window_only(self) -> None:
        returns = [0.01, 0.02, 0.03, 0.04, 0.05, -0.50]
        result = rolling_var_backtest(
            returns, window=5, confidence_level=0.80
        )
        self.assertEqual(result["evaluation_observations"], 1)
        self.assertEqual(result["exception_count"], 1)
        self.assertEqual(result["longest_consecutive_exception_run"], 1)
        self.assertEqual(result["exceptions"][0]["index"], 5)
        self.assertIn("kupiec_unconditional_coverage", result)

    def test_rolling_var_backtest_rejects_invalid_window(self) -> None:
        with self.assertRaisesRegex(ValueError, "window"):
            rolling_var_backtest([0.1, -0.1], window=2, confidence_level=0.95)

    def test_chronological_holdout_does_not_leak_current_day(self) -> None:
        training = [0.01 * i for i in range(20)]
        returns = training + [0.015, -0.20, 0.025, -0.10]
        first = chronological_var_holdout(
            returns, training_fraction=0.80, confidence_level=0.75
        )
        altered = list(returns)
        altered[16] = -100.0  # Alter a training observation, which should matter.
        second = chronological_var_holdout(
            altered, training_fraction=0.80, confidence_level=0.75
        )
        self.assertNotEqual(
            first["benchmarks"]["fixed_training_historical"]["var_loss_percent"],
            second["benchmarks"]["fixed_training_historical"]["var_loss_percent"],
        )

        changed_holdout = list(returns)
        changed_holdout[-1] = -999.0
        third = chronological_var_holdout(
            changed_holdout, training_fraction=0.80, confidence_level=0.75
        )
        self.assertEqual(
            first["benchmarks"]["expanding_historical"]["first_holdout_var_loss_percent"],
            third["benchmarks"]["expanding_historical"]["first_holdout_var_loss_percent"],
        )
        self.assertEqual(
            first["benchmarks"]["ewma_gaussian"]["first_holdout_var_loss_percent"],
            third["benchmarks"]["ewma_gaussian"]["first_holdout_var_loss_percent"],
        )
        self.assertEqual(
            first["benchmarks"]["ewma_gaussian"]["decay_factor"], 0.94
        )

    def test_holdout_rejects_bad_split(self) -> None:
        with self.assertRaisesRegex(ValueError, "training_fraction"):
            chronological_var_holdout([0.1, -0.1], training_fraction=1.0, confidence_level=0.95)

    def test_holdout_rejects_bad_ewma_decay(self) -> None:
        with self.assertRaisesRegex(ValueError, "ewma_decay"):
            chronological_var_holdout(
                [0.01, -0.02, 0.03, -0.01], training_fraction=0.5,
                confidence_level=0.95, ewma_decay=1.0,
            )

    def test_holdout_rejects_confidence_rounding_to_boundary(self) -> None:
        with self.assertRaisesRegex(ValueError, "confidence_level"):
            chronological_var_holdout(
                [0.01, -0.02, 0.03, -0.01], training_fraction=0.5,
                confidence_level=5e-324,
            )

    def test_rolling_origin_uses_all_nonoverlapping_evaluation_blocks(self) -> None:
        returns = [0.01 * ((i % 7) - 3) for i in range(100)]
        result = rolling_origin_var_evaluation(
            returns, initial_training_fraction=0.5, folds=5, confidence_level=0.90
        )
        self.assertEqual(result["evaluation_observations"], 50)
        self.assertEqual(result["folds"], 5)
        for benchmark in result["aggregate_benchmarks"].values():
            self.assertEqual(benchmark["evaluation_observations"], 50)

    def test_rolling_origin_rejects_too_few_folds(self) -> None:
        with self.assertRaisesRegex(ValueError, "folds"):
            rolling_origin_var_evaluation([0.01] * 10, folds=1)

    def test_exception_rate_block_bootstrap_is_reproducible(self) -> None:
        flags = [False, False, True, False, True, False] * 10
        first = moving_block_bootstrap_proportion_interval(
            flags, block_length=4, replications=100, seed=7
        )
        second = moving_block_bootstrap_proportion_interval(
            flags, block_length=4, replications=100, seed=7
        )
        self.assertEqual(first, second)
        lower, upper = first["interval_percent"]
        self.assertLessEqual(lower, upper)
        self.assertGreaterEqual(lower, 0.0)
        self.assertLessEqual(upper, 100.0)

    def test_christoffersen_detects_exception_clustering(self) -> None:
        clustered = [False] * 80 + [True] * 10 + [False] * 80 + [True] * 10
        dispersed = [value for pair in [(False,) * 8 + (True,) for _ in range(20)] for value in pair]
        clustered_result = christoffersen_independence(clustered)
        dispersed_result = christoffersen_independence(dispersed)
        self.assertGreater(
            clustered_result["likelihood_ratio_statistic"],
            dispersed_result["likelihood_ratio_statistic"],
        )

    def test_christoffersen_handles_no_exceptions(self) -> None:
        result = christoffersen_independence([False] * 20)
        self.assertEqual(result["likelihood_ratio_statistic"], 0.0)
        self.assertEqual(result["p_value_chi_square_approx"], 1.0)

    def test_conditional_coverage_combines_both_likelihood_ratios(self) -> None:
        flags = [False, True, False, False, True, False, False, False] * 20
        result = christoffersen_conditional_coverage(flags, 0.95)
        self.assertAlmostEqual(
            result["likelihood_ratio_statistic"],
            result["unconditional_coverage_lr_statistic"]
            + result["independence_lr_statistic"],
        )
        self.assertEqual(result["degrees_of_freedom"], 2)

    def test_rejects_missing_value_sentinel(self) -> None:
        path = self.make_archive(
            "Mkt-RF SMB HML RF\n20240102 -99.99 0 0 0\n20240103 1 0 0 0\n"
        )
        with self.assertRaisesRegex(ValueError, "Missing-value sentinel"):
            parse_archive(path)

    def test_rejects_nonincreasing_dates(self) -> None:
        path = self.make_archive(
            "Mkt-RF SMB HML RF\n20240103 1 0 0 0\n20240102 1 0 0 0\n"
        )
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            parse_archive(path)

    def test_rejects_wrong_schema(self) -> None:
        path = self.make_archive("Mkt-RF SMB HML\n20240102 1 0 0\n")
        with self.assertRaisesRegex(ValueError, "Could not find expected columns"):
            parse_archive(path)


if __name__ == "__main__":
    unittest.main()
