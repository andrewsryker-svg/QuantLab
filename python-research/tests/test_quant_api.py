"""Integration checks for the unified quantitative API."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch

from test_intelligence_api import ApiFixture
import dashboard_server
from intelligence.storage import Archive


class QuantApiTests(ApiFixture, unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.database = Path(temp.name) / "archive.db"

    def factory(self):
        return Archive(self.database)

    def test_access_validation_and_engine_errors(self):
        with self.client(self.factory) as client:
            path = "/api/v1/quant/monte-carlo"
            self.assertEqual(client.post(path, json={}).status_code, 401)
            self.assertEqual(client.post(path, headers=self.headers(), json={}).status_code, 403)
            role = self.headers("researcher")
            for body in ({"simulations":20001}, {"seed":True}, {"horizon":0},
                         {"drift":1e300}, {"volatility":-0.1}, {"steps":"10"}, {"executable":"/bin/sh"}):
                self.assertEqual(client.post(path, headers=role, json=body).status_code, 422)
            with patch.dict(os.environ, {"QUANTLAB_ENGINE":"/does/not/exist"}):
                error = client.post(path, headers=role, json={})
                self.assertEqual(error.status_code, 503)
                self.assertNotIn("/does/not/exist", error.text)
            with patch.dict(os.environ, {"QUANTLAB_MARKET_DATA_DIR":"/does/not/exist"}):
                assets = client.get("/api/v1/quant/assets", headers=role)
                self.assertFalse(assets.json()["history_available"])
                error = client.post("/api/v1/quant/research", headers=role,
                                    json={"holdings":[24], "weights":[1]})
                self.assertEqual(error.status_code, 503)
            with patch.object(dashboard_server, "monte_carlo",
                              side_effect=dashboard_server.SimulationEngineError("internal executable detail")):
                error = client.post(path, headers=role, json={})
                self.assertEqual(error.status_code, 503)
                self.assertNotIn("internal executable detail", error.text)

    def test_seeded_cpp_matches_standalone(self):
        executable = Path(os.environ.get("QUANTLAB_ENGINE", dashboard_server.ROOT / "build" / "quantlab"))
        if not executable.is_file():
            self.skipTest("build quantlab or set QUANTLAB_ENGINE to test the C++ integration")
        params = {"seed":77, "steps":12, "simulations":40, "initial_price":125, "drift":0.08}
        expected = dashboard_server.monte_carlo(params)
        with self.client(self.factory) as client:
            for _ in range(2):
                response = client.post("/api/v1/quant/monte-carlo",
                                       headers=self.headers("researcher"), json=params)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json(), expected)
        self.assertEqual(len(expected["terminals"]), 40)
        self.assertEqual(len(expected["paths"][0]), 13)
        self.assertEqual(expected["paths"][0][0], 125)

    def test_hosted_limits_reject_expensive_requests_before_spawn(self):
        with patch.dict(os.environ, {"QUANTLAB_HOSTED_LIMITS": "true"}), \
                patch("intelligence.quant_api.isolated_research") as run, self.client(self.factory) as client:
            headers = self.headers("researcher")
            for path, payload in (("monte-carlo", {"simulations": 2001}),
                                  ("monte-carlo", {"steps": 64}),
                                  ("optimize", {"holdings": list(range(9))}),
                                  ("optimize", {"holdings": [0, 1], "frontier_points": 9})):
                result = client.post("/api/v1/quant/" + path, headers=headers, json=payload)
                self.assertEqual(result.status_code, 422, result.text)
                self.assertEqual(result.json()["error"]["code"], "hosted_limit")
            run.assert_not_called()

    def test_selected_history_rejects_excess_without_truncating(self):
        from datetime import date
        rows = [(date(2020, 1, day), [0.01] * 25) for day in range(1, 5)]
        with patch.object(dashboard_server, "observations", return_value=rows):
            with self.assertRaisesRegex(ValueError, "exceeds 2 observations"):
                dashboard_server.selected_portfolios({"_max_observations": 2})
            self.assertEqual(dashboard_server.selected_portfolios({"start_date": "2020-01-02",
                "end_date": "2020-01-03", "_max_observations": 2}), rows[1:3])

    def test_hosted_shared_slot_blocks_other_heavy_operation(self):
        from fastapi.responses import JSONResponse
        started, release = Event(), Event()
        def blocked(*args):
            started.set()
            release.wait(5)
            return JSONResponse({"seed": 42})
        with patch.dict(os.environ, {"QUANTLAB_HOSTED_LIMITS": "true"}), \
                patch("intelligence.quant_api.isolated_research", side_effect=blocked), self.client(self.factory) as client:
            headers = self.headers("researcher")
            running = Thread(target=lambda: client.post("/api/v1/quant/monte-carlo", headers=headers, json={}))
            running.start()
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(client.post("/api/v1/quant/optimize", headers=headers, json={"holdings": [0]}).status_code, 429)
            finally:
                release.set()
                running.join(5)

    def test_hosted_timeout_kills_entire_process_group(self):
        from subprocess import TimeoutExpired
        from intelligence.quant_api import isolated_research, hosted_limits
        import signal
        with patch.dict(os.environ, {"QUANTLAB_HOSTED_LIMITS": "true"}), \
                patch("intelligence.quant_api.subprocess.Popen") as popen, \
                patch("intelligence.quant_api.os.killpg") as kill:
            child = popen.return_value.__enter__.return_value
            child.pid = 1234
            child.communicate.side_effect = [TimeoutExpired("worker", 40), ("", "")]
            response = isolated_research("research", {}, hosted_limits())
            self.assertEqual(response.status_code, 504)
            kill.assert_called_once_with(1234, signal.SIGKILL)
            self.assertEqual(child.communicate.call_count, 2)
            self.assertNotIn("QUANTLAB_POSTGRES_DSN", popen.call_args.kwargs["env"])

    def test_rolling_windows_over_limit_are_rejected(self):
        from datetime import date, timedelta
        from types import SimpleNamespace
        days = [date(2020, 1, 1) + timedelta(days=i) for i in range(400)]
        portfolio = SimpleNamespace(observations=[SimpleNamespace(day=day, portfolio_return=.01) for day in days])
        factors = [SimpleNamespace(day=day, risk_free=0, market_excess=.01, smb=0, hml=0, rmw=0, cma=0) for day in days]
        with self.assertRaisesRegex(ValueError, "exceeds 0 windows"):
            dashboard_server.rolling(portfolio, "CAPM", factors, max_windows=0)

    def test_simulation_slot_keeps_archive_available(self):
        started, release = Event(), Event()

        def blocked(_):
            started.set()
            if not release.wait(5):
                raise AssertionError("Test did not release mock simulation")
            return {"seed":42}

        headers = self.headers("researcher")
        responses = []
        with self.client(self.factory) as client, patch.object(dashboard_server, "monte_carlo", blocked):
            path = "/api/v1/quant/monte-carlo"
            running = Thread(target=lambda: responses.append(client.post(path, headers=headers, json={})))
            running.start()
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(client.post(path, headers=headers, json={}).status_code, 429)
                self.assertEqual(client.get("/api/v1/ready").status_code, 200)
            finally:
                release.set()
                running.join(5)
            self.assertEqual(responses[0].status_code, 200)

    def test_quantitative_functions_match_standalone(self):
        inputs = {"holdings":[0,24], "weights":[.5,.5], "model":"FF5"}
        headers = self.headers("researcher")
        with self.client(self.factory) as client:
            report = client.post("/api/v1/quant/research", headers=headers, json=inputs)
            self.assertEqual(report.status_code, 200, report.text[:500])
            expected = dashboard_server.research(inputs)
            self.assertEqual(report.json()["risk"]["max_drawdown"], expected["risk"]["max_drawdown"])
            self.assertEqual(report.json()["factor_fit"], expected["factor_fit"])
            self.assertEqual(report.json()["attribution"]["evaluation"], expected["attribution"]["evaluation"])
            self.assertEqual(report.json()["risk"]["backtest"]["breach_count"],
                             expected["risk"]["backtest"]["breach_count"])
            result = client.post("/api/v1/quant/compare", headers=headers, json=inputs)
            self.assertEqual(result.json(), dashboard_server.compare_rebalancing(inputs))
            opt = client.post("/api/v1/quant/optimize", headers=headers, json={"holdings":[0,24]})
            self.assertEqual(opt.status_code, 200, opt.text)
            data = opt.json()
            self.assertTrue(data["optimization"]["success"])
            self.assertEqual(len(data["frontier"]), 8)
            self.assertLess(data["training"][1], data["holdout"][0])
            self.assertEqual({row["start"] for row in data["comparisons"].values()}, {data["holdout"][0]})
