"""Analytical checks for the initial optimizer foundation."""
from datetime import date, timedelta
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portfolio import AssetReturns
from portfolio_optimization import (estimate_returns, minimum_variance, mean_variance,
                                    target_return, maximum_sharpe, efficient_frontier, evaluate_holdout)


class OptimizationTests(unittest.TestCase):
    def setUp(self):
        days = [date(2024, 1, 1) + timedelta(days=i) for i in range(4)]
        self.assets = [AssetReturns('A', list(zip(days, [.01, -.01, .01, -.01]))),
                       AssetReturns('B', list(zip(days, [.02, .02, -.02, -.02])))]

    def test_minimum_variance_analytical_solution(self):
        result = minimum_variance(estimate_returns(self.assets))
        self.assertTrue(result.success, result.message)
        self.assertAlmostEqual(result.weights[0][1], .8, places=7)
        self.assertAlmostEqual(result.weights[1][1], .2, places=7)
        self.assertLess(result.constraint_error, 1e-8)

    def test_minimum_bound_and_infeasible_bounds(self):
        estimates = estimate_returns(self.assets)
        result = minimum_variance(estimates, minimum=[0, .4])
        self.assertTrue(result.success, result.message)
        self.assertAlmostEqual(result.weights[1][1], .4, places=7)
        with self.assertRaisesRegex(ValueError, 'infeasible'):
            minimum_variance(estimates, minimum=[.6, .6])

    def test_mean_variance_and_target_analytical(self):
        e = replace(estimate_returns(self.assets, 1), expected_returns=(.01, .03))
        target = target_return(e, .02)
        self.assertTrue(target.success, target.message)
        self.assertAlmostEqual(target.weights[0][1], .5, places=7)
        result = mean_variance(e, risk_aversion=1000)
        self.assertTrue(result.success, result.message)
        # sigma_A^2=0.00013333, sigma_B^2=0.00053333, covariance=0.
        self.assertAlmostEqual(result.weights[0][1], .77, places=6)
        with self.assertRaisesRegex(ValueError, 'infeasible'):
            target_return(e, .04)
        with self.assertRaises(ValueError):
            mean_variance(e, risk_aversion=0)

    def test_sharpe_analytical_and_nonpositive_excess(self):
        e = replace(estimate_returns(self.assets, 1), expected_returns=(.01, .02))
        result = maximum_sharpe(e)
        self.assertTrue(result.success, result.message)
        self.assertAlmostEqual(result.weights[0][1], 2/3, places=5)
        with self.assertRaisesRegex(ValueError, 'positive expected excess'):
            maximum_sharpe(e, risk_free_rate=.03)
        with self.assertRaises(ValueError):
            maximum_sharpe(e, risk_free_rate=float('nan'))

    def test_frontier_order_and_boundaries(self):
        e = replace(estimate_returns(self.assets, 1), expected_returns=(.01, .03))
        results = efficient_frontier(e, points=4, maximum=[1, .7])
        self.assertTrue(all(r.success for r in results), [r.message for r in results])
        self.assertEqual(sorted(r.expected_return for r in results), [r.expected_return for r in results])
        self.assertAlmostEqual(results[-1].weights[1][1], .7, places=6)

    def test_zero_and_singular_covariance(self):
        days = [date(2024, 1, 1) + timedelta(days=i) for i in range(4)]
        a = AssetReturns('A', list(zip(days, [.01]*4)))
        b = AssetReturns('B', list(zip(days, [.02]*4)))
        e = estimate_returns([a, b], 1)
        result = maximum_sharpe(e)
        self.assertFalse(result.success)
        self.assertIsNone(result.sharpe_ratio)
        singular = estimate_returns([self.assets[0], AssetReturns('B', self.assets[0].observations)], 1)
        self.assertTrue(mean_variance(singular).success)

    def test_zero_volatility_positive_excess_and_near_singular(self):
        days = [date(2024, 1, 1) + timedelta(days=i) for i in range(4)]
        cash = AssetReturns('cash', list(zip(days, [.01]*4)))
        e = estimate_returns([cash, self.assets[1]], 1)
        self.assertFalse(maximum_sharpe(e).success)
        almost = AssetReturns('B', [(day, value + delta) for (day, value), delta
                                     in zip(self.assets[0].observations, [1e-8, -1e-8, -1e-8, 1e-8])])
        result = target_return(replace(estimate_returns([self.assets[0], almost], 1),
                                       expected_returns=(-.02, -.01)), -.015)
        self.assertTrue(result.success, result.message)
        self.assertAlmostEqual(result.weights[0][1], .5, places=6)

    def test_dimensions_and_target_constraints(self):
        e = estimate_returns(self.assets, 1)
        with self.assertRaises(ValueError):
            mean_variance(replace(e, expected_returns=(1.,)))
        with self.assertRaises(ValueError):
            minimum_variance(replace(e, expected_returns=(1.,)))
        with self.assertRaises(ValueError):
            minimum_variance(replace(e, expected_returns=(float('nan'), 0.)))
        with self.assertRaises(ValueError):
            target_return(e, 0., maximum=[.4, .4])
        e = replace(e, expected_returns=(.01, .03))
        with self.assertRaises(ValueError):
            target_return(e, .029, maximum=[1., .5])

    def test_holdout_does_not_change_training_estimates_or_weights(self):
        days = [date(2024, 1, 1) + timedelta(days=i) for i in range(12)]
        a = AssetReturns('A', list(zip(days, [.01, -.01] * 6)))
        b = AssetReturns('B', list(zip(days, [.02, .02, -.02, -.02] * 3)))
        first = evaluate_holdout([a, b], training_fraction=.5)
        changed = list(a.observations)
        changed[8] = (days[8], .4)
        second = evaluate_holdout([AssetReturns('A', changed), b], training_fraction=.5)
        self.assertEqual(first.estimates, second.estimates)
        self.assertEqual(first.optimization.weights, second.optimization.weights)
        self.assertNotEqual(first.cumulative_return, second.cumulative_return)
        self.assertLess(first.training_end, first.holdout_start)


if __name__ == '__main__':
    unittest.main()
