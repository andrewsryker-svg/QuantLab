"""Authenticated HTTP access to the existing quantitative research functions."""
import logging
import json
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


class PortfolioInput(Body):
    holdings: list[int] = Field(min_length=1, max_length=25)
    weights: list[FiniteFloat] = Field(min_length=1, max_length=25)
    policy: Literal["daily", "buy_and_hold"] = "daily"
    model: Literal["CAPM", "FF3", "FF5"] = "FF3"


class OptimizationInput(Body):
    holdings: list[int] = Field(min_length=1, max_length=25)
    method: Literal["minimum_variance", "maximum_sharpe", "mean_variance", "target_return"] = "minimum_variance"
    minimum: Optional[list[FiniteFloat]] = Field(default=None, max_length=25)
    maximum: Optional[list[FiniteFloat]] = Field(default=None, max_length=25)
    custom_weights: Optional[list[FiniteFloat]] = Field(default=None, max_length=25)
    risk_aversion: FiniteFloat = 1.0
    target: Optional[FiniteFloat] = None
    risk_free_rate: FiniteFloat = 0.0
    training_fraction: FiniteFloat = Field(default=0.7, gt=0, lt=1)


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


def add_quant_routes(router, *, view, research):
    # Separate slots keep a simulation from blocking portfolio analysis or archive requests.
    historical_slot, simulation_slot = BoundedSemaphore(1), BoundedSemaphore(1)

    def invoke(slot, operation, body=None):
        if not slot.acquire(blocking=False):
            return _error(429, "research_busy", "This research engine is busy. Try again shortly.")
        try:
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
