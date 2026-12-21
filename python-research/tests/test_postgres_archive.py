"""Optional real PostgreSQL integration tests against disposable databases."""
from pathlib import Path
import os
import hashlib
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from test_intelligence_analysis import ingest
from intelligence.import_archive import TABLES, import_sqlite
from intelligence.postgres import PostgresError, _sql
from intelligence.storage import Archive


class DialectTests(unittest.TestCase):
    def test_generated_insert_and_conflict(self):
        statement, generated = _sql("INSERT OR IGNORE INTO ai_jobs VALUES (NULL, ?)")
        self.assertTrue(generated)
        self.assertEqual(statement, "INSERT INTO ai_jobs VALUES (DEFAULT, %s) ON CONFLICT DO NOTHING RETURNING id")
        self.assertEqual(_sql("UPDATE identity_observations SET last_seen=max(last_seen, ?)"),
                         ("UPDATE identity_observations SET last_seen=greatest(last_seen, %s)", False))

    def test_import_manifest_covers_all_sqlite_archive_tables(self):
        with Archive(":memory:") as archive:
            tables = {row[0] for row in archive.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertEqual(set(TABLES), tables)


@unittest.skipUnless(os.environ.get("QUANTLAB_TEST_POSTGRES_DSN"), "local PostgreSQL test DSN not configured")
class PostgresArchiveTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo

        base = os.environ["QUANTLAB_TEST_POSTGRES_DSN"]
        admin = psycopg.connect(base, autocommit=True, connect_timeout=5)
        self.addCleanup(admin.close)
        database = "quantlab_test_" + uuid4().hex
        name = sql.Identifier(database)
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))
        self.addCleanup(admin.execute, sql.SQL("DROP DATABASE {}").format(name))
        self.dsn = make_conninfo(base, dbname=database)
        tmp = self.enterContext(TemporaryDirectory()) if hasattr(self, "enterContext") else self._temp_directory()
        self.path = Path(tmp) / "source.db"

    def _temp_directory(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return tmp.name

    def test_empty_import(self):
        with Archive(self.path):
            pass
        with Archive(postgres_dsn=self.dsn) as dest:
            report = import_sqlite(self.path, dest)
            self.assertEqual(set(report["tables"]), set(TABLES))
            self.assertTrue(all(row["sqlite"] == row["postgresql"] and row["sqlite"]["count"] == 0
                                for row in report["tables"].values()))
            self.assertEqual(import_sqlite(self.path, dest, verify_only=True)["mode"], "verified")

    @unittest.skipUnless(shutil.which("pg_dump") and shutil.which("pg_restore"), "PostgreSQL backup client tools unavailable")
    def test_logical_backup_checksum_and_restore(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import conninfo_to_dict, make_conninfo
        from intelligence.import_archive import _digest
        from intelligence import pilot

        with patch.dict(os.environ, {"QUANTLAB_POSTGRES_DSN": self.dsn}):
            pilot.initialize()
            with pilot.open_archive() as source:
                ingest(source)
                ingest(source, abstract="Updated fixture")
                source.enqueue_analysis(1)
                source.process_analysis()
                pilot.mark(source, "ingestion", "succeeded", "2024-01-01")

        def digest(dsn):
            with Archive(postgres_dsn=dsn, initialize=False) as archive:
                return {table: _digest(table, sorted((tuple(row.values()) for row in archive.connection.raw(
                    f'SELECT * FROM "{table}"')), key=repr))
                    for table in (*TABLES, "quantlab_schema", "quantlab_pilot_state")}

        def environment(dsn):
            settings = conninfo_to_dict(dsn)
            keys = {"host": "PGHOST", "port": "PGPORT", "user": "PGUSER", "dbname": "PGDATABASE",
                    "password": "PGPASSWORD", "sslmode": "PGSSLMODE"}
            return {**os.environ, **{target: settings[key] for key, target in keys.items() if key in settings}}

        expected = digest(self.dsn)
        backup = self.path.with_suffix(".dump")
        subprocess.run(["pg_dump", "--format=custom", "-Z0", "--no-owner", "--no-acl", "--file", str(backup)],
                       env=environment(self.dsn), check=True, capture_output=True)
        checksum = hashlib.sha256(backup.read_bytes()).hexdigest()
        copy = backup.with_suffix(".copy")
        shutil.copyfile(backup, copy)
        self.assertEqual(hashlib.sha256(copy.read_bytes()).hexdigest(), checksum)
        base = os.environ["QUANTLAB_TEST_POSTGRES_DSN"]
        admin = psycopg.connect(base, autocommit=True)
        self.addCleanup(admin.close)
        target = "quantlab_restore_" + uuid4().hex
        name = sql.Identifier(target)
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))
        self.addCleanup(admin.execute, sql.SQL("DROP DATABASE {}").format(name))
        destination = make_conninfo(base, dbname=target)
        subprocess.run(["pg_restore", "--exit-on-error", "--no-owner", "--no-acl", "--dbname", target, str(copy)],
                       env=environment(destination), check=True, capture_output=True)
        self.assertEqual(digest(destination), expected)

    def test_write_lock_and_single_running_job_across_connections(self):
        from intelligence.providers import MockProvider

        with Archive(postgres_dsn=self.dsn) as first, Archive(postgres_dsn=self.dsn) as second:
            second.connection.raw("SET lock_timeout TO '100ms'")
            with first.connection:
                with self.assertRaisesRegex(PostgresError, "55P03"):
                    second.save_matter("Blocked writer")
            self.assertEqual(second.matters(), [])
            self.assertEqual(second.save_matter("Writer recovered"), 1)
            ingest(first)
            job = first.enqueue_analysis(1)
            queued = second.enqueue_analysis(1, model="next-job")

            class CheckingProvider(MockProvider):
                def generate(self, request):
                    with self_test.assertRaisesRegex(ValueError, "A job is running"):
                        second.process_analysis(job_id=queued)
                    return super().generate(request)

            self_test = self
            self.assertEqual(first.process_analysis({"mock": CheckingProvider()}, job_id=job)["status"], "succeeded")
            self.assertEqual(second.process_analysis(job_id=queued)["status"], "succeeded")

    def test_populated_import_rollback_retry_and_normal_operations(self):
        with Archive(self.path) as archive:
            ingest(archive)
            ingest(archive, abstract="Revision two")
            ingest(archive, title="Ambiguous change")
            pending = archive.identity_observations()[0]["id"]
            archive.decide_identity(pending, "unresolved", "Reviewer preserved disagreement")
            with archive.connection as db:
                db.execute("INSERT INTO identity_review_candidates VALUES (?, ?, ?, ?)",
                           ("federal_register", "legacy-number", 1, "Legacy collision"))
            archive.resolve_source_identity("federal_register", "legacy-number", 1, "Legacy review")
            ingest(archive, document_number="new-number", title="Related source")
            event = archive.create_canonical_event("Existing event")
            archive.link_document(event, 1)
            matter = archive.save_matter("Existing matter")
            archive.associate_matter(matter, event, "Event membership", event=True)
            archive.associate_matter(matter, 2, "Direct membership")
            link = archive.add_relationship(2, 1, "amends", "Source reference")
            archive.review_relationship(link, "confirmed", "Reviewed", "Operator")
            archive.enqueue_analysis(1)
            archive.process_analysis()
            aid = archive.analyses()[0]["id"]
            archive.review_analysis(aid, "approved", "Operator", "Checked")
            archive.review_analysis(aid, "corrected", "Operator", "Removed claim", correction={"claims": []})
            history = archive.history(1)
            timeline = archive.timeline(matter)
        original_bytes = self.path.read_bytes()
        with Archive(postgres_dsn=self.dsn) as dest:
            original = dest.connection.raw

            def interrupt(sql, params=()):
                if sql.startswith('INSERT INTO "ai_reviews"'):
                    raise KeyboardInterrupt()
                return original(sql, params)

            with patch.object(dest.connection, "raw", side_effect=interrupt):
                with self.assertRaises(KeyboardInterrupt):
                    import_sqlite(self.path, dest)
            self.assertEqual(dest.list(), [])
            report = import_sqlite(self.path, dest)
            self.assertEqual(report["mode"], "imported")
            self.assertTrue(all(row["sqlite"]["count"] > 0 for row in report["tables"].values()))
            self.assertEqual(import_sqlite(self.path, dest)["mode"], "verified")
        self.assertEqual(self.path.read_bytes(), original_bytes)
        with Archive(postgres_dsn=self.dsn) as dest:
            self.assertEqual(dest.history(1), history)
            self.assertEqual(dest.timeline(matter), timeline)
            self.assertEqual(dest.analyses(aid)[0]["status"], "corrected")
            self.assertEqual(dest.identity_history(pending)[0]["rationale"], "Reviewer preserved disagreement")
            with self.assertRaises(PostgresError):
                dest.associate_matter(matter, 999, "Missing target")
            self.assertGreater(dest.save_matter("New matter"), matter)
            ingest(dest, document_number="after-import", title="New publication")
            self.assertEqual(dest.list()[0]["id"], 3)
            dest.enqueue_analysis(3)
            self.assertEqual(dest.process_analysis()["status"], "succeeded")
            with self.assertRaisesRegex(ValueError, "verification failed"):
                import_sqlite(self.path, dest)
