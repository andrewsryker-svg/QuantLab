"""Deterministic tests for arithmetic factor attribution."""
from dataclasses import replace
from datetime import date, timedelta
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyze_market_returns import Observation
from factor_regression import DailyFactorObservation
from portfolio import PortfolioObservation, PortfolioResult
from portfolio_attribution import factor_attribution


def sample(count=5, n=80):
    factors, observations = [], []
    beta = (.8, -.3, .2, .4, -.25)
    for i in range(n):
        day = date(2020, 1, 1) + timedelta(days=i)
        x = (math.sin(i*.37)*.01, math.cos(i*.23)*.01,
             math.sin(i*.17+.3)*.01, math.cos(i*.11+.2)*.01,
             math.sin(i*.07+.4)*.01)
        rf = .0001 + (i % 3)*.00001
        factors.append(DailyFactorObservation(day, *x, rf))
        value = rf + .001 + math.fsum(beta[j]*x[j] for j in range(count))
        observations.append(PortfolioObservation(day, value, ()))
    return PortfolioResult(tuple(observations), 'daily', 'intersection', ()), factors


class AttributionTests(unittest.TestCase):
    def test_models_recover_exposures_and_reconcile(self):
        names = ('MKT-RF', 'SMB', 'HML', 'RMW', 'CMA')
        expected = (.8, -.3, .2, .4, -.25)
        for model, count in (('CAPM', 1), ('FF3', 3), ('FF5', 5)):
            with self.subTest(model=model):
                portfolio, factors = sample(count)
                result = factor_attribution(portfolio, factors, model=model)
                self.assertEqual(result.mode, 'in_sample')
                self.assertAlmostEqual(result.fit.estimates[0].value, .001, places=12)
                for i in range(count):
                    self.assertAlmostEqual(result.fit.estimates[i+1].value, expected[i], places=11)
                for record in result.records:
                    self.assertEqual(tuple(n for n, _ in record.factors), names[:count])
                    self.assertAlmostEqual(record.residual, 0, delta=1e-13)
                    self.assertAlmostEqual(record.actual_return, record.predicted_return + record.residual, places=13)
                    self.assertAlmostEqual(record.reconciliation_error, 0, delta=1e-15)
                total = result.totals
                self.assertAlmostEqual(total.actual_return, total.risk_free + total.alpha +
                                       sum(v for _, v in total.factors) + total.residual, places=13)
                self.assertTrue(any(value < 0 for row in result.records for _, value in row.factors))
                self.assertEqual(result, factor_attribution(portfolio, factors, model=model))

    def test_out_of_sample_no_future_fit_and_selection(self):
        p, factors = sample(3)
        first = factor_attribution(p, factors, model='FF3', training_fraction=.5)
        modified = list(p.observations)
        modified[45] = replace(modified[45], portfolio_return=modified[45].portfolio_return + .2)
        changed = factor_attribution(replace(p, observations=tuple(modified)), factors, model='FF3', training_fraction=.5)
        self.assertEqual(first.fit, changed.fit)
        self.assertEqual(first.records[5].predicted_return, changed.records[5].predicted_return)
        self.assertAlmostEqual(changed.records[5].residual - first.records[5].residual, .2)
        self.assertLess(first.estimation_end, first.evaluation_start)
        selected = factor_attribution(p, factors, model='FF3', training_fraction=.5,
                                      evaluation_start=factors[50].day, evaluation_end=factors[55].day)
        self.assertEqual(len(selected.records), 6)
        self.assertEqual(selected.records[0].day, factors[50].day)
        self.assertEqual(first.fit, selected.fit)

    def test_alignment_and_ff3_reader_shape(self):
        p, factors = sample(3)
        observations = tuple(row for i, row in enumerate(p.observations) if i != 4)
        ff3 = [Observation(f.day, f.market_excess, f.smb, f.hml, f.risk_free)
               for i, f in enumerate(factors) if i != 5]
        result = factor_attribution(replace(p, observations=observations), ff3, model='FF3')
        self.assertEqual(result.portfolio_dates_without_factors, (factors[5].day,))
        self.assertEqual(result.factor_dates_without_portfolio, (factors[4].day,))
        self.assertEqual(len(result.records), 78)
        with self.assertRaisesRegex(ValueError, 'missing required field'):
            factor_attribution(p, ff3, model='FF5')

    def test_invalid_inputs(self):
        p, factors = sample(5)
        for model in ('ff3', 'bad'):
            with self.assertRaises(ValueError): factor_attribution(p, factors, model=model)
        for fraction in (0, 1, True, .01, float('nan')):
            with self.assertRaises(ValueError): factor_attribution(p, factors, model='FF5', training_fraction=fraction)
        with self.assertRaises(ValueError): factor_attribution(replace(p, observations=p.observations[:6]), factors, model='FF5')
        with self.assertRaises(ValueError): factor_attribution(p, list(reversed(factors)), model='FF5')
        bad = list(p.observations); bad[3] = replace(bad[3], portfolio_return=float('nan'))
        with self.assertRaises(ValueError): factor_attribution(replace(p, observations=tuple(bad)), factors)
        factors[3] = replace(factors[3], hml=float('inf'))
        with self.assertRaises(ValueError): factor_attribution(p, factors)
        with self.assertRaises(ValueError): factor_attribution(p, factors, evaluation_start=date(2100, 1, 1))


if __name__ == '__main__':
    unittest.main()
