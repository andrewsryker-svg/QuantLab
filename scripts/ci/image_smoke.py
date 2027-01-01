#!/usr/bin/env python3
"""Disposable rehearsal fixtures and HTTP checks. Never packaged in the app."""
import argparse
import hashlib
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
import math
import os
from pathlib import Path
import random
import ssl
import time
from threading import Event
from urllib.parse import urlsplit
from zipfile import ZipFile

import httpx
import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

ROOT = Path(os.getenv("CI_FIXTURES", "/fixtures"))
ISSUER = os.getenv("CI_ISSUER", "https://identity.test/")
AUDIENCE = "urn:quantlab:container-rehearsal"
BASE = "/api/v1"
ROLES = ("viewer", "researcher", "reviewer", "administrator")
DAY = date(2024, 1, 3)


def private_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def save_key(path, key):
    path.touch(mode=0o600, exist_ok=False)
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                       serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))


def certificate(name, key, issuer_name):
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder().subject_name(name).issuer_name(issuer_name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=1)))


def create_identity():
    tls, signing, trust = (ROOT / name for name in ("identity", "signing", "trust"))
    for folder in (tls, signing, trust):
        folder.mkdir()
    ca_key = private_key()
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "QuantLab rehearsal CA")])
    ca = (certificate(ca_name, ca_key, ca_name)
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .sign(ca_key, hashes.SHA256()))
    hostname = urlsplit(ISSUER).hostname
    try:
        san = x509.IPAddress(ipaddress.ip_address(hostname))
    except ValueError:
        san = x509.DNSName(hostname)
    server_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)])
    server_key = private_key()
    server = (certificate(server_name, server_key, ca_name)
              .add_extension(x509.SubjectAlternativeName([san]), critical=False)
              .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
              .sign(ca_key, hashes.SHA256()))
    (trust / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (tls / "server.pem").write_bytes(server.public_bytes(serialization.Encoding.PEM))
    save_key(tls / "server-key.pem", server_key)

    database = ROOT / "database"
    database.mkdir()
    db_key = private_key()
    db_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "db.test")])
    db_cert = (certificate(db_name, db_key, ca_name)
               .add_extension(x509.SubjectAlternativeName([x509.DNSName("db.test")]), critical=False)
               .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
               .sign(ca_key, hashes.SHA256()))
    (database / "server.pem").write_bytes(db_cert.public_bytes(serialization.Encoding.PEM))
    save_key(database / "server-key.pem", db_key)

    jwt_key = private_key()
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(jwt_key.public_key()))
    public.update(kid="rehearsal", use="sig", alg="RS256")
    (tls / "jwks.json").write_text(json.dumps({"keys": [public]}))
    save_key(signing / "token.pem", jwt_key)


def create_market_data():
    from factor_regression import FIVE_FACTOR_COLUMNS

    market = ROOT / "market"
    market.mkdir()
    rng = random.Random(731)
    factor_rows = [" ".join(FIVE_FACTOR_COLUMNS)]
    portfolio_rows = []
    day = DAY
    while len(portfolio_rows) < 320:
        if day.weekday() < 5:
            factors = [rng.gauss(.04, .35) for _ in range(5)]
            rf = .01
            values = [rf + .06 + i * .004 + sum((i + j + 10) / 60 * f
                      for j, f in enumerate(factors)) + rng.gauss(0, .22 + i * .01)
                      for i in range(25)]
            prefix = day.strftime("%Y%m%d")
            factor_rows.append(prefix + " " + " ".join(f"{x:.8f}" for x in [*factors, rf]))
            portfolio_rows.append(prefix + " " + " ".join(f"{x:.8f}" for x in values))
        day += timedelta(days=1)
    for filename, rows in (
        ("25_Portfolios_5x5_Daily_TXT.zip", portfolio_rows),
        ("F-F_Research_Data_5_Factors_2x3_daily_TXT.zip", factor_rows),
    ):
        with ZipFile(market / filename, "w") as archive:
            archive.writestr("synthetic.txt", "\n".join(rows) + "\n")


