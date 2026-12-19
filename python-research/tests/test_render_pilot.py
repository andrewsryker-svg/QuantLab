"""Hosted pilot tests against disposable PostgreSQL."""
from datetime import date
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from intelligence import pilot
from test_intelligence_api import ApiFixture
from test_intelligence_analysis import ingest
from fastapi.testclient import TestClient


@unittest.skipUnless(os.getenv("QUANTLAB_TEST_POSTGRES_DSN"), "local PostgreSQL test DSN not configured")
class PilotTests(ApiFixture, unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo

        base = os.environ["QUANTLAB_TEST_POSTGRES_DSN"]
        admin = psycopg.connect(base, autocommit=True)
        self.addCleanup(admin.close)
        name = "quantlab_pilot_test_" + uuid4().hex
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        self.addCleanup(admin.execute, sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
        self.enter_environment = patch.dict(os.environ, {
            "QUANTLAB_POSTGRES_DSN": make_conninfo(base, dbname=name),
            "QUANTLAB_OIDC_ISSUER": "https://identity.example.test/",
            "QUANTLAB_OIDC_JWKS_URL": "https://identity.example.test/jwks",
            "QUANTLAB_OIDC_AUDIENCE": "https://quantlab-api.example.test",
            "QUANTLAB_PUBLIC_ORIGIN": "https://pilot.example.test",
            "QUANTLAB_AUTH0_CLIENT_ID": "public-client",
        })
        self.enter_environment.start()
        self.addCleanup(self.enter_environment.stop)
        pilot.initialize()
        pilot.initialize()

    def test_ingestion_checkpoint_lock_and_failure_replay(self):
        first, last = date(2024, 1, 1), date(2024, 1, 20)
        with pilot.open_archive() as archive, pilot.open_archive() as other:
            with pilot.exclusive(other, pilot.INGEST_LOCK) as acquired:
                self.assertTrue(acquired)
                self.assertIsNone(pilot.ingest_once(archive, None, last, first))
            with patch.object(archive, "ingest", side_effect=RuntimeError("fixture interruption")):
                with self.assertRaises(RuntimeError):
                    pilot.ingest_once(archive, None, last, first)
            row = archive.connection.raw("SELECT checkpoint, status FROM quantlab_pilot_state").fetchone()
            self.assertEqual(tuple(row.values()), (None, "failed"))
            with patch.object(archive, "ingest", return_value={"pages": 1, "new_revisions": 1}) as run:
                pilot.ingest_once(archive, None, last, first)
                pilot.ingest_once(archive, None, last, first)
                self.assertEqual([call.args[1:] for call in run.call_args_list],
                                 [(first, date(2024, 1, 7)), (date(2024, 1, 6), date(2024, 1, 12))])

    def test_worker_recovers_claim_and_rejects_overlap(self):
        with pilot.open_archive() as archive, pilot.open_archive() as other:
            ingest(archive, title="Pilot fixture")
            job_id = archive.enqueue_analysis(1)
            with pilot.exclusive(other, pilot.WORKER_LOCK) as acquired:
                self.assertTrue(acquired)
                pilot.work(archive, Event())
                self.assertEqual(archive.analysis_jobs(job_id)[0]["status"], "pending")
            with self.assertRaises(KeyboardInterrupt):
                broken = Mock(name="interrupted provider")
                broken.name = "mock"
                broken.generate.side_effect = KeyboardInterrupt
                archive.process_analysis({"mock": broken})
            self.assertEqual(archive.analysis_jobs(job_id)[0]["status"], "running")
            stop = Event()
            process = archive.process_analysis
            def once(*args):
                result = process(*args)
                stop.set()
                return result
            with patch.object(archive, "process_analysis", side_effect=once):
                pilot.work(archive, stop)
            self.assertEqual(archive.analysis_jobs(job_id)[0]["status"], "succeeded")
            self.assertEqual(len(archive.analyses()), 1)
            self.assertEqual(pilot.operational_status(archive)["recent_finished_jobs"][0]["id"], job_id)

    def test_static_config_security_and_database_readiness(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            (path / "index.html").write_text("Pilot shell")
            with patch.object(pilot, "FRONTEND", path):
                app = pilot.create_app()
            with TestClient(app, base_url="https://pilot.example.test") as client:
                home = client.get("/")
                self.assertEqual(home.text, "Pilot shell")
                self.assertIn("frame-ancestors 'none'", home.headers["content-security-policy"])
                self.assertEqual(client.get("/config.json").json()["apiOrigin"], "https://pilot.example.test")
                self.assertEqual(client.get("/api/v1/ready").status_code, 200)
                self.assertEqual(client.get("/api/v1/admin/status").status_code, 401)
                self.assertEqual(client.get("/", headers={"Host": "untrusted.example"}).status_code, 400)
