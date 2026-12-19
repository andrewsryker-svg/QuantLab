"""Authenticated HTTP workflow tests with signed local fixture tokens."""
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

if any(importlib.util.find_spec(name) is None for name in ("fastapi", "jwt", "cryptography", "httpx")):
    raise unittest.SkipTest("optional requirements-api.txt dependencies unavailable")

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt

from test_intelligence_analysis import ingest
from intelligence.api import RequestLimits, create_app
from intelligence.api_auth import AccessTokens
from intelligence.storage import Archive


ISSUER = "https://identity.example.test/"
AUDIENCE = "https://quantlab-api.example.test"
ORIGIN = "http://localhost:5173"
ROLE_MAP = {name: name for name in ("viewer", "researcher", "reviewer", "administrator")}


class ApiFixture:
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def client(self, factory, **options):
        tokens = AccessTokens(ISSUER, AUDIENCE, ISSUER + "jwks", ROLE_MAP)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        tokens.keys.fetch_data = Mock(return_value={"keys": [{**jwk, "kid": "test", "use": "sig", "alg": "RS256"}]})
        return TestClient(create_app(tokens=tokens, archive_factory=factory, origins=[ORIGIN], **options))

    def headers(self, subject="viewer", *, signing_key=None, **overrides):
        claims = {"sub": subject, "iss": ISSUER, "aud": AUDIENCE,
                  "exp": datetime.now(timezone.utc) + timedelta(minutes=2), **overrides}
        token = jwt.encode(claims, signing_key or self.key, algorithm="RS256", headers={"kid": "test"})
        return {"Authorization": "Bearer " + token}

    def exercise_archive(self, factory):
        with factory() as archive:
            ingest(archive, title="Wind turbine development")
            ingest(archive, title="Turbine supplement", document_number="supplement")
            event = archive.create_canonical_event("Turbine event")
            archive.link_document(event, 1)
            matter = archive.save_matter("Turbine matter")
            archive.associate_matter(matter, 1, "Fixture")
            relation = archive.add_relationship(1, 2, "related_to", "Fixture")
            before = archive.history(1), archive.timeline(matter), archive.relationships()
        with self.client(factory) as client:
            viewer, researcher, reviewer, admin = map(self.headers, ROLE_MAP)
            base = "/api/v1"
            self.assertEqual(client.get(base + "/account", headers=viewer).json()["role"], "viewer")
            overview = client.get(base + "/archive/overview", headers=viewer).json()
            self.assertEqual((overview["documents"], overview["events"], overview["matters"]), (2, 1, 1))
            self.assertEqual(len(overview["recent_retrievals"]), 2)
            self.assertNotIn("jobs", overview)
            self.assertNotIn("pending_reviews", overview)
            browse = base + "/archive/documents"
            first = client.get(browse, params={"q": "TURBINE", "limit": 1}, headers=viewer).json()
            second = client.get(browse, params={"q": "turbine", "limit": 1, "offset": 1}, headers=viewer).json()
            self.assertEqual({first[0]["id"], second[0]["id"]}, {1, 2})
            self.assertEqual(client.get(browse, params={"q": "%"}, headers=viewer).json(), [])
            linked = client.get(base + "/archive/documents/1/links", headers=viewer).json()
            self.assertEqual([item["id"] for item in linked["matters"]], [matter])
            self.assertEqual([item["id"] for item in linked["relationships"]], [relation])
            for endpoint in ("/health", "/ready", "/version"):
                self.assertEqual(client.get(base + endpoint).status_code, 200)
            self.assertEqual(client.get(base + "/archive/search?q=turbine", headers=viewer)
                             .json()["documents"][0]["id"], 1)
            for endpoint in ("/archive/documents/1", "/archive/documents/1/revisions",
                             "/archive/documents/1/revisions/1", "/archive/events",
                             "/archive/matters", f"/archive/matters/{matter}/timeline",
                             f"/archive/relationships/{relation}"):
                self.assertEqual(client.get(base + endpoint, headers=viewer).status_code, 200)
            self.assertEqual(client.get(base + "/admin/status", headers=reviewer).status_code, 403)
            self.assertEqual(client.get(base + "/admin/status", headers=admin).status_code, 200)
            self.assertEqual(client.post(base + "/ai/jobs", headers=viewer, json={"document_id": 1}).status_code, 403)
            job = client.post(base + "/ai/jobs", headers=researcher, json={"document_id": 1})
            self.assertEqual(job.status_code, 202)
            self.assertEqual(job.json()["status"], "pending")
            repeated = client.post(base + "/ai/jobs", headers=researcher, json={"document_id": 1})
            self.assertEqual(repeated.json()["id"], job.json()["id"])
            with factory() as archive:
                self.assertEqual(archive.process_analysis()["status"], "succeeded")
            self.assertEqual(client.get(base + "/ai/jobs/1", headers=researcher).json()["status"], "succeeded")
            self.assertEqual(client.get(base + "/ai/analyses", headers=researcher).json()[0]["id"], 1)
            self.assertNotIn("analyses", client.get(base + "/archive/search?q=turbine", headers=viewer).json())
            evidence = client.get(base + "/ai/analyses/1/evidence", headers=researcher).json()
            self.assertTrue(evidence and evidence[0]["sha256"] == before[0][0]["sha256"])
            self.assertIsNone(client.get(base + "/ai/usage", headers=researcher)
                              .json()["totals"]["reported_charge_usd"]["total"])
            self.assertEqual(client.get(base + "/ai/reviews/pending", headers=reviewer).json()[0]["id"], 1)
            overview = client.get(base + "/archive/overview", headers=reviewer).json()
            self.assertEqual(overview["jobs"], {"succeeded": 1})
            self.assertEqual(overview["pending_reviews"], 1)
            target = base + "/ai/analyses/1/reviews"
            for actor in (viewer, researcher):
                self.assertEqual(client.post(target, headers=actor, json={"outcome": "approved", "rationale": "x"})
                                 .status_code, 403)
            spoofed = {"outcome": "approved", "rationale": "x", "reviewer": "administrator"}
            self.assertEqual(client.post(target, headers=reviewer, json=spoofed).status_code, 422)
            for outcome in ("approved", "rejected"):
                self.assertEqual(client.post(target, headers=reviewer, json={"outcome": outcome,
                                 "rationale": "Evidence checked"}).status_code, 200)
            decisions = client.get(target, headers=reviewer).json()
            self.assertEqual([item["outcome"] for item in decisions], ["approved", "rejected"])
            self.assertTrue(all(item["reviewer"].endswith(":reviewer") for item in decisions))
            self.assertEqual(client.get(base + "/ai/analyses/1", headers=researcher).json()["status"], "rejected")
        with factory() as archive:
            self.assertEqual((archive.history(1), archive.timeline(matter), archive.relationships()), before)


