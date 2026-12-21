"""Isolated hosted calculation process; invoked only by the authenticated API."""
import json
import resource
import sys
from subprocess import TimeoutExpired
from zipfile import BadZipFile


def main():
    request = json.load(sys.stdin)
    limits = request["limits"]
    memory = limits["memory_mb"] * 1024 * 1024
    # Set before importing NumPy/SciPy or loading market snapshots.
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))

    def respond(status, body):
        output = json.dumps({"status": status, "body": body}, allow_nan=False, default=quant.json_fallback)
        if len(output) > 8 * 1024 * 1024:
            output = json.dumps({"status": 503, "body": {"error": {"code": "research_resource_limit",
                "message": "Research output exceeds hosted limits."}}})
        print(output)

    def fail(status, code, message):
        respond(status, {"error": {"code": code, "message": message}})

    import dashboard_server as quant
    operations = {name: getattr(quant, name) for name in (
        "assets_metadata", "research", "compare_rebalancing", "optimize_dashboard", "monte_carlo")}
    operation = request["operation"]
    payload = request["payload"]
    payload.update(_max_observations=limits["observations"], _max_rolling_windows=limits["rolling_windows"])
    try:
        result = operations[operation]() if operation == "assets_metadata" else operations[operation](payload)
        respond(200, result)
    except TimeoutExpired:
        fail(504, "simulation_timeout", "Simulation exceeded its runtime limit.")
    except (MemoryError, ImportError, FileNotFoundError, BadZipFile, OSError, quant.SimulationEngineError):
        fail(503, "research_unavailable", "Research data, engine or hosted resources are unavailable.")
    except (ValueError, OverflowError) as error:
        # Validation messages from the research engine contain no configuration or credentials.
        fail(422, "invalid_research", str(error))
    except RuntimeError:
        fail(422, "solver_failed", "Optimization did not converge for the selected inputs.")


if __name__ == "__main__":
    main()