def serve_keys():
    identity = ROOT / "identity"

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/.well-known/jwks.json":
                self.send_error(404)
                return
            body = (identity / "jwks.json").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer((os.getenv("CI_JWKS_HOST", ""), int(os.getenv("CI_JWKS_PORT", "443"))), Handler) as server:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(identity / "server.pem", identity / "server-key.pem")
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.serve_forever()


def synthetic_body():
    record = {"document_number": "CI-00001", "publication_date": DAY.isoformat(),
              "html_url": "https://www.federalregister.gov/documents/ci-fixture",
              "title": "Synthetic rule for container rehearsal", "type": "Proposed Rule",
              "action": "Proposed rule.", "abstract": "Synthetic evidence for the mock analysis."}
    return json.dumps({"results": [record]}).encode()


def seed_archive():
    from intelligence.federal_register import FederalRegister
    from intelligence.pilot import BoundedSource, INGEST_LOCK, exclusive, ingest_once, open_archive

    body = synthetic_body()
    with open_archive() as archive, open_archive() as competing:
        source = BoundedSource(FederalRegister(lambda _: body), archive, 700000000)
        with exclusive(competing, INGEST_LOCK) as locked:
            assert locked and ingest_once(archive, source, DAY, DAY) is None
        assert ingest_once(archive, source, DAY, DAY) == {"pages": 1, "new_revisions": 1}
        original = archive.history(1)
        assert ingest_once(archive, source, DAY, DAY) == {"pages": 1, "new_revisions": 0}
        assert archive.history(1) == original and archive.evidence(original[0]["sha256"]) == body
    print("Restricted ingestion, advisory lock and exact replay verified.")


def setup_role():
    from psycopg import sql
    from intelligence.pilot import open_archive

    with open_archive() as archive:
        archive.connection.raw(sql.SQL("CREATE ROLE quantlab_background LOGIN PASSWORD {}").format(
            sql.Literal(os.environ["CI_BACKGROUND_PASSWORD"])))
        archive.connection.raw(Path(os.getenv("CI_BACKGROUND_GRANTS", "/background-grants.sql")).read_text())


def interrupt_worker():
    """Test-only provider stalls after the real durable claim and overlap check."""
    from unittest.mock import patch
    from intelligence import pilot
    from intelligence.providers import MockProvider

    class StalledMock(MockProvider):
        def generate(self, request):
            with pilot.open_archive() as other:
                assert other.analysis_jobs(1)[0]["status"] == "running"
                pilot.work(other, Event(), max_jobs=1)
                assert other.analysis_jobs(1)[0]["status"] == "running"
            print("Claim persisted; overlapping worker skipped; waiting for deadline.", flush=True)
            time.sleep(120)
            raise AssertionError("Deadline should terminate test provider")

    with pilot.open_archive() as archive, patch.object(pilot, "MockProvider", StalledMock):
        pilot.work(archive, Event(), max_jobs=1)


def check_interrupted():
    from intelligence.pilot import open_archive
    with open_archive() as archive:
        job = archive.analysis_jobs(1)[0]
        assert job["status"] == "running" and job["attempts"] == 1, job["status"]
        assert not archive.analyses()
    print("Deadline left a recoverable claim and no partial analysis.")


def queue_second():
    from intelligence.pilot import open_archive
    with open_archive() as archive:
        assert archive.enqueue_analysis(1, model="rehearsal-second") == 2


def check_bounded_worker():
    from intelligence.pilot import open_archive
    with open_archive() as archive:
        first, second = archive.analysis_jobs()
        assert first["status"] == "succeeded" and first["attempts"] == 2
        assert second["status"] == "pending" and second["attempts"] == 0
        assert [row["status"] for row in archive.analysis_jobs(1)[0]["attempt_history"]] == ["interrupted", "succeeded"]
        assert len(archive.analyses()) == 1 and not archive.analysis_jobs(2)[0]["attempt_history"]
    print("Bounded CLI recovered exactly one job; second job remained pending.")


