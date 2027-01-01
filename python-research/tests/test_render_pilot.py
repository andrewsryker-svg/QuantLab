"""Hosted pilot tests against disposable PostgreSQL."""
from datetime import date
from importlib.util import find_spec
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


class PilotActivationTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("psycopg"), "optional PostgreSQL driver unavailable")
    def test_verified_tls_rejects_weak_and_pooled_dsn(self):
        with patch.dict(os.environ, {"QUANTLAB_REQUIRE_VERIFIED_DB_TLS": "true"}), patch.object(pilot, "Archive") as archive:
            for dsn in ("host=db.example sslmode=require", "host=ep-test-pooler.example sslmode=verify-full"):
                with patch.dict(os.environ, {"QUANTLAB_POSTGRES_DSN": dsn}), self.assertRaises(ValueError):
                    pilot.open_archive()
            archive.assert_not_called()

    def test_disabled_ingestion_never_opens_archive(self):
        with patch.dict(os.environ, {"QUANTLAB_PILOT_BACKGROUND_ENABLED": "false"}), \
                patch("sys.argv", ["pilot", "ingest"]), \
                patch.object(pilot, "open_archive") as archive:
            pilot.main()
        archive.assert_not_called()

    def test_disabled_worker_waits_without_opening_archive(self):
        with patch.dict(os.environ, {"QUANTLAB_PILOT_BACKGROUND_ENABLED": "false"}), \
                patch("sys.argv", ["pilot", "worker"]), patch.object(pilot.signal, "signal"), \
                patch.object(pilot, "Event") as event, patch.object(pilot, "open_archive") as archive:
            pilot.main()
        archive.assert_not_called()
        event.return_value.wait.assert_called_once_with()

    def test_invalid_activation_setting_fails_closed(self):
        with patch.dict(os.environ, {"QUANTLAB_PILOT_BACKGROUND_ENABLED": "yes"}), \
                patch("sys.argv", ["pilot", "ingest"]), patch.object(pilot, "open_archive") as archive:
            with self.assertRaises(SystemExit) as error:
                pilot.main()
        self.assertEqual(error.exception.code, 1)
        archive.assert_not_called()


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
            "QUANTLAB_OIDC_JWKS_URL": "https://identity.example.test/.well-known/jwks.json",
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
            from intelligence.production_config import validate
            config = dict(os.environ, QUANTLAB_POSTGRES_DSN="host=db.example user=web dbname=archive",
                          PGSSLMODE="verify-full", PGSSLROOTCERT="/trust/ca.pem",
                          QUANTLAB_REQUIRE_VERIFIED_DB_TLS="true", QUANTLAB_HOSTED_LIMITS="true",
                          QUANTLAB_API_ROLES="{}")
            # This test uses a local Unix socket. Actual production TLS is exercised in the image rehearsal.
            with patch.object(pilot, "FRONTEND", path), patch.object(pilot, "validate", return_value=validate(config)):
                app = pilot.create_app()
            with TestClient(app, base_url="https://pilot.example.test") as client:
                home = client.get("/")
                self.assertEqual(home.text, "Pilot shell")
                self.assertIn("frame-ancestors 'none'", home.headers["content-security-policy"])
                self.assertEqual(client.get("/config.json").json()["apiOrigin"], "https://pilot.example.test")
                self.assertEqual(client.get("/api/v1/ready").status_code, 200)
                self.assertEqual(client.get("/api/v1/admin/status").status_code, 401)
                self.assertEqual(client.get("/", headers={"Host": "untrusted.example"}).status_code, 400)
                with pilot.open_archive() as archive:
                    archive.connection.raw("DROP TABLE quantlab_pilot_state")
                self.assertEqual(client.get("/api/v1/health").status_code, 200)
                self.assertEqual(client.get("/api/v1/ready").status_code, 503)
                pilot.initialize()
                self.assertEqual(client.get("/api/v1/ready").status_code, 200)

    def test_bounded_worker_processes_one_and_replays_safely(self):
        with pilot.open_archive() as archive, pilot.open_archive() as other:
            ingest(archive)
            first = archive.enqueue_analysis(1)
            second = archive.enqueue_analysis(1, model="second")
            with pilot.exclusive(other, pilot.WORKER_LOCK):
                pilot.work(archive, Event(), max_jobs=1)
                self.assertEqual(archive.analysis_jobs(first)[0]["status"], "pending")
            pilot.work(archive, Event(), max_jobs=1)
            self.assertEqual(archive.analysis_jobs(first)[0]["status"], "succeeded")
            self.assertEqual(archive.analysis_jobs(second)[0]["status"], "pending")
            pilot.work(archive, Event(), max_jobs=1)
            pilot.work(archive, Event(), max_jobs=1)
            self.assertEqual(len(archive.analyses()), 2)
            with self.assertRaisesRegex(ValueError, "storage safety threshold"):
                pilot.check_storage(archive, 1)

    def test_background_grants_exclude_review_and_admin_writes(self):
        # Role names are cluster-wide. Use a unique test role and substitute only
        # that fixed identifier in the operator grant script.
        from intelligence.postgres import PostgresError
        role = "quantlab_background_test_" + uuid4().hex
        with pilot.open_archive() as owner, pilot.open_archive() as worker:
            owner.connection.raw(f"CREATE ROLE {role} NOLOGIN")
            try:
                grants = (Path(__file__).resolve().parents[2] / "scripts/ci/background-grants.sql").read_text()
                owner.connection.raw(grants.replace("quantlab_background", role))
                ingest(owner)
                job = owner.enqueue_analysis(1)
                worker.connection.raw(f"SET ROLE {role}")
                try:
                    ingest(worker, abstract="Changed content")
                    pilot.work(worker, Event(), max_jobs=1)
                    self.assertEqual(owner.analysis_jobs(job)[0]["status"], "succeeded")
                    for statement in ("INSERT INTO ai_reviews SELECT * FROM ai_reviews",
                                      "UPDATE identity_decisions SET rationale='bad'",
                                      "INSERT INTO relationship_reviews SELECT * FROM relationship_reviews",
                                      "INSERT INTO ai_analyses (job_id, parent_id, output, created_at) VALUES (1, 1, '{}', 'x')",
                                      "DELETE FROM source_revisions", "CREATE TABLE forbidden(id int)"):
                        with self.assertRaisesRegex(PostgresError, "42501"):
                            worker.connection.raw(statement)
                finally:
                    worker.connection.raw("RESET ROLE")
            finally:
                owner.connection.raw(f"DROP OWNED BY {role}")
                owner.connection.raw(f"DROP ROLE {role}")
