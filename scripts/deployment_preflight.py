#!/usr/bin/env python3
"""Check the zero-cost deployment contract offline; never contact providers."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python-research"))
from intelligence.production_config import REQUIRED, validate


FIXED = {"QUANTLAB_HOSTED_LIMITS": "true", "QUANTLAB_REQUIRE_VERIFIED_DB_TLS": "true",
         "PGSSLMODE": "verify-full", "PGSSLROOTCERT": "/etc/ssl/certs/ca-certificates.crt"}


def check_blueprint(blueprint):
    services = blueprint.get("services") if isinstance(blueprint, dict) else None
    if not isinstance(services, list) or len(services) != 1 or set(blueprint) != {"services"}:
        return ["Blueprint must define only one web service"]
    service = services[0]
    expected = {"name": "quantlab-pilot", "type": "web", "runtime": "docker", "region": "ohio",
                "plan": "free", "numInstances": 1, "autoDeployTrigger": "off", "healthCheckPath": "/api/v1/health"}
    if (not isinstance(service, dict) or set(service) != set(expected) | {"envVars"}
            or any(service.get(key) != value for key, value in expected.items())):
        return ["Blueprint must use the approved single free Docker service configuration"]
    entries = service["envVars"]
    if not isinstance(entries, list) or len(entries) != len(REQUIRED) or not all(isinstance(e, dict) for e in entries):
        return ["Blueprint environment definitions are incomplete or duplicated"]
    allowed = [{"key": key, "value": FIXED[key]} if key in FIXED else {"key": key, "sync": False}
               for key in REQUIRED]
    if any(entry not in entries for entry in allowed):
        return ["Blueprint environment definitions must match the secure settings and dashboard-only values"]
    return []


def check_files(root):
    import yaml

    errors = []
    try:
        errors.extend(check_blueprint(yaml.safe_load((root / "render.yaml").read_text())))
    except (OSError, yaml.YAMLError):
        errors.append("Cannot parse render.yaml")
    try:
        example = dict(line.split("=", 1) for line in (root / ".env.example").read_text().splitlines()
                       if line and not line.startswith("#"))
        expected = {**FIXED, "QUANTLAB_POSTGRES_DSN": "<DIRECT_WEB_ROLE_POSTGRES_DSN>",
                    "QUANTLAB_PUBLIC_ORIGIN": "https://quantlab.example.invalid",
                    "QUANTLAB_AUTH0_CLIENT_ID": "<AUTH0_SPA_CLIENT_ID>",
                    "QUANTLAB_OIDC_ISSUER": "https://identity.example.invalid/",
                    "QUANTLAB_OIDC_JWKS_URL": "https://identity.example.invalid/.well-known/jwks.json",
                    "QUANTLAB_OIDC_AUDIENCE": "https://quantlab-api.example.invalid", "QUANTLAB_API_ROLES": "{}"}
        if example != expected:
            errors.append("Environment example must contain only approved placeholders")
        docker = (root / "Dockerfile").read_text()
        ignore = (root / ".dockerignore").read_text().splitlines()
        if ("RUN test \"$QUANTLAB_FETCH_FRENCH_DATA\" = 0" not in docker
                or "fetch_french_" in docker or "intelligence.pilot:create_app --factory" not in docker
                or "PGSSLMODE=verify-full" not in docker or not ignore or ignore[0] != "**"
                or any(line.startswith(("!data", "!.env", "!**")) for line in ignore)):
            errors.append("Production image must use the hosted entrypoint and exclude historical datasets and credentials")
    except (OSError, ValueError):
        errors.append("Cannot validate deployment configuration files")
    return errors


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True, stderr=subprocess.DEVNULL)


def check_git(root):
    errors, warnings = [], []
    try:
        for path in (".env", ".env.production", "data/factors.zip", "data/archive.sqlite3", "archive.dump", "private.key"):
            try:
                git(root, "check-ignore", "--no-index", path)
            except subprocess.CalledProcessError:
                errors.append("Expected credential or data ignore rule is missing")
                break
        tracked = git(root, "ls-files", "-z").split("\0")
        for path in tracked:
            if not path:
                continue
            name = Path(path).name.lower()
            if ((path.startswith("data/") and name not in ("readme.md", ".gitkeep") and not name.endswith(".manifest.json"))
                    or (name.startswith(".env") and name != ".env.example")
                    or name.endswith((".pem", ".key", ".dump", ".pgdump", ".sqlite", ".sqlite3", ".db", ".zip"))):
                errors.append("Tracked restricted data or credential-shaped artifact detected")
                break
        if git(root, "status", "--porcelain"):
            warnings.append("Working tree has pending changes; review before release")
        if git(root, "rev-parse", "HEAD").strip() != git(root, "rev-parse", "origin/main").strip():
            warnings.append("HEAD differs from the locally recorded origin/main; no network check performed")
    except (OSError, subprocess.CalledProcessError):
        warnings.append("Git release state could not be completely inspected")
    return errors, warnings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", action="store_true", help="also validate current environment values without connecting")
    args = parser.parse_args()
    errors = check_files(ROOT)
    git_errors, warnings = check_git(ROOT)
    errors.extend(git_errors)
    if args.runtime:
        try:
            validate(os.environ)
        except ValueError as exc:
            errors.append(str(exc))
    for warning in warnings:
        print("WARNING", warning)
    for error in errors:
        print("FAIL", error)
    if not errors:
        print("PASS Offline deployment preflight. Provider configuration, pricing and connectivity remain unverified.")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
