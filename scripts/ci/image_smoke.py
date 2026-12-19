#!/usr/bin/env python3
"""Disposable rehearsal fixtures and HTTP checks. Never packaged in the app."""
import argparse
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
from urllib.parse import urlsplit
from zipfile import ZipFile

import httpx
import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

ROOT = Path(os.getenv("CI_FIXTURES", "/fixtures"))
ISSUER = os.getenv("CI_ISSUER", "https://identity.test:8443/")
AUDIENCE = "quantlab-container-rehearsal"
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
            if self.path != "/jwks.json":
                self.send_error(404)
                return
            body = (identity / "jwks.json").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("", int(os.getenv("CI_JWKS_PORT", "8443"))), Handler) as server:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(identity / "server.pem", identity / "server-key.pem")
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.serve_forever()


def seed_archive():
    from intelligence.federal_register import FederalRegister
    from intelligence.pilot import open_archive

    record = {"document_number": "CI-00001", "publication_date": DAY.isoformat(),
              "html_url": "https://www.federalregister.gov/documents/ci-fixture",
              "title": "Synthetic rule for container rehearsal", "type": "Proposed Rule",
              "action": "Proposed rule.", "abstract": "Synthetic evidence for the mock analysis."}
    body = json.dumps({"results": [record]}).encode()
    with open_archive() as archive:
        result = archive.ingest(FederalRegister(lambda _: body), DAY, DAY)
    assert result == {"pages": 1, "new_revisions": 1}, result


def wait_probe(client, path, expected, *, seconds=45):
    deadline = time.monotonic() + seconds
    status = "no response"
    while time.monotonic() < deadline:
        try:
            status = client.get(BASE + path).status_code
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


def check_api(client):
    signing_key = (ROOT / "signing" / "token.pem").read_bytes()
    now = datetime.now(timezone.utc)

    def headers(role, **overrides):
        claims = {"sub": role, "aud": AUDIENCE, "iss": ISSUER, "exp": now + timedelta(minutes=5),
                  **overrides}
        token = jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": "rehearsal"})
        return {"Authorization": "Bearer " + token}

    viewer, researcher, reviewer, admin = map(headers, ROLES)

    def call(path, role=None, body=None, status=200):
        response = client.request("GET" if body is None else "POST", BASE + path,
                                  headers=role, json=body)
        assert response.status_code == status, f"{path}: expected {status}, got {response.status_code}"
        return response.json()

    call("/archive/overview", status=401)
    call("/archive/overview", headers("viewer", aud="wrong"), status=401)
    call("/archive/overview", headers("viewer", exp=0), status=401)
    call("/archive/overview", headers("unmapped"), status=403)
    assert call("/account", viewer)["role"] == "viewer"
    assert call("/archive/overview", viewer)["documents"] == 1
    source = call("/archive/documents/1", viewer)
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

    assets = call("/quant/assets", viewer)
    assert assets["observations"] == 320 and assets["factor_history_available"]
    opt = call("/quant/optimize", researcher, {"holdings": [0, 24]})
    assert opt["optimization"]["success"] and opt["training"][1] < opt["holdout"][0]
    assert any(point["success"] for point in opt["frontier"])
    risk = call("/quant/research", researcher, {"holdings": [0, 24], "weights": [.5, .5], "model": "FF5"})
    assert len(risk["factor_fit"]["coefficients"]) == 6
    assert risk["risk"]["historical_95"]["expected_shortfall_loss"] >= risk["risk"]["historical_95"]["var_loss"]
    print("Authenticated, seeded C++ simulation, optimization and FF5/risk API verified.")

    job = call("/ai/jobs", researcher, {"document_id": 1}, 202)
    job_path = "/ai/jobs/" + str(job["id"])
    deadline = time.monotonic() + 35
    while job["status"] in ("pending", "running") and time.monotonic() < deadline:
        time.sleep(1)
        job = call(job_path, researcher)
    assert job["status"] == "succeeded", f"Mock job status: {job['status']}"
    analysis, = call("/ai/analyses", researcher)
    assert analysis["provider"] == "mock"
    assert call(f"/ai/analyses/{analysis['id']}/evidence", researcher)
    path = f"/ai/analyses/{analysis['id']}/reviews"
    review = {"outcome": "approved", "rationale": "Verified in disposable rehearsal."}
    call(path, researcher, review, 403)
    call(path, reviewer, review)
    assert call(path, reviewer)[-1]["reviewer"].endswith(":reviewer")
    assert call("/archive/documents/1", viewer) == source
    print("Mock worker, evidence, reviewer permissions and unchanged source record verified.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("prepare", "jwks", "seed", "before-init", "smoke", "outage"))
    operation = parser.parse_args().operation
    if operation == "prepare":
        create_identity()
        create_market_data()
    elif operation == "jwks":
        serve_keys()
    elif operation == "seed":
        seed_archive()
    else:
        with httpx.Client(base_url=os.getenv("CI_APP_URL", "http://app.test:10000"),
                          headers={"Host": "app.test"}, timeout=8, trust_env=False) as client:
            wait_probe(client, "/health", 200)
            wait_probe(client, "/ready", 200 if operation == "smoke" else 503)
            if operation == "smoke":
                check_static(client)
                check_api(client)
            else:
                print(f"Readiness returned 503 for {operation} while health remained available.")


if __name__ == "__main__":
    main()