def wait_probe(client, path, expected, *, seconds=45):
    deadline = time.monotonic() + seconds
    status = "no response"
    while time.monotonic() < deadline:
        try:
            status = client.get(BASE + path, timeout=5).status_code
            if status == expected:
                return
        except httpx.TransportError:
            pass
        time.sleep(.5)
    raise AssertionError(f"{path}: expected {expected}, last status {status}")


def check_static(client):
    home = client.get("/")
    assert home.status_code == 200 and "Sign in" in home.text and 'type="password"' not in home.text
    assert "fixture-connect" not in home.text
    assert "frame-ancestors 'none'" in home.headers["content-security-policy"]
    assert home.headers["x-content-type-options"] == "nosniff"
    for path in ("start.mjs", "quantitative.mjs", "dashboard.html", "style.css",
                 "auth0.js", "auth0.worker.js"):
        response = client.get("/" + path)
        assert response.status_code == 200 and response.content, path
    for path in ("/fixture.mjs", "/dev_fixture.py", "/tests/auth.test.mjs"):
        assert client.get(path).status_code == 404, path
    assert client.get("/config.json").json()["apiOrigin"] == "https://app.test"
    assert client.get("/", headers={"Host": "untrusted.test"}).status_code == 400
    print("Static assets, production-only authentication entry point and trusted host verified.")


def api_calls(client):
    signing_key = (ROOT / "signing" / "token.pem").read_bytes()
    def headers(role, **overrides):
        claims = {"sub": role, "aud": AUDIENCE, "iss": ISSUER, "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
                  **overrides}
        token = jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": "rehearsal"})
        return {"Authorization": "Bearer " + token}

    def call(path, role=None, body=None, status=200):
        start = time.monotonic()
        response = client.request("GET" if body is None else "POST", BASE + path,
                                  headers=role, json=body)
        print(f"{path}: HTTP {response.status_code}, {time.monotonic() - start:.2f}s", flush=True)
        assert response.status_code == status, f"{path}: expected {status}, got {response.status_code}"
        return response.json()
    return headers, call


def check_api(client):
    headers, call = api_calls(client)
    viewer, researcher, reviewer, admin = map(headers, ROLES)

    call("/archive/overview", status=401)
    call("/archive/overview", headers("viewer", aud="wrong"), status=401)
    call("/archive/overview", headers("viewer", exp=0), status=401)
    call("/archive/overview", headers("unmapped"), status=403)
    assert call("/account", viewer)["role"] == "viewer"
    assert call("/archive/overview", viewer)["documents"] == 1
    call("/archive/documents/1", viewer)
    call("/admin/status", reviewer, status=403)
    call("/admin/status", admin)

    params = {"seed": 77, "simulations": 40, "steps": 12, "initial_price": 125}
    call("/quant/monte-carlo", viewer, params, 403)
    simulation = call("/quant/monte-carlo", researcher, params)
    assert simulation == call("/quant/monte-carlo", researcher, params)
    assert len(simulation["terminals"]) == 40 and simulation["seed"] == 77
    assert len(simulation["paths"][0]) == 13 and simulation["paths"][0][0] == 125
    assert all(math.isfinite(x) for x in simulation["terminals"])
    call("/quant/monte-carlo", researcher, {**params, "steps": 0}, 422)
    call("/quant/monte-carlo", researcher, {**params, "simulations": 2001}, 422)
    call("/quant/optimize", researcher, {"holdings": list(range(9))}, 422)
    call("/quant/optimize", researcher, {"holdings": [0, 24], "frontier_points": 9}, 422)

    assets = call("/quant/assets", viewer)
    assert assets["observations"] == 320 and assets["factor_history_available"]
    opt = call("/quant/optimize", researcher, {"holdings": [0, 24]})
    assert opt["optimization"]["success"] and opt["training"][1] < opt["holdout"][0]
    assert any(point["success"] for point in opt["frontier"])
    targets = [point["expected_return"] for point in opt["frontier"] if point["success"]]
    for method in ("mean_variance", "maximum_sharpe", "target_return"):
        payload = {"holdings": [0, 24], "method": method}
        if method == "target_return":
            payload["target"] = (min(targets) + max(targets)) / 2
        assert call("/quant/optimize", researcher, payload)["optimization"]["success"], method
    for model, count in (("CAPM", 2), ("FF3", 4), ("FF5", 6)):
        risk = call("/quant/research", researcher, {"holdings": [0, 24], "weights": [.5, .5], "model": model})
        assert len(risk["factor_fit"]["coefficients"]) == count and len(risk["dates"]) == 320
        assert risk["risk"]["historical_95"]["expected_shortfall_loss"] >= risk["risk"]["historical_95"]["var_loss"]
    print("Authenticated, seeded C++ simulation, four optimization methods and CAPM/FF3/FF5 risk API verified.")

    call("/ai/jobs", viewer, {"document_id": 1}, 403)
    job = call("/ai/jobs", researcher, {"document_id": 1}, 202)
    assert job["id"] == 1 and job["status"] == "pending"
    assert call("/ai/jobs", researcher, {"document_id": 1}, 202)["id"] == job["id"]


