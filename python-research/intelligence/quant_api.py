"""Authenticated HTTP access to the existing quantitative research functions."""
import logging
import json
import os
import signal
import subprocess
import sys
from subprocess import TimeoutExpired
from threading import BoundedSemaphore
from typing import Literal, Optional
from zipfile import BadZipFile

from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

import dashboard_server as quant

_LOG = logging.getLogger(__name__)


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class HistoricalInput(Body):
    start_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class PortfolioInput(HistoricalInput):
    holdings: list[int] = Field(min_length=1, max_length=25)
    weights: list[FiniteFloat] = Field(min_length=1, max_length=25)
    policy: Literal["daily", "buy_and_hold"] = "daily"
    model: Literal["CAPM", "FF3", "FF5"] = "FF3"


class OptimizationInput(HistoricalInput):
    holdings: list[int] = Field(min_length=1, max_length=25)
    method: Literal["minimum_variance", "maximum_sharpe", "mean_variance", "target_return"] = "minimum_variance"
    minimum: Optional[list[FiniteFloat]] = Field(default=None, max_length=25)
    maximum: Optional[list[FiniteFloat]] = Field(default=None, max_length=25)
    custom_weights: Optional[list[FiniteFloat]] = Field(default=None, max_length=25)
    risk_aversion: FiniteFloat = 1.0
    target: Optional[FiniteFloat] = None
    risk_free_rate: FiniteFloat = 0.0
    training_fraction: FiniteFloat = Field(default=0.7, gt=0, lt=1)
    frontier_points: int = Field(default=8, ge=2, le=50)


class SimulationInput(Body):
    initial_price: FiniteFloat = Field(default=100, gt=0)
    drift: FiniteFloat = 0.05
    volatility: FiniteFloat = Field(default=0.2, ge=0)
    horizon: FiniteFloat = Field(default=1, gt=0)
    simulations: int = Field(default=2000, ge=1, le=20000)
    steps: int = Field(default=63, ge=1, le=252)
    seed: int = Field(default=42, ge=0, le=9007199254740991)


def _error(status, code, message):
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def hosted_limits():
    enabled = os.getenv("QUANTLAB_HOSTED_LIMITS", "false").lower()
    if enabled not in ("true", "false"):
        raise ValueError("QUANTLAB_HOSTED_LIMITS must be true or false")
    if enabled == "false":
        return None
    defaults = {"paths": (2000, 20000), "steps": (63, 252), "assets": (8, 25),
                "frontier_points": (8, 50), "observations": (3000, 5000),
                "rolling_windows": (12, 30), "timeout_seconds": (40, 120),
                "memory_mb": (320, 384)}
    limits = {}
    for name, (default, maximum) in defaults.items():
        value = int(os.getenv("QUANTLAB_QUANT_MAX_" + name.upper(), str(default)))
        if not 1 <= value <= maximum or (name == "frontier_points" and value < 2):
            raise ValueError(f"Invalid hosted research limit: {name}")
        limits[name] = value
    return limits


