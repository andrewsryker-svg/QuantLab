"""Synthetic mathematical checks for the dependency-free factor engine."""
from __future__ import annotations

import math
import sys
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from factor_regression import (
    RankDeficientError,
    align_portfolio_returns,
    automatic_hac_lags,
    chronological_holdout,
    ols,
    parse_daily_five_factor_archive,
    rolling_window_analysis,
)
from factor_universe import compare_25_portfolios


class OLSFoundationTests(unittest.TestCase):
    def test_recovers_known_multi_factor_coefficients_and_residuals(self):
        x = [[float(i), float((i * 7) % 5)] for i in range(20)]
        noise = [0.0 for _ in range(20)]
        y = [0.004 + 1.25 * row[0] - 0.75 * row[1] + e for row, e in zip(x, noise)]
        result = ols(y, x, predictor_names=("market", "size"))
        self.assertAlmostEqual(result.estimates[0].value, 0.004, places=12)
        self.assertAlmostEqual(result.estimates[1].value, 1.25, places=12)
        self.assertAlmostEqual(result.estimates[2].value, -0.75, places=12)
        for actual, expected in zip(result.residuals, noise):
            self.assertAlmostEqual(actual, expected, places=12)
        self.assertAlmostEqual(result.r_squared, 1.0 - result.sum_squared_residuals / sum((v - sum(y) / len(y)) ** 2 for v in y))
        self.assertAlmostEqual(result.adjusted_r_squared, 1.0 - (1.0 - result.r_squared) * 19 / 17)

    def test_standard_errors_and_p_values_against_independent_df1_formula(self):
        # For 1 degree of freedom, two-sided Student-t p = 2 atan(1/|t|)/pi.
        result = ols([1.0, 3.0, 2.0], [[0.0], [1.0], [2.0]], predictor_names=("market",))
        expected = ((1.5, math.sqrt(1.25)), (0.5, math.sqrt(0.75)))
        for estimate, (coefficient, standard_error) in zip(result.estimates, expected):
            self.assertAlmostEqual(estimate.value, coefficient, places=13)
            self.assertAlmostEqual(estimate.standard_error, standard_error, places=13)
            t_value = coefficient / standard_error
            self.assertAlmostEqual(estimate.t_statistic, t_value, places=13)
            self.assertAlmostEqual(estimate.p_value, 2.0 * math.atan(1.0 / abs(t_value)) / math.pi, places=13)
        self.assertAlmostEqual(result.r_squared, 0.25)
        self.assertAlmostEqual(result.adjusted_r_squared, -0.5)

    def test_intercept_can_be_disabled(self):
        result = ols([2.0, 4.0, 6.0, 8.0], [[1.0], [2.0], [3.0], [4.0]], include_intercept=False)
        self.assertEqual(len(result.estimates), 1)
        self.assertAlmostEqual(result.estimates[0].value, 2.0)
        self.assertAlmostEqual(result.r_squared, 1.0)

    def test_rank_deficiency_and_bad_inputs_are_rejected(self):
        with self.assertRaises(RankDeficientError):
            ols([1, 2, 3, 4], [[1, 2], [2, 4], [3, 6], [4, 8]])
        with self.assertRaisesRegex(ValueError, "more observations"):
            ols([1, 2], [[1], [2]])
        with self.assertRaisesRegex(ValueError, "one row"):
            ols([1, 2, 3], [[1], [2]])
        with self.assertRaisesRegex(ValueError, "equal lengths"):
            ols([1, 2, 3], [[1], [2, 3], [4]])
        with self.assertRaisesRegex(ValueError, "finite"):
            ols([1, float("nan"), 3], [[1], [2], [3]])

    def test_numerical_stability_with_ill_scaled_predictors(self):
        x = [[float(i), 1e-8 * float((i * 7) % 11)] for i in range(50)]
        y = [2.0 + 0.5 * row[0] - 3e6 * row[1] for row in x]
        fit = ols(y, x)
        self.assertAlmostEqual(fit.estimates[0].value, 2.0, places=8)
        self.assertAlmostEqual(fit.estimates[1].value, 0.5, places=9)
        self.assertAlmostEqual(fit.estimates[2].value, -3e6, places=3)

    def test_estimates_match_optional_scipy_reference(self):
        try:
            import numpy as np
            from scipy.stats import t as student_t
        except ImportError:
            self.skipTest("optional independent reference requires NumPy and SciPy")
        x = np.array([[math.sin(i * 0.17), math.cos(i * 0.071), (i % 13) / 13.0]
                      for i in range(500)], dtype=float)
        y = 0.002 + x @ np.array([0.8, -0.35, 0.22]) + np.array(
            [0.004 * math.sin(i * 0.61) for i in range(len(x))]
        )
        design = np.column_stack((np.ones(len(x)), x))
        reference_beta, _, _, _ = np.linalg.lstsq(design, y, rcond=None)
        reference_residuals = y - design @ reference_beta
        dof = len(y) - design.shape[1]
        sigma2 = float(reference_residuals @ reference_residuals) / dof
        reference_se = np.sqrt(np.diag(np.linalg.inv(design.T @ design)) * sigma2)
        reference_t = reference_beta / reference_se
        reference_p = 2.0 * student_t.sf(np.abs(reference_t), dof)
        actual = ols(y.tolist(), x.tolist(), predictor_names=("a", "b", "c"))
        for i, estimate in enumerate(actual.estimates):
            self.assertAlmostEqual(estimate.value, reference_beta[i], places=11)
            self.assertAlmostEqual(estimate.standard_error, reference_se[i], places=11)
            self.assertAlmostEqual(estimate.t_statistic, reference_t[i], places=9)
            self.assertAlmostEqual(estimate.p_value, reference_p[i], delta=max(1e-13, reference_p[i] * 1e-9))

    def test_hac_lag_selection_and_validation(self):
        self.assertEqual(automatic_hac_lags(100), 4)
        self.assertEqual(automatic_hac_lags(10), 2)
        self.assertEqual(automatic_hac_lags(2), 1)
        with self.assertRaisesRegex(ValueError, "at least two"):
            automatic_hac_lags(1)
        x = [[float(i)] for i in range(12)]
        y = [0.1 * i + math.sin(i) for i in range(12)]
        automatic = ols(y, x, covariance="hac")
        self.assertEqual(automatic.hac_lags, automatic_hac_lags(len(y)))
        with self.assertRaisesRegex(ValueError, "from 0 through"):
            ols(y, x, covariance="hac", hac_lags=12)
        with self.assertRaisesRegex(ValueError, "requires covariance"):
            ols(y, x, hac_lags=1)
        with self.assertRaisesRegex(ValueError, "covariance must"):
            ols(y, x, covariance="unknown")
        with self.assertRaisesRegex(ValueError, "finite"):
            ols(y[:-1] + [float("nan")], x, covariance="hac", hac_lags=2)
        with self.assertRaisesRegex(ValueError, "integer"):
            ols(y, x, covariance="hac", hac_lags=True)
        edge_lags = ols(y[:6], x[:6], covariance="hac", hac_lags=5)
        self.assertEqual(edge_lags.hac_lags, 5)
        self.assertTrue(all(math.isfinite(item.standard_error) for item in edge_lags.estimates))
        with self.assertRaises(RankDeficientError):
            ols([1.0, 2.0, 3.0, 4.0], [[1.0, 2.0], [2.0, 4.0], [3.0, 6.0], [4.0, 8.0]],
                covariance="hac", hac_lags=1)

    def test_hac_covariance_matches_optional_statsmodels_reference(self):
        try:
            import numpy as np
            import statsmodels.api as sm
        except ImportError:
            self.skipTest("optional independent HAC reference requires NumPy and Statsmodels")
        x = np.array([[math.sin(i * 0.19), math.cos(i * 0.043)] for i in range(240)])
        errors = [0.0]
        for i in range(1, len(x)):
            errors.append(0.62 * errors[-1] + 0.003 * math.sin(i * 0.71))
        y = 0.001 + x @ np.array([0.85, -0.25]) + np.asarray(errors)
        design = np.column_stack((np.ones(len(x)), x))
        reference = sm.OLS(y, design).fit(cov_type="HAC", cov_kwds={"maxlags": 5, "use_correction": True})
        actual = ols(y.tolist(), x.tolist(), predictor_names=("x1", "x2"), covariance="hac", hac_lags=5)
        for i, estimate in enumerate(actual.estimates):
            self.assertAlmostEqual(estimate.value, reference.params[i], places=11)
            self.assertAlmostEqual(estimate.standard_error, reference.bse[i], places=11)
            self.assertAlmostEqual(estimate.t_statistic, reference.tvalues[i], places=9)
            self.assertAlmostEqual(estimate.p_value, reference.pvalues[i], places=10)
        self.assertEqual(actual.inference_reference, "asymptotic normal")
        self.assertEqual(actual.covariance_type, "hac")
        self.assertEqual(actual.hac_lags, 5)

    def test_hac_small_sample_correction_scales_covariance(self):
        x = [[float(i % 7)] for i in range(40)]
        y = [0.02 + 0.3 * row[0] + math.sin(i * 0.8) * 0.1 for i, row in enumerate(x)]
        corrected = ols(y, x, covariance="hac", hac_lags=2, hac_small_sample_correction=True)
        raw = ols(y, x, covariance="hac", hac_lags=2, hac_small_sample_correction=False)
        factor = math.sqrt(len(y) / float(len(y) - 2))
        for corrected_item, raw_item in zip(corrected.estimates, raw.estimates):
            self.assertAlmostEqual(corrected_item.standard_error / raw_item.standard_error, factor, places=12)

    def test_classical_inference_remains_the_default(self):
        y = [0.1 * i + math.sin(i) for i in range(20)]
        x = [[float(i)] for i in range(20)]
        default = ols(y, x)
        classical = ols(y, x, covariance="classical")
        self.assertEqual(default, classical)
        self.assertEqual(default.inference_reference, "Student-t")