class SQLiteApiTests(ApiFixture, unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "api.sqlite3"

    def factory(self):
        return Archive(self.path)

    def test_authenticated_workflow(self):
        self.exercise_archive(self.factory)

    def test_invalid_tokens_and_unlisted_subject(self):
        with self.client(self.factory) as client:
            url = "/api/v1/archive/events"
            for headers in ({}, {"Authorization": "Bearer malformed"},
                            self.headers(exp=0), self.headers(iss="https://wrong.example/"),
                            self.headers(aud="wrong"), self.headers(signing_key=rsa.generate_private_key(
                                public_exponent=65537, key_size=2048))):
                result = client.get(url, headers=headers)
                self.assertEqual(result.status_code, 401)
                self.assertEqual(result.headers["WWW-Authenticate"], "Bearer")
            self.assertEqual(client.get(url, headers=self.headers("unknown", role="administrator")).status_code, 403)

    def test_unknown_kid_refreshes_jwks_for_rotation(self):
        tokens = AccessTokens(ISSUER, AUDIENCE, ISSUER + "jwks", ROLE_MAP)
        rotated = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        def keyset(key, kid):
            jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
            return {"keys": [{**jwk, "kid": kid, "use": "sig"}]}
        tokens.keys.jwk_set_cache.put(keyset(self.key, "test"))
        tokens.keys.fetch_data = Mock(return_value=keyset(rotated, "next"))
        old = self.headers()["Authorization"].split()[1]
        self.assertEqual(tokens.verify(old).role, "viewer")
        tokens.keys.fetch_data.assert_not_called()
        new = jwt.encode(jwt.decode(old, options={"verify_signature": False}), rotated,
                         algorithm="RS256", headers={"kid": "next"})
        self.assertEqual(tokens.verify(new).role, "viewer")
        tokens.keys.fetch_data.assert_called_once()

    def test_invalid_claims_do_not_fetch_jwks(self):
        tokens = AccessTokens(ISSUER, AUDIENCE, ISSUER + "jwks", ROLE_MAP)
        tokens.keys.fetch_data = Mock()
        for invalid in ({"iss": "https://wrong.example/"}, {"aud": "wrong"}, {"exp": 0}):
            with self.assertRaises(jwt.PyJWTError):
                tokens.verify(self.headers(**invalid)["Authorization"].split()[1])
        tokens.keys.fetch_data.assert_not_called()

    def test_payload_validation_cors_and_rate_limit(self):
        with self.client(self.factory, requests_per_minute=10) as client:
            url = "/api/v1/ai/jobs"
            headers = self.headers("researcher")
            self.assertEqual(client.post(url, headers=headers, json={"document_id": "1"}).status_code, 422)
            self.assertEqual(client.post(url, headers=headers, json={"document_id": 0}).status_code, 422)
            self.assertEqual(client.post(url, headers=headers, json={"document_id": 1, "provider": "live"})
                             .status_code, 422)
            self.assertEqual(client.post(url, headers=headers, content=b"x" * 17000).status_code, 413)
            self.assertEqual(client.post(url, headers=headers, content="x").status_code, 415)
            for origin, allowed in ((ORIGIN, True), ("https://untrusted.example", False)):
                response = client.options(url, headers={
                    "Origin": origin, "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Authorization,Content-Type"})
                self.assertEqual("access-control-allow-origin" in response.headers, allowed)
        with self.client(self.factory, requests_per_minute=1) as client:
            self.assertEqual(client.get("/api/v1/health").status_code, 200)
            self.assertEqual(client.get("/api/v1/health").status_code, 429)

    def test_database_failure_is_sanitized(self):
        with self.client(Mock(side_effect=sqlite3.OperationalError("internal secret"))) as client:
            self.assertEqual(client.get("/api/v1/health").status_code, 200)
            for endpoint, headers in (("/ready", {}), ("/archive/events", self.headers())):
                result = client.get("/api/v1" + endpoint, headers=headers)
                self.assertEqual(result.status_code, 503)
                self.assertNotIn("internal secret", result.text)

    def test_environment_archive_is_not_created_or_upgraded_by_readiness(self):
        with patch.dict(os.environ, {"QUANTLAB_ARCHIVE_BACKEND": "sqlite",
                                    "QUANTLAB_SQLITE_PATH": str(self.path)}):
            with self.client(None) as client:
                self.assertEqual(client.get("/api/v1/ready").status_code, 503)
                self.assertFalse(self.path.exists())
                with self.factory():
                    pass
                self.assertEqual(client.get("/api/v1/ready").status_code, 200)


class BodyDeadlineTests(unittest.IsolatedAsyncioTestCase):
    async def test_body_timeout_rejects_before_dispatch(self):
        import asyncio
        from unittest.mock import AsyncMock

        app = AsyncMock()
        limits = RequestLimits(app, 100)
        received = []

        async def receive():
            await asyncio.Event().wait()

        async def send(event):
            received.append(event)

        scope = {"type": "http", "method": "POST", "headers": []}
        with patch("intelligence.api._BODY_TIMEOUT", 0.01):
            await asyncio.wait_for(limits(scope, receive, send), timeout=1)
        self.assertEqual(received[0]["status"], 408)
        self.assertIn(b"body_timeout", received[1]["body"])
        app.assert_not_called()


@unittest.skipUnless(os.getenv("QUANTLAB_TEST_POSTGRES_DSN"), "local PostgreSQL test DSN not configured")
class PostgresApiTests(ApiFixture, unittest.TestCase):
    def test_authenticated_workflow(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo

        base = os.environ["QUANTLAB_TEST_POSTGRES_DSN"]
        dbname = "quantlab_api_test_" + uuid4().hex
        with psycopg.connect(base, autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
            try:
                dsn = make_conninfo(base, dbname=dbname)
                with Archive(postgres_dsn=dsn):
                    pass
                self.exercise_archive(lambda: Archive(postgres_dsn=dsn, initialize=False))
            finally:
                admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(dbname)))