def isolated_research(operation, payload, limits):
    # The child needs market files and the engine, but no archive or identity secrets.
    env = {key: value for key, value in os.environ.items() if key in {
        "PATH", "PYTHONPATH", "HOME", "LANG", "LC_ALL", "QUANTLAB_ENGINE",
        "QUANTLAB_MARKET_DATA_DIR", "PYTHONDONTWRITEBYTECODE"}}
    env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    request = json.dumps({"operation": operation, "payload": payload, "limits": limits})
    with subprocess.Popen([sys.executable, "-m", "intelligence.quant_worker"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, env=env, start_new_session=True) as child:
        try:
            output, _ = child.communicate(request, timeout=limits["timeout_seconds"])
        except TimeoutExpired:
            # Terminate the complete process group, including a running C++ executable.
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.communicate()
            _LOG.warning("Hosted quantitative deadline exceeded: %s", operation)
            return _error(504, "research_timeout", "Research exceeded the hosted time limit. Try a smaller request or run locally.")
        if child.returncode:
            _LOG.warning("Hosted quantitative process failed: %s (exit %s)", operation, child.returncode)
            return _error(503, "research_resource_limit", "Research process could not complete within hosted resources. Try a smaller request or run locally.")
        if len(output) > 8 * 1024 * 1024:
            _LOG.warning("Hosted quantitative output limit exceeded: %s", operation)
            return _error(503, "research_resource_limit", "Research output exceeds hosted limits.")
        try:
            result = json.loads(output)
            if result["status"] >= 500:
                _LOG.warning("Hosted quantitative request failed: %s (status %s)", operation, result["status"])
            return JSONResponse(result["body"], status_code=result["status"])
        except (ValueError, KeyError, TypeError):
            return _error(503, "research_unavailable", "Research process returned invalid output.")


def add_quant_routes(router, *, view, research):
    # Separate slots keep a simulation from blocking portfolio analysis or archive requests.
    historical_slot, simulation_slot = BoundedSemaphore(1), BoundedSemaphore(1)
    limits = hosted_limits()
    if limits is not None:
        historical_slot = simulation_slot = BoundedSemaphore(1)

    def invoke(slot, operation, body=None):
        if not slot.acquire(blocking=False):
            return _error(429, "research_busy", "This research engine is busy. Try again shortly.")
        try:
            if limits is not None:
                payload = body.model_dump() if body is not None else {}
                for field, limit in (("simulations", "paths"), ("steps", "steps"),
                                     ("frontier_points", "frontier_points")):
                    if payload.get(field, 0) > limits[limit]:
                        return _error(422, "hosted_limit", f"{field} exceeds the hosted limit of {limits[limit]}.")
                if len(payload.get("holdings", [])) > limits["assets"]:
                    return _error(422, "hosted_limit", f"Select at most {limits['assets']} assets for hosted research.")
                return isolated_research(operation.__name__, payload, limits)
            result = operation() if body is None else operation(body.model_dump())
            try:
                return Response(json.dumps(result, allow_nan=False, default=quant.json_fallback),
                                media_type="application/json")
            except (TypeError, ValueError, OverflowError):
                return _error(422, "nonfinite_result", "Research inputs produced an invalid or non-finite result.")
        except TimeoutExpired:
            return _error(504, "simulation_timeout", "The simulation exceeded its runtime limit.")
        except (FileNotFoundError, BadZipFile, ImportError):
            _LOG.warning("Quantitative research dependency or dataset unavailable")
            return _error(503, "research_unavailable", "Required market data or numerical dependencies are unavailable.")
        except (quant.SimulationEngineError, OSError):
            _LOG.warning("Quantitative engine unavailable")
            return _error(503, "engine_unavailable", "The C++ simulation engine could not return results.")
        except (ValueError, OverflowError) as error:
            return _error(422, "invalid_research", str(error))
        except RuntimeError:
            _LOG.warning("Quantitative solver did not produce an allocation")
            return _error(422, "solver_failed", "Optimization did not converge for the selected inputs.")
        finally:
            slot.release()

    @router.get("/quant/assets", dependencies=[view])
    def assets():
        return invoke(historical_slot, quant.assets_metadata)

    @router.post("/quant/research", dependencies=[research])
    def portfolio(body: PortfolioInput):
        return invoke(historical_slot, quant.research, body)

    @router.post("/quant/compare", dependencies=[research])
    def compare(body: PortfolioInput):
        return invoke(historical_slot, quant.compare_rebalancing, body)

    @router.post("/quant/optimize", dependencies=[research])
    def optimize(body: OptimizationInput):
        return invoke(historical_slot, quant.optimize_dashboard, body)

    @router.post("/quant/monte-carlo", dependencies=[research])
    def simulate(body: SimulationInput):
        if not (10 ** -100 <= body.initial_price <= 10 ** 100 and
                abs(body.drift * body.horizon) <= 100 and
                body.volatility * body.horizon ** 0.5 <= 10):
            return _error(422, "simulation_range", "Price, cumulative drift, or horizon-scaled volatility is outside the simulation range.")
        return invoke(simulation_slot, quant.monte_carlo, body)