def check_review(client, restart=False):
    headers, call = api_calls(client)
    viewer, researcher, reviewer, _ = map(headers, ROLES)
    source = call("/archive/documents/1", viewer)
    assert source["revision"] == 1 and source["sha256"] == hashlib.sha256(synthetic_body()).hexdigest()
    assert call("/archive/overview", viewer)["documents"] == 1
    assert call("/ai/jobs/1", researcher)["status"] == "succeeded"
    assert call("/ai/jobs/2", researcher)["status"] == "pending"
    analysis, = call("/ai/analyses", researcher)
    assert analysis["provider"] == "mock"
    assert call(f"/ai/analyses/{analysis['id']}/evidence", researcher)
    path = f"/ai/analyses/{analysis['id']}/reviews"
    review = {"outcome": "approved", "rationale": "Verified in disposable rehearsal."}
    if not restart:
        call(path, researcher, review, 403)
        call(path, reviewer, review)
    history = call(path, reviewer)
    assert len(history) == 1 and history[0]["reviewer"].endswith(":reviewer") and history[0]["outcome"] == "approved"
    assert call("/archive/documents/1", viewer) == source
    print("Mock worker, evidence, reviewer permissions and unchanged source record verified.")


def check_fault(client, expected):
    headers, call = api_calls(client)
    result = call("/quant/monte-carlo", headers("researcher"), {"simulations": 40, "steps": 12}, expected)
    assert result["error"]["code"] in ({"research_timeout"} if expected == 504 else
                                      {"research_resource_limit", "research_unavailable"})
    assert client.get(BASE + "/health").status_code == 200
    assert client.get(BASE + "/ready").status_code == 200


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("prepare", "jwks", "setup-role", "seed", "before-init", "smoke", "outage",
        "interrupt", "interrupted", "queue-second", "bounded", "review", "restart", "fault-timeout", "fault-memory"))
    operation = parser.parse_args().operation
    if operation == "prepare":
        create_identity()
        create_market_data()
        engine = ROOT / "slow-engine"
        engine.write_text("#!/bin/sh\ntouch /tmp/quantlab-ci-engine-started\nsleep 60\n")
        engine.chmod(0o755)
    elif operation == "jwks":
        serve_keys()
    elif operation == "seed":
        seed_archive()
    elif operation == "setup-role":
        setup_role()
    elif operation == "interrupt":
        interrupt_worker()
    elif operation == "interrupted":
        check_interrupted()
    elif operation == "queue-second":
        queue_second()
    elif operation == "bounded":
        check_bounded_worker()
    else:
        with httpx.Client(base_url=os.getenv("CI_APP_URL", "http://app.test:10000"),
                          headers={"Host": "app.test"}, timeout=55, trust_env=False) as client:
            wait_probe(client, "/health", 200)
            wait_probe(client, "/ready", 503 if operation in ("before-init", "outage") else 200)
            if operation == "smoke":
                check_static(client)
                check_api(client)
            elif operation in ("review", "restart"):
                check_review(client, restart=operation == "restart")
            elif operation.startswith("fault-"):
                check_fault(client, 504 if operation == "fault-timeout" else 503)
            else:
                print(f"Readiness returned 503 for {operation} while health remained available.")


if __name__ == "__main__":
    main()
