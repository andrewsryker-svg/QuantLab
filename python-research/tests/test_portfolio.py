"""Hand-calculated portfolio and alignment checks."""
from datetime import date
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portfolio import AssetReturns, Portfolio, align_returns, portfolio_returns
from analyze_market_returns import historical_var_expected_shortfall
from factor_regression import ols

D1, D2, D3 = (date(2024, 1, n) for n in (2, 3, 4))


class PortfolioTests(unittest.TestCase):
    def setUp(self):
        self.series = [AssetReturns("A", [(D1, 0.10), (D2, 0.10), (D3, 0.0)]),
                       AssetReturns("B", [(D1, -0.10), (D2, -0.10), (D3, 0.0)])]

    def test_rebalancing_and_drift(self):
        daily = portfolio_returns(Portfolio([("A", .5), ("B", .5)]), self.series)
        hold = portfolio_returns(Portfolio([("A", .5), ("B", .5)], "buy_and_hold"), self.series)
        self.assertAlmostEqual(daily.returns[0], 0.0)
        self.assertAlmostEqual(daily.returns[1], 0.0)
        self.assertAlmostEqual(hold.returns[1], .01)
        self.assertAlmostEqual(dict(hold.observations[1].weights)["A"], .55)
        self.assertAlmostEqual(dict(hold.observations[2].weights)["A"], .605 / 1.01)
        self.assertEqual(daily.dates, (D1, D2, D3))
        self.assertEqual(hold, portfolio_returns(Portfolio([("A", .5), ("B", .5)], "buy_and_hold"), self.series))

    def test_multi_asset_unequal_and_extreme_returns(self):
        data = [AssetReturns("A", [(D1, -1), (D2, 0)]),
                AssetReturns("B", [(D1, 2), (D2, 0)]),
                AssetReturns("C", [(D1, 0), (D2, 0)])]
        result = portfolio_returns(Portfolio([("A", .2), ("B", .3), ("C", .5)]), data)
        self.assertAlmostEqual(result.returns[0], .4)
        self.assertEqual(result.returns[1], 0)
        hold = portfolio_returns(Portfolio([("A", .2), ("B", .3), ("C", .5)], "buy_and_hold"), data)
        self.assertEqual(dict(hold.observations[1].weights)["A"], 0)
        with self.assertRaisesRegex(ValueError, "wealth"):
            portfolio_returns(Portfolio([("A", 1)], "buy_and_hold"), data[:1])

    def test_alignment_exclusions_and_sorted_dates(self):
        data = [AssetReturns("A", [(D3, .3), (D1, .1)]),
                AssetReturns("B", [(D2, .2), (D1, .1)])]
        panel = align_returns(data)
        self.assertEqual(panel.rows, ((D1, (.1, .1)),))
        self.assertEqual([(x.day, x.missing_assets) for x in panel.excluded_dates],
                         [(D2, ("A",)), (D3, ("B",))])
        result = portfolio_returns(Portfolio([("B", .25), ("A", .75)]), data)
        self.assertEqual(result.excluded_dates, panel.excluded_dates)
        self.assertAlmostEqual(result.returns[0], .1)

    def test_future_returns_do_not_change_prior_results(self):
        changed = [AssetReturns("A", [(D1, .1), (D2, .1), (D3, 2)]), self.series[1]]
        for policy in ("daily", "buy_and_hold"):
            p = Portfolio([("A", .5), ("B", .5)], policy)
            self.assertEqual(portfolio_returns(p, self.series).observations[:2],
                             portfolio_returns(p, changed).observations[:2])

    def test_invalid_inputs(self):
        for weights in ([], [("A", .4), ("B", .4)], [("A", -.1), ("B", 1.1)],
                        [("A", float('nan'))], [("A", .5), ("A", .5)]):
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                portfolio_returns(Portfolio(weights), self.series)
        with self.assertRaisesRegex(ValueError, "rebalancing"):
            portfolio_returns(Portfolio([("A", 1)], "monthly"), self.series)
        with self.assertRaisesRegex(ValueError, "match exactly"):
            portfolio_returns(Portfolio([("A", 1)]), self.series)
        for data in ([AssetReturns("A", [])], [AssetReturns("A", [(D1, None)])],
                     [AssetReturns("A", [(D1, float('inf'))])],
                     [AssetReturns("A", [(D1, -1.01)])],
                     [AssetReturns("A", [(D1, 0), (D1, 0)])],
                     [self.series[0], self.series[0]],
                     [AssetReturns("A", [(D1, 0)]), AssetReturns("B", [(D2, 0)])]):
            with self.subTest(data=data), self.assertRaises(ValueError):
                align_returns(data)
        with self.assertRaisesRegex(ValueError, "alignment policy"):
            align_returns(self.series, policy="outer")

    def test_values_can_feed_existing_research_functions(self):
        result = portfolio_returns(Portfolio([("A", .75), ("B", .25)]), self.series)
        self.assertIn("var_loss_percent", historical_var_expected_shortfall(list(result.returns), .8))
        fit = ols(result.returns, [[0.0], [1.0], [2.0]], predictor_names=("factor",))
        self.assertEqual(fit.observations, 3)


if __name__ == "__main__":
    unittest.main()
