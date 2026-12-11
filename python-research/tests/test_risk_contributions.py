"""Hand calculations for static portfolio volatility contributions."""
from datetime import date
from pathlib import Path
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portfolio import AssetReturns, align_returns
from portfolio_statistics import AssetStatistics, asset_statistics, risk_contributions


def stats(matrix, observations=10):
    names = tuple(chr(65 + i) for i in range(len(matrix)))
    return AssetStatistics(names, observations, date(2024, 1, 1), date(2024, 1, 10),
                           tuple(tuple(row) for row in matrix), ())


class RiskContributionTests(unittest.TestCase):
    def test_uncorrelated_hand_calculation(self):
        result = risk_contributions(stats([[.04, 0], [0, .09]]), [('A', .6), ('B', .4)])
        self.assertAlmostEqual(result.portfolio_variance, .0288)
        self.assertAlmostEqual(result.portfolio_volatility, math.sqrt(.0288))
        self.assertAlmostEqual(result.marginal[0], .024 / math.sqrt(.0288))
        self.assertAlmostEqual(result.component[0], .0144 / math.sqrt(.0288))
        self.assertAlmostEqual(result.percentage[0], .5)
        self.assertAlmostEqual(result.percentage[1], .5)
        self.assertAlmostEqual(math.fsum(result.component), result.portfolio_volatility)
        self.assertAlmostEqual(result.reconciliation_error, 0)
        self.assertEqual(result.assets, ('A', 'B'))
        self.assertEqual(result.weights, (.6, .4))

    def test_negative_component_and_zero_weight(self):
        covariance = stats([[.04, -.015, 0], [-.015, .01, 0], [0, 0, .09]])
        result = risk_contributions(covariance, [('A', .8), ('B', .2), ('C', 0)])
        self.assertLess(result.marginal[1], 0)
        self.assertLess(result.component[1], 0)
        self.assertLess(result.percentage[1], 0)
        self.assertEqual(result.component[2], 0)
        self.assertAlmostEqual(sum(result.percentage), 1)
        self.assertAlmostEqual(sum(result.component), result.portfolio_volatility)

    def test_perfect_correlation_and_singular_covariance(self):
        s = stats([[.04, .06], [.06, .09]])
        result = risk_contributions(s, [('A', .5), ('B', .5)])
        self.assertAlmostEqual(result.portfolio_volatility, .25)
        self.assertAlmostEqual(result.marginal[0], .2)
        self.assertAlmostEqual(result.marginal[1], .3)
        self.assertAlmostEqual(result.component[0], .1)
        self.assertAlmostEqual(result.component[1], .15)
        self.assertEqual(result, risk_contributions(s, [('A', .5), ('B', .5)]))

    def test_zero_volatility_is_explicitly_undefined(self):
        result = risk_contributions(stats([[.04, -.04], [-.04, .04]]), [('A', .5), ('B', .5)])
        self.assertEqual(result.portfolio_volatility, 0)
        self.assertEqual(result.portfolio_variance, 0)
        self.assertEqual(result.marginal, (None, None))
        self.assertEqual(result.component, (None, None))
        self.assertEqual(result.percentage, (None, None))
        self.assertIsNone(result.reconciliation_error)

    def test_small_scale_and_real_aligned_panel(self):
        data = [AssetReturns('A', [(date(2024, 1, i), v) for i, v in enumerate([-.01, 0, .01], 1)]),
                AssetReturns('B', [(date(2024, 1, i), v) for i, v in enumerate([-.02, 0, .02], 1)])]
        result = risk_contributions(asset_statistics(align_returns(data)), [('A', .4), ('B', .6)])
        self.assertAlmostEqual(result.portfolio_volatility, .016)
        self.assertAlmostEqual(sum(result.component), .016)
        tiny = risk_contributions(stats([[1e-24, 0], [0, 4e-24]]), [('A', .5), ('B', .5)])
        self.assertAlmostEqual(sum(tiny.component) / tiny.portfolio_volatility, 1)

    def test_invalid_inputs(self):
        good = stats([[.04, 0], [0, .09]])
        for weights in ([('B', .5), ('A', .5)], [('A', 1)], [('A', -.1), ('B', 1.1)],
                        [('A', .4), ('B', .4)], [('A', float('nan')), ('B', .5)]):
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                risk_contributions(good, weights)
        with self.assertRaisesRegex(ValueError, 'at least 2'):
            risk_contributions(stats([[.04, 0], [0, .09]], 1), [('A', .5), ('B', .5)])
        with self.assertRaisesRegex(ValueError, 'symmetric'):
            risk_contributions(stats([[.04, .01], [0, .09]]), [('A', .5), ('B', .5)])
        with self.assertRaises(ValueError):
            risk_contributions(stats([[-1, 0], [0, -1]]), [('A', .5), ('B', .5)])


if __name__ == '__main__':
    unittest.main()
