"""Synthetic mathematical checks for the dependency-free factor engine."""
from __future__ import annotations

import math
import random
import sys
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from factor_regression import (
    RankDeficientError,
    align_portfolio_panel,
    align_portfolio_returns,
    DailyFactorObservation,
    automatic_hac_lags,
    chronological_holdout,
    ols,
    parse_daily_five_factor_archive,
    rolling_window_analysis,
)
from factor_universe import compare_25_portfolios


def _synthetic_factor_sample(error_process, observations=420):
    """Deterministic seeded sample with known factor loadings and error structure."""
    rng = random.Random(13579)
    x = [
        [math.sin(i * 0.117) + 0.3 * math.cos(i * 0.031),
         math.cos(i * 0.071) + 0.2 * math.sin(i * 0.017)]
        for i in range(observations)
    ]
    errors = []
    previous = 0.0
    for i in range(observations):
        scale = 0.002 if i < observations // 2 else 0.025
        shock = rng.gauss(0.0, 1.0)
        if error_process == "heteroskedastic":
            error = scale * shock
        elif error_process == "serial":
            error = 0.75 * previous + 0.006 * shock
        elif error_process == "combined":
            error = 0.72 * previous + scale * shock
        else:
            raise ValueError("unknown synthetic error process")
        errors.append(error)
        previous = error
    y = [0.002 + 0.75 * row[0] - 0.30 * row[1] + error
         for row, error in zip(x, errors)]
    return x, y


def _rolling_factor_panel(observations=64, change_at=None):
    """Exact five-factor panel with stable or one-time-shifted loadings."""
    days = [date.fromordinal(date(2020, 1, 1).toordinal() + i)
            for i in range(observations)]
    factors = [
        [math.sin(i * 0.137), math.cos(i * 0.173),
         math.sin(i * 0.071 + 0.4), math.cos(i * 0.113 + 0.2),
         math.sin(i * 0.037) + 0.3 * math.cos(i * 0.053)]
        for i in range(observations)
    ]
    y = []
    for i, row in enumerate(factors):
        market_beta = 0.65 if change_at is None or i < change_at else 1.25
        y.append(0.003 + market_beta * row[0] - 0.22 * row[1]
                 + 0.14 * row[2] + 0.31 * row[3] - 0.12 * row[4])
    return days, y, factors


def _symmetric_eigenvalues(matrix):
    """Jacobi eigenvalue iteration for the tiny symmetric test matrices."""
    work = [list(row) for row in matrix]
    dimension = len(work)
    scale = max((abs(value) for row in work for value in row), default=0.0)
    if scale == 0.0:
        return [0.0] * dimension
    for _ in range(50 * dimension * dimension):
        p, q = max(
            ((i, j) for i in range(dimension) for j in range(i + 1, dimension)),
            key=lambda pair: abs(work[pair[0]][pair[1]]),
            default=(0, 0),
        )
        apq = work[p][q] if p != q else 0.0
        if abs(apq) <= 1e-14 * scale:
            break
        app = work[p][p]
        aqq = work[q][q]
        tau = (aqq - app) / (2.0 * apq)
        sign = 1.0 if tau >= 0.0 else -1.0
        tangent = sign / (abs(tau) + math.sqrt(1.0 + tau * tau))
        cosine = 1.0 / math.sqrt(1.0 + tangent * tangent)
        sine = tangent * cosine
        for k in range(dimension):
            if k in (p, q):
                continue
            akp = work[k][p]
            akq = work[k][q]
            work[k][p] = work[p][k] = cosine * akp - sine * akq
            work[k][q] = work[q][k] = sine * akp + cosine * akq
        work[p][p] = app - tangent * apq
        work[q][q] = aqq + tangent * apq
        work[p][q] = work[q][p] = 0.0
    return [work[i][i] for i in range(dimension)]


