"""Hand-calculated tests for portfolio risk statistics."""
from datetime import date
from pathlib import Path
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portfolio import AssetReturns, Portfolio, PortfolioObservation, PortfolioResult, ReturnPanel, align_returns, portfolio_returns
from portfolio_statistics import asset_statistics, covariance_volatility, maximum_drawdown, realized_volatility

DAYS = tuple(date(2024, 1, i) for i in range(1, 6))


def panel(*columns):
    return align_returns([AssetReturns(chr(65 + i), list(zip(DAYS, col))) for i, col in enumerate(columns)])


class PortfolioStatisticsTests(unittest.TestCase):
    def test_covariance_correlation_and_constant_asset(self):
        stats = asset_statistics(panel([0, .1, .2], [0, .2, .4], [.2, .1, 0], [.1, .1, .1]))
        self.assertEqual(stats.assets, ('A', 'B', 'C', 'D'))
        self.assertEqual((stats.observations, stats.start_date, stats.end_date), (3, DAYS[0], DAYS[2]))
        self.assertAlmostEqual(stats.covariance[0][0], .01)
        self.assertAlmostEqual(stats.covariance[0][1], .02)
        self.assertAlmostEqual(stats.covariance[0][2], -.01)
        self.assertAlmostEqual(stats.correlation[0][0], 1)
        self.assertAlmostEqual(stats.correlation[0][1], 1)
        self.assertAlmostEqual(stats.correlation[0][2], -1)
        self.assertIsNone(stats.correlation[3][3])
        self.assertIsNone(stats.correlation[0][3])
        self.assertEqual(stats.covariance[3][3], 0)
        for i in range(4):
            for j in range(4):
                self.assertEqual(stats.covariance[i][j], stats.covariance[j][i])
        self.assertEqual(stats, asset_statistics(panel([0, .1, .2], [0, .2, .4], [.2, .1, 0], [.1, .1, .1])))

    def test_volatility_matches_daily_rebalanced_but_not_drifting_weights(self):
        data = [AssetReturns('A', list(zip(DAYS, [0, .1, .2, -.1]))),
                AssetReturns('B', list(zip(DAYS, [.1, 0, -.1, .2])))]
        stats = asset_statistics(align_returns(data))
        weights = [('A', .6), ('B', .4)]
        daily = portfolio_returns(Portfolio(weights, 'daily'), data)
        hold = portfolio_returns(Portfolio(weights, 'buy_and_hold'), data)
        covariance = covariance_volatility(stats, weights, 100)
        realized = realized_volatility(daily, 100)
        self.assertAlmostEqual(covariance.daily, realized.daily, places=14)
        self.assertAlmostEqual(covariance.annualized, realized.daily * 10)
        self.assertAlmostEqual(realized_volatility(daily, 4).annualized, realized.daily * 2)
        self.assertNotAlmostEqual(realized_volatility(hold).daily, covariance.daily, places=8)
        self.assertEqual(covariance.method, 'static_covariance')
        for bad in ([('B', .4), ('A', .6)], [('A', 1)], [('A', -.1), ('B', 1.1)]):
            with self.subTest(weights=bad), self.assertRaises(ValueError):
                covariance_volatility(stats, bad)
        for invalid in (0, -1, 2.5, True):
            with self.subTest(periods=invalid), self.assertRaises(ValueError):
                realized_volatility(daily, invalid)

    def test_insufficient_or_invalid_inputs(self):
        with self.assertRaisesRegex(ValueError, 'at least 2'):
            asset_statistics(panel([.1]))
        with self.assertRaisesRegex(ValueError, 'dimensions'):
            asset_statistics(ReturnPanel(('A', 'B'), ((DAYS[0], (.1,)), (DAYS[1], (.2,))), ()))
        for vals in ([math.nan, 0], [-1.1, 0]):
            rows = tuple((DAYS[i], (value,)) for i, value in enumerate(vals))
            with self.assertRaises(ValueError):
                asset_statistics(ReturnPanel(('A',), rows, ()))
        single = PortfolioResult((PortfolioObservation(DAYS[0], 0, ()),), 'daily', 'intersection', ())
        with self.assertRaisesRegex(ValueError, 'at least 2'):
            realized_volatility(single)

    def test_drawdown_compounds_and_dates(self):
        result = maximum_drawdown(zip(DAYS, [.1, -.2, .1, -.25, .5]))
        self.assertAlmostEqual(result.peak_wealth, 1.1)
        self.assertAlmostEqual(result.trough_wealth, 1.1 * .8 * 1.1 * .75)
        self.assertAlmostEqual(result.maximum_drawdown, -.34)
        self.assertEqual((result.peak_date, result.trough_date), (DAYS[0], DAYS[3]))
        initial_peak = maximum_drawdown([(DAYS[0], -.2)])
        self.assertIsNone(initial_peak.peak_date)
        self.assertEqual(initial_peak.trough_date, DAYS[0])

    def test_drawdown_no_loss_total_loss_and_validation(self):
        no_loss = maximum_drawdown(zip(DAYS, [0, .1, 0]))
        self.assertEqual((no_loss.maximum_drawdown, no_loss.peak_date, no_loss.trough_date), (0, None, None))
        loss = maximum_drawdown([(DAYS[0], .1), (DAYS[1], -1), (DAYS[2], 1)])
        self.assertEqual(loss.maximum_drawdown, -1)
        self.assertEqual((loss.peak_date, loss.trough_date, loss.trough_wealth), (DAYS[0], DAYS[1], 0))
        for rows in ([], [(DAYS[0], -1.01)], [(DAYS[0], math.nan)], [(DAYS[1], 0), (DAYS[0], 0)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                maximum_drawdown(rows)


if __name__ == '__main__':
    unittest.main()
