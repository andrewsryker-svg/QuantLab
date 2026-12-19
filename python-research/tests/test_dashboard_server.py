"""Dashboard data API integration and input validation checks."""
from pathlib import Path
import sys
import unittest
import json
from io import BytesIO
from unittest.mock import Mock, patch
from zipfile import BadZipFile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dashboard_server

class DashboardTests(unittest.TestCase):
    def test_local_dashboard_returns_json_for_unavailable_snapshots(self):
        handler = object.__new__(dashboard_server.Handler)
        handler.respond = Mock()
        handler.path = '/api/assets'
        with patch('dashboard_server.assets_metadata', side_effect=BadZipFile):
            handler.do_GET()
        self.assertEqual(handler.respond.call_args.args[0], 503)
        handler.path = '/api/research'
        handler.headers = {'Content-Length': '2'}
        handler.rfile = BytesIO(b'{}')
        with patch('dashboard_server.research', side_effect=FileNotFoundError):
            handler.do_POST()
        self.assertEqual(handler.respond.call_args.args[0], 503)

    def test_optimization_api_and_invalid_assets(self):
        report=dashboard_server.optimize_dashboard({'holdings':[0,24], 'method':'minimum_variance'})
        self.assertTrue(report['optimization']['success'])
        self.assertLess(report['training'][1], report['holdout'][0])
        self.assertEqual(len(report['frontier']),8)
        self.assertTrue(report['minimum_variance']['success'])
        self.assertEqual({v['start'] for v in report['comparisons'].values()}, {report['comparisons']['optimized']['start']})
        self.assertEqual({v['end'] for v in report['comparisons'].values()}, {report['comparisons']['optimized']['end']})
        shifted=dashboard_server.optimize_dashboard({'holdings':[0,24], 'risk_free_rate':.02,'custom_weights':[.25,.75]})
        expected=shifted['optimization']
        self.assertAlmostEqual(expected['sharpe_ratio'],(expected['expected_return']-.02)/expected['annualized_volatility'])
        self.assertEqual(shifted['comparisons']['custom']['weights'][0][1],.25)
        with self.assertRaises(ValueError):
            dashboard_server.optimize_dashboard({'holdings':[0,24], 'custom_weights':[.3,.3]})
        with self.assertRaises(ValueError):
            dashboard_server.optimize_dashboard({'holdings':[0,0]})
    def test_research_api_uses_existing_analytics(self):
        report=dashboard_server.research({'holdings':[24], 'weights':[1.0], 'policy':'daily', 'model':'FF3'})
        self.assertEqual(report['model'],'FF3')
        self.assertEqual(report['weights'],[1.0])
        self.assertGreater(len(report['dates']),100)
        self.assertIn('historical_95',report['risk'])
        self.assertIn('covariance',report['risk'])
        self.assertIn('coefficients',report['factor_fit'])
        self.assertIn('residual',report['attribution']['records'][0])
        self.assertIn('totals',report['attribution'])
        self.assertTrue(report['rolling'])
        self.assertGreater(len(json.dumps(report,allow_nan=False)),1000)
    def test_weight_validation_reports_without_normalizing(self):
        with self.assertRaisesRegex(ValueError,'sum to one'):
            dashboard_server.research({'holdings':[24,0], 'weights':[.4,.4], 'policy':'daily','model':'CAPM'})
        with self.assertRaises(ValueError):
            dashboard_server.research({'holdings':[24], 'weights':[float('nan')], 'policy':'daily','model':'FF3'})
        with self.assertRaisesRegex(ValueError,'valid portfolio identifiers'):
            dashboard_server.research({'holdings':[25], 'weights':[1.0], 'policy':'daily','model':'FF3'})
        with self.assertRaisesRegex(ValueError,'CAPM, FF3, or FF5'):
            dashboard_server.research({'holdings':[24], 'weights':[1.0], 'policy':'daily','model':'bad'})
    def test_rebalancing_comparison_returns_both_configurations(self):
        result=dashboard_server.compare_rebalancing({'holdings':[24,0], 'weights':[.5,.5], 'model':'CAPM'})
        self.assertEqual([x['policy'] for x in result['configurations']],['daily','buy_and_hold'])
        self.assertTrue(all('cumulative_return' in x for x in result['configurations']))
        self.assertNotEqual(result['configurations'][0]['cumulative_return'],result['configurations'][1]['cumulative_return'])
    def test_engine_invocation_rejects_missing_executable_or_bad_config(self):
        with self.assertRaisesRegex(ValueError,'simulations must be an integer'):
            dashboard_server.monte_carlo({'simulations':30000})
        for bad in ({'initial_price':0},{'volatility':-1},{'horizon':0},{'steps':0},{'seed':-1}):
            with self.subTest(bad=bad),self.assertRaises(ValueError): dashboard_server.monte_carlo(bad)
    def test_engine_success_response_is_consumed_without_reimplementing_simulation(self):
        class Done:
            returncode=0;stderr='';stdout='{"seed":7,"simulations":10,"steps":2,"mean":100,"median":99,"p05":80,"p95":120,"theoretical_mean":100,"terminals":[99],"paths":[[100,99,99]]}'
        with patch.dict('os.environ',{'QUANTLAB_ENGINE':'/tmp/quantlab-dashboard-build/quantlab'}),patch('dashboard_server.Path.exists',return_value=True),patch('dashboard_server.subprocess.run',return_value=Done()) as run:
            output=dashboard_server.monte_carlo({'simulations':10,'seed':7,'steps':2})
        self.assertEqual(output['paths'][0][0],100)
        self.assertIn('--dashboard-json',run.call_args.args[0])

if __name__=='__main__': unittest.main()
