"""Hand-calculated portfolio tail risk and prior-only backtest tests."""
from datetime import date, timedelta
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portfolio import AssetReturns, Portfolio, PortfolioObservation, PortfolioResult, portfolio_returns
from portfolio_tail_risk import historical_tail_risk, gaussian_tail_risk, historical_var_backtest


def result(values):
    days = [date(2020, 1, 1) + timedelta(days=i) for i in range(len(values))]
    return PortfolioResult(tuple(PortfolioObservation(day, value, ()) for day, value in zip(days, values)),
                           'daily', 'intersection', ())


class PortfolioTailRiskTests(unittest.TestCase):
    def test_historical_interpolation_ties_and_units(self):
        risk = historical_tail_risk(result([-.10, -.05, -.02, .01, .03]), .8)
        self.assertAlmostEqual(risk.var_loss, .06)
        self.assertAlmostEqual(risk.expected_shortfall_loss, .10)
        self.assertEqual(risk.tail_observations, 1)
        ties = historical_tail_risk(result([-.1, -.1, .1, .1]), .95)
        self.assertEqual(ties.tail_observations, 2)
        self.assertAlmostEqual(ties.expected_shortfall_loss, .1)
        gains = historical_tail_risk(result([.01, .02, .03]), .95)
        self.assertLess(gains.var_loss, 0)
        for confidence in (.95, .99, .5):
            self.assertEqual(historical_tail_risk(result([-.1, .1]), confidence).confidence_level, confidence)

    def test_gaussian_known_values_and_zero_variance(self):
        # [-0.1, 0, 0.1] has sample mean 0 and sample SD 0.1.
        risk = gaussian_tail_risk(result([-.1, 0, .1]), .95)
        self.assertAlmostEqual(risk.var_loss, .1644853626951472, places=13)
        self.assertAlmostEqual(risk.expected_shortfall_loss, .2062712807507425, places=13)
        constant = gaussian_tail_risk(result([.02, .02, .02]), .99)
        self.assertAlmostEqual(constant.var_loss, -.02)
        self.assertAlmostEqual(constant.expected_shortfall_loss, -.02)
        self.assertIsNone(constant.tail_observations)

    def test_backtest_dates_strict_ties_and_no_lookahead(self):
        # At .8 with initial window [-.1, 0], cutoff is -.08.
        values = [-.1, 0, -.09, -.07, .2]
        risk = historical_var_backtest(result(values), window=2, confidence_level=.8)
        self.assertEqual(risk.evaluation_observations, 3)
        self.assertEqual(risk.breach_count, 1)
        self.assertEqual(risk.breach_dates, (date(2020, 1, 3),))
        self.assertAlmostEqual(risk.observed_breach_rate, 1/3)
        self.assertAlmostEqual(risk.expected_breach_rate, .2)
        self.assertAlmostEqual(risk.breach_rate_difference, 1/3 - .2)
        changed_future = historical_var_backtest(result(values[:3] + [-.9, -.9]), window=2, confidence_level=.8)
        self.assertEqual(changed_future.breach_dates[0], risk.breach_dates[0])
        ties = historical_var_backtest(result([-.1, -.1, -.1]), window=2, confidence_level=.95)
        self.assertEqual(ties.breach_count, 0)

    def test_real_portfolio_integration(self):
        days = [date(2020, 1, 1) + timedelta(days=i) for i in range(4)]
        assets = [AssetReturns('A', list(zip(days, [-.1, 0, .1, -.2]))),
                  AssetReturns('B', list(zip(days, [0, 0, 0, 0])))]
        portfolio = portfolio_returns(Portfolio([('A', .5), ('B', .5)], 'buy_and_hold'), assets)
        self.assertEqual(historical_tail_risk(portfolio).observations, 4)
        self.assertEqual(gaussian_tail_risk(portfolio).observations, 4)
        self.assertEqual(historical_var_backtest(portfolio, window=2).evaluation_observations, 2)

    def test_invalid_inputs_and_dates(self):
        for confidence in (0, 1, -.1, float('nan'), True, 5e-324):
            for fn in (historical_tail_risk, gaussian_tail_risk):
                with self.subTest(fn=fn.__name__, confidence=confidence), self.assertRaises(ValueError):
                    fn(result([0, .1]), confidence)
        for vals in ([], [0], [0, float('inf')], [0, -1.01]):
            for fn in (historical_tail_risk, gaussian_tail_risk):
                with self.subTest(fn=fn.__name__, vals=vals), self.assertRaises(ValueError):
                    fn(result(vals))
        for window in (1, 3, True, 2.5):
            with self.subTest(window=window), self.assertRaises(ValueError):
                historical_var_backtest(result([0, 0, 0]), window=window)
        bad = PortfolioResult((PortfolioObservation(date(2020,1,2), 0, ()),
                               PortfolioObservation(date(2020,1,1), 0, ())), 'daily', 'intersection', ())
        with self.assertRaisesRegex(ValueError, 'increasing'):
            historical_tail_risk(bad)


if __name__ == '__main__':
    unittest.main()