class OLSFoundationTests(unittest.TestCase):
    def _assert_covariance_matrix_properties(self, result):
        matrix = result.covariance_matrix
        count = len(result.estimates)
        self.assertIsInstance(matrix, tuple)
        self.assertEqual(len(matrix), count)
        self.assertTrue(all(isinstance(row, tuple) and len(row) == count for row in matrix))
        self.assertTrue(all(math.isfinite(value) for row in matrix for value in row))
        scale = max(abs(value) for row in matrix for value in row)
        tolerance = max(scale * 1e-10, 1e-18)
        for i, estimate in enumerate(result.estimates):
            self.assertAlmostEqual(matrix[i][i], estimate.standard_error ** 2,
                                   delta=tolerance)
            for j in range(count):
                self.assertAlmostEqual(matrix[i][j], matrix[j][i],
                                       delta=max(scale * 1e-12, 1e-18))
        eigenvalues = _symmetric_eigenvalues(matrix)
        self.assertGreaterEqual(min(eigenvalues), -max(scale * 1e-10, 1e-18))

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
        expected_covariance = ((1.25, -0.75), (-0.75, 0.75))
        for actual_row, expected_row in zip(result.covariance_matrix, expected_covariance):
            for actual_value, expected_value in zip(actual_row, expected_row):
                self.assertAlmostEqual(actual_value, expected_value, places=13)
        self._assert_covariance_matrix_properties(result)

    def test_covariance_matrix_tracks_original_order_after_qr_pivoting(self):
        x = [[-2.0, -1.0], [-1.0, 0.0], [0.0, 1.0],
             [1.0, 0.0], [2.0, 1.0]]
        y = [1.0, 2.0, 0.0, 3.0, -1.0]
        result = ols(y, x, predictor_names=("wide", "narrow"))
        self.assertEqual([item.name for item in result.estimates],
                         ["intercept", "wide", "narrow"])
        inverse_design_crossproduct = (
            (14.0 / 60.0, 4.0 / 60.0, -10.0 / 60.0),
            (4.0 / 60.0, 14.0 / 60.0, -20.0 / 60.0),
            (-10.0 / 60.0, -20.0 / 60.0, 50.0 / 60.0),
        )
        sigma_squared = result.sum_squared_residuals / result.residual_degrees_of_freedom
        for i, row in enumerate(inverse_design_crossproduct):
            for j, expected in enumerate(row):
                self.assertAlmostEqual(result.covariance_matrix[i][j],
                                       sigma_squared * expected, places=13)
        self._assert_covariance_matrix_properties(result)

    def test_intercept_can_be_disabled(self):
        result = ols([2.0, 4.0, 6.0, 8.0], [[1.0], [2.0], [3.0], [4.0]], include_intercept=False)
        self.assertEqual(len(result.estimates), 1)
        self.assertAlmostEqual(result.estimates[0].value, 2.0)
        self.assertAlmostEqual(result.r_squared, 1.0)
        self._assert_covariance_matrix_properties(result)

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

    def test_synthetic_heteroskedastic_and_serial_errors_exercise_hac(self):
        for error_process in ("heteroskedastic", "serial", "combined"):
            with self.subTest(error_process=error_process):
                x, y = _synthetic_factor_sample(error_process)
                classical = ols(y, x, predictor_names=("factor_a", "factor_b"))
                hac = ols(y, x, predictor_names=("factor_a", "factor_b"),
                          covariance="hac", hac_lags=5)
                self._assert_covariance_matrix_properties(classical)
                self._assert_covariance_matrix_properties(hac)
                for fit in (classical, hac):
                    self.assertAlmostEqual(fit.estimates[0].value, 0.002, delta=0.01)
                    self.assertAlmostEqual(fit.estimates[1].value, 0.75, delta=0.01)
                    self.assertAlmostEqual(fit.estimates[2].value, -0.30, delta=0.01)
                self.assertEqual(
                    tuple(item.value for item in classical.estimates),
                    tuple(item.value for item in hac.estimates),
                )
                relative_se_changes = [
                    abs(hac_item.standard_error / classical_item.standard_error - 1.0)
                    for classical_item, hac_item in zip(classical.estimates, hac.estimates)
                ]
                self.assertGreater(max(relative_se_changes), 0.05)
                for estimate in hac.estimates:
                    self.assertAlmostEqual(
                        estimate.p_value,
                        math.erfc(abs(estimate.t_statistic) / math.sqrt(2.0)),
                        places=14,
                    )

    def test_hac_covariance_changes_with_lag_without_assuming_direction(self):
        for error_process in ("serial", "combined"):
            with self.subTest(error_process=error_process):
                x, y = _synthetic_factor_sample(error_process)
                fits = [
                    ols(y, x, predictor_names=("factor_a", "factor_b"),
                        covariance="hac", hac_lags=lag)
                    for lag in (0, 1, 5)
                ]
                for fit in fits:
                    self._assert_covariance_matrix_properties(fit)
                max_difference = max(
                    abs(fits[0].covariance_matrix[i][j] - fits[2].covariance_matrix[i][j])
                    for i in range(len(fits[0].estimates))
                    for j in range(len(fits[0].estimates))
                )
                self.assertGreater(max_difference, 1e-10)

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

    def test_hac_full_covariance_matches_optional_statsmodels_reference(self):
        try:
            import numpy as np
            import statsmodels.api as sm
        except ImportError as error:
            self.skipTest(
                "independent HAC validation requires NumPy and Statsmodels; "
                "install statsmodels==0.14.4 to run this comparison: %s" % error
            )
        for error_process in ("heteroskedastic", "serial", "combined"):
            x, y = _synthetic_factor_sample(error_process)
            design = np.column_stack((np.ones(len(x)), np.asarray(x, dtype=float)))
            dependent = np.asarray(y, dtype=float)
            for lag in (0, 1, 5):
                for correction in (False, True):
                    with self.subTest(error_process=error_process, lag=lag,
                                      correction=correction):
                        reference = sm.OLS(dependent, design).fit(
                            cov_type="HAC",
                            cov_kwds={"maxlags": lag, "use_correction": correction},
                            use_t=False,
                        )
                        actual = ols(
                            y, x, predictor_names=("factor_a", "factor_b"),
                            covariance="hac", hac_lags=lag,
                            hac_small_sample_correction=correction,
                        )
                        reference_covariance = reference.cov_params()
                        np.testing.assert_allclose(
                            np.asarray(actual.covariance_matrix), reference_covariance,
                            rtol=1e-10, atol=1e-14,
                        )
                        for i, estimate in enumerate(actual.estimates):
                            self.assertAlmostEqual(estimate.value, reference.params[i], places=11)
                            self.assertAlmostEqual(estimate.standard_error, reference.bse[i], places=11)
                            self.assertAlmostEqual(estimate.t_statistic, reference.tvalues[i], places=9)
                            self.assertAlmostEqual(estimate.p_value, reference.pvalues[i], places=10)
                        self.assertEqual(actual.inference_reference, "asymptotic normal")
                        self.assertEqual(actual.hac_lags, lag)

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
        first_record = first["records"][0]
        second_record = second["records"][0]
        self.assertEqual(first_record["training_start"], days[0])
        self.assertEqual(first_record["training_end"], days[7])
        self.assertEqual(first_record["window_start"], days[0])
        self.assertEqual(first_record["window_end"], days[7])
        self.assertEqual(first_record["forecast_date"], days[8])
        self.assertEqual(first_record["observations"], 8)
        self.assertEqual(first_record["prediction"], second_record["prediction"])
        self.assertEqual(first_record["estimates"], second_record["estimates"])
        self.assertNotEqual(first_record["actual"], second_record["actual"])
        self.assertEqual(first["forecast_count"], 6)
        self.assertEqual(first, rolling_window_analysis(
            days, y, x, window=8, predictor_names=("MKT-RF",), step=2
        ))
        stability = first["coefficient_stability"]["MKT-RF"]
        self.assertGreater(stability["sample_standard_deviation"], 0.0)
        self.assertEqual(stability["first_estimate"], first_record["estimates"][1].value)
        self.assertEqual(stability["last_estimate"], first["records"][-1]["estimates"][1].value)
        self.assertAlmostEqual(stability["net_change"],
                               stability["last_estimate"] - stability["first_estimate"])
        self.assertIn("sign_changes", stability)

    def test_constant_exposures_are_stable_and_capm_ff3_ff5_shapes_are_correct(self):
        days, y, factors = _rolling_factor_panel()
        names = ("MKT-RF", "SMB", "HML", "RMW", "CMA")
        expected_coefficients = (0.003, 0.65, -0.22, 0.14, 0.31, -0.12)
        for model, count in (("CAPM", 1), ("FF3", 3), ("FF5", 5)):
            with self.subTest(model=model):
                result = rolling_window_analysis(
                    days, y, [row[:count] for row in factors], window=16,
                    predictor_names=names[:count], step=8,
                )
                self.assertGreater(result["forecast_count"], 0)
                expected_names = ["intercept"] + list(names[:count])
                for record in result["records"]:
                    self.assertEqual([estimate.name for estimate in record["estimates"]],
                                     expected_names)
                    self.assertEqual(len(record["estimates"]), count + 1)
                    self.assertEqual(record["observations"], 16)
                    self.assertTrue(math.isfinite(record["r_squared"]))
                    self.assertTrue(math.isfinite(record["adjusted_r_squared"]))
                    if model == "FF5":
                        self.assertAlmostEqual(record["r_squared"], 1.0, places=11)
                    for estimate in record["estimates"]:
                        self.assertTrue(math.isfinite(estimate.value))
                        self.assertTrue(math.isfinite(estimate.standard_error))
                        self.assertTrue(math.isfinite(estimate.t_statistic))
                        self.assertTrue(math.isfinite(estimate.p_value))
                if model == "FF5":
                    stability = result["coefficient_stability"]
                    for index, name in enumerate(("intercept",) + names):
                        self.assertAlmostEqual(stability[name]["mean"],
                                               expected_coefficients[index], places=10)
                        self.assertAlmostEqual(stability[name]["sample_standard_deviation"],
                                               0.0, delta=1e-10)
                        self.assertAlmostEqual(stability[name]["net_change"],
                                               0.0, delta=1e-10)

    def test_exposure_change_halfway_appears_in_late_rolling_windows(self):
        days, y, factors = _rolling_factor_panel(observations=60, change_at=30)
        result = rolling_window_analysis(
            days, y, factors, window=15,
            predictor_names=("MKT-RF", "SMB", "HML", "RMW", "CMA"), step=5,
        )
        records = result["records"]
        self.assertEqual(records[0]["window_start"], days[0])
        self.assertEqual(records[0]["window_end"], days[14])
        self.assertEqual(records[0]["forecast_date"], days[15])
        self.assertEqual(records[-1]["window_start"], days[40])
        self.assertEqual(records[-1]["window_end"], days[54])
        self.assertAlmostEqual(records[0]["estimates"][1].value, 0.65, places=10)
        self.assertAlmostEqual(records[-1]["estimates"][1].value, 1.25, places=10)
        stability = result["coefficient_stability"]["MKT-RF"]
        self.assertAlmostEqual(stability["first_estimate"], 0.65, places=10)
        self.assertAlmostEqual(stability["last_estimate"], 1.25, places=10)
        self.assertAlmostEqual(stability["net_change"], 0.60, places=10)

    def test_rolling_classical_and_hac_inference_share_coefficients(self):
        x, y = _synthetic_factor_sample("combined", observations=180)
        days = [date.fromordinal(date(2021, 1, 1).toordinal() + i)
                for i in range(len(y))]
        names = ("factor_a", "factor_b")
        classical = rolling_window_analysis(
            days, y, x, window=80, predictor_names=names, step=40,
        )
        hac = rolling_window_analysis(
            days, y, x, window=80, predictor_names=names, step=40,
            covariance="hac", hac_lags=5,
        )
        self.assertEqual(classical["records"][0]["covariance_type"], "classical")
        self.assertEqual(hac["records"][0]["covariance_type"], "hac")
        self.assertEqual(hac["records"][0]["hac_lags"], 5)
        for classic_estimate, hac_estimate in zip(
                classical["records"][0]["estimates"], hac["records"][0]["estimates"]):
            self.assertEqual(classic_estimate.value, hac_estimate.value)
        self.assertGreater(max(
            abs(classic.standard_error - robust.standard_error)
            for classic, robust in zip(classical["records"][0]["estimates"],
                                       hac["records"][0]["estimates"])
        ), 1e-10)

    def test_date_alignment_inner_joins_and_subtracts_matching_risk_free_rate(self):
        days = [date(2024, 1, day) for day in (2, 3, 4, 5, 6)]
        factor_days = (days[0], days[1], days[3], days[4])
        factors = [
            DailyFactorObservation(day, 0.01 * index, 0.002, -0.003,
                                  0.004, -0.005, 0.001 * (index + 1))
            for index, day in enumerate(factor_days)
        ]
        portfolio_days = (days[0], days[1], days[2], days[4])
        portfolio_rows = [(day, [0.02 + index / 100.0] * 25)
                          for index, day in enumerate(portfolio_days)]
        aligned_days, returns, x = align_portfolio_panel(portfolio_rows, factors)
        self.assertEqual(aligned_days, [days[0], days[1], days[4]])
        for actual, expected in zip([row[0] for row in returns], [0.019, 0.028, 0.046]):
            self.assertAlmostEqual(actual, expected, places=14)
        self.assertEqual(x[1], [0.01, 0.002, -0.003, 0.004, -0.005])
        with self.assertRaisesRegex(ValueError, "portfolio dates"):
            align_portfolio_panel(list(reversed(portfolio_rows)), factors)
        with self.assertRaisesRegex(ValueError, "factor dates"):
            align_portfolio_panel(portfolio_rows, list(reversed(factors)))
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            align_portfolio_panel(portfolio_rows, factors + [factors[-1]])

    def test_rolling_hac_lags_must_fit_each_window(self):
        days, y, x = _rolling_factor_panel(observations=32)
        names = ("MKT-RF", "SMB", "HML")
        for invalid_lags in (-1, 16, True):
            with self.subTest(hac_lags=invalid_lags):
                with self.assertRaisesRegex(ValueError, "hac_lags"):
                    rolling_window_analysis(
                        days, y, [row[:3] for row in x], window=16,
                        predictor_names=names, covariance="hac",
                        hac_lags=invalid_lags,
                    )
        with self.assertRaisesRegex(ValueError, "requires covariance"):
            rolling_window_analysis(
                days, y, [row[:3] for row in x], window=16,
                predictor_names=names, hac_lags=2,
            )

    def test_rolling_window_rejects_bad_shapes_windows_dates_and_missing_data(self):
        days = [date(2024, 1, i + 1) for i in range(8)]
        x = [[float(i)] for i in range(8)]
        y = [0.1 * i for i in range(8)]
        with self.assertRaisesRegex(ValueError, "window"):
            rolling_window_analysis(days, y, x, window=2, predictor_names=("x",))
        with self.assertRaisesRegex(ValueError, "window must be an integer"):
            rolling_window_analysis(days, y, x, window=True, predictor_names=("x",))
        with self.assertRaisesRegex(ValueError, "shorter than"):
            rolling_window_analysis(days, y, x, window=len(days), predictor_names=("x",))
        with self.assertRaisesRegex(ValueError, "positive integer"):
            rolling_window_analysis(days, y, x, window=4, predictor_names=("x",), step=0)
        with self.assertRaisesRegex(ValueError, "positive integer"):
            rolling_window_analysis(days, y, x, window=4, predictor_names=("x",), step=True)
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