class FactorPipelineTests(unittest.TestCase):
    def test_ff5_archive_schema_units_and_missing_dates(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ff5.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("ff5.txt", "metadata\nMkt-RF SMB HML RMW CMA RF\n"
                                 "20240102 1.0 2.0 3.0 4.0 5.0 0.1\n"
                                 "20240104 -1.0 -2.0 -3.0 -4.0 -5.0 0.2\n"
                                 "20240105 0.5 0.4 0.3 0.2 0.1 0.0\n\nMonthly\n")
            factors, _ = parse_daily_five_factor_archive(path)
        self.assertEqual(factors[0].market_excess, 0.01)
        self.assertEqual(factors[0].rmw, 0.04)
        self.assertEqual(factors[0].cma, 0.05)
        portfolios = [(date(2024, 1, 2), [0.02] * 25), (date(2024, 1, 3), [0.03] * 25),
                      (date(2024, 1, 4), [0.04] * 25), (date(2024, 1, 5), [0.01] * 25)]
        days, y, x = align_portfolio_returns(portfolios, factors)
        self.assertEqual(days, [date(2024, 1, 2), date(2024, 1, 4), date(2024, 1, 5)])
        self.assertAlmostEqual(y[0], 0.019)
        self.assertEqual(x[1], [-0.01, -0.02, -0.03, -0.04, -0.05])

    def test_ff5_missing_value_sentinel_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ff5.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("ff5.txt", "Mkt-RF SMB HML RMW CMA RF\n"
                                 "20240102 1.0 2.0 3.0 4.0 5.0 0.1\n"
                                 "20240103 -99.99 2.0 3.0 4.0 5.0 0.1\n")
            with self.assertRaisesRegex(ValueError, "missing FF5"):
                parse_daily_five_factor_archive(path)

    def test_chronological_holdout_fits_only_past_rows(self):
        x = [[float(i % 5), float((i * 3) % 7), float(i % 3), 0.1 * (i % 2), 0.2 * (i % 4)] for i in range(100)]
        y = [0.001 + 0.5 * row[0] - 0.1 * row[1] + 0.25 * row[2] for row in x]
        first = chronological_holdout(y, x, 0.7)
        changed = list(y)
        changed[-1] += 100.0
        second = chronological_holdout(changed, x, 0.7)
        self.assertEqual(first["FF5"]["fit"], second["FF5"]["fit"])
        self.assertEqual(first["FF5"]["predictions"], second["FF5"]["predictions"])
        self.assertNotEqual(first["FF5"]["rmse"], second["FF5"]["rmse"])

    def test_rolling_window_uses_only_prior_rows_and_tracks_stability(self):
        days = [date(2024, 1, 1).fromordinal(date(2024, 1, 1).toordinal() + i) for i in range(20)]
        x = [[float(i % 5)] for i in range(20)]
        y = [0.003 + (0.5 if i < 11 else 1.25) * row[0] for i, row in enumerate(x)]
        first = rolling_window_analysis(days, y, x, window=8, predictor_names=("MKT-RF",), step=2)
        changed = list(y)
        changed[8] += 500.0
        changed[9] -= 500.0
        second = rolling_window_analysis(days, changed, x, window=8, predictor_names=("MKT-RF",), step=2)
        self.assertEqual(first["records"][0]["training_end"], days[7])
        self.assertEqual(first["records"][0]["forecast_date"], days[8])
        self.assertEqual(first["records"][0]["prediction"], second["records"][0]["prediction"])
        self.assertEqual(first["forecast_count"], 6)
        self.assertGreater(first["coefficient_stability"]["MKT-RF"]["sample_standard_deviation"], 0.0)
        self.assertIn("sign_changes", first["coefficient_stability"]["MKT-RF"])

    def test_rolling_window_rejects_bad_shapes_windows_dates_and_missing_data(self):
        days = [date(2024, 1, i + 1) for i in range(8)]
        x = [[float(i)] for i in range(8)]
        y = [0.1 * i for i in range(8)]
        with self.assertRaisesRegex(ValueError, "window"):
            rolling_window_analysis(days, y, x, window=2, predictor_names=("x",))
        with self.assertRaisesRegex(ValueError, "positive integer"):
            rolling_window_analysis(days, y, x, window=4, predictor_names=("x",), step=0)
        with self.assertRaisesRegex(ValueError, "same number"):
            rolling_window_analysis(days[:-1], y, x, window=4, predictor_names=("x",))
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            rolling_window_analysis(days[:3] + [days[2]] + days[4:], y, x, window=4, predictor_names=("x",))
        missing_y = list(y)
        missing_y[-1] = float("nan")
        with self.assertRaisesRegex(ValueError, "finite"):
            rolling_window_analysis(days, missing_y, x, window=4, predictor_names=("x",))
        missing_x = [list(row) for row in x]
        missing_x[-1][0] = float("nan")
        with self.assertRaisesRegex(ValueError, "finite"):
            rolling_window_analysis(days, y, missing_x, window=4, predictor_names=("x",))

    def test_all_25_portfolios_compare_in_sample_and_chronological_holdout(self):
        days = [date.fromordinal(date(2020, 1, 1).toordinal() + i) for i in range(160)]
        factors = [[math.sin(i * 0.17), math.cos(i * 0.071), (i % 11) / 11.0,
                    math.sin(i * 0.037), math.cos(i * 0.053)] for i in range(160)]
        panel = []
        for i, row in enumerate(factors):
            panel.append([
                0.002 + (0.4 + portfolio * 0.01) * row[0] - 0.15 * row[1]
                + 0.08 * row[2] + 0.0005 * math.sin(i * (0.31 + portfolio * 0.001))
                for portfolio in range(25)
            ])
        first = compare_25_portfolios(days, panel, factors, max_factors=5)
        changed = [list(row) for row in panel]
        for row in changed[112:]:
            row[24] += 10.0
        second = compare_25_portfolios(days, changed, factors, max_factors=5)
        self.assertEqual(len(first), 75)
        self.assertEqual(first[0]["portfolio_index"], 0)
        self.assertEqual(first[-1]["portfolio_index"], 24)
        self.assertEqual(first[0]["model"], "CAPM")
        self.assertEqual(first[2]["model"], "FF5")
        self.assertEqual(first[0]["training_observations"], 112)
        self.assertEqual(first[0]["test_observations"], 48)
        self.assertEqual(first[-1]["training_MKT-RF"], second[-1]["training_MKT-RF"])
        self.assertNotEqual(first[-1]["out_of_sample_rmse"], second[-1]["out_of_sample_rmse"])


if __name__ == "__main__":
    unittest.main()
