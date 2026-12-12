"""Lifecycle and additive migration regression tests."""
from datetime import date, datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from test_intelligence import DAY, RECORD, payload
from intelligence.federal_register import FederalRegister
from intelligence.models import EvidencePage, Source, SourceDocument
from intelligence.storage import Archive


class LifecycleTests(unittest.TestCase):
    def add_fr(self, archive, record):
        day = date.fromisoformat(record["publication_date"])
        adapter = FederalRegister(Mock(return_value=payload(record)))
        return archive.ingest(adapter, day, day)

    def test_matter_and_incomplete_timeline(self):
        with Archive(":memory:") as archive:
            matter = archive.save_matter("Original", organizations=["Agency"], jurisdiction="US")
            archive.save_matter("Updated", matter_id=matter, status="under review")
            self.add_fr(archive, dict(RECORD, publication_date="2024-02-02"))
            self.add_fr(archive, dict(RECORD, document_number="2024-00003", effective_on="2024-03-01"))
            undated = SourceDocument("undated", "Undated", "note", "needs_review", None, "", {})
            archive.record(Source("other", "Other", "", "", ""), EvidencePage(
                "fixture", datetime.now(timezone.utc), b"undated", (undated,)))
            archive.associate_matter(matter, 1, "Reviewed association")
            event = archive.create_canonical_event("One action")
            archive.link_document(event, 2)
            archive.associate_matter(matter, event, "Included action", event=True)
            archive.associate_matter(matter, 3, "Undated evidence")
            archive.link_document(event, 1)
            self.add_fr(archive, dict(RECORD, document_number="2024-00003", effective_on="2024-04-01"))
            timeline = archive.timeline(matter)
            self.assertEqual(timeline["matter"]["title"], "Updated")
            self.assertEqual([(r["id"], r["revision"]) for r in timeline["entries"]],
                             [(2, 1), (2, 2), (1, 1), (3, 1)])
            self.assertEqual([r["effective_date"] for r in timeline["entries"]],
                             ["2024-03-01", "2024-04-01", None, None])
            self.assertTrue(all(datetime.fromisoformat(r["retrieved_at"]).tzinfo is not None
                                for r in timeline["entries"]))
            with self.assertRaises(sqlite3.IntegrityError):
                archive.associate_matter(matter, 999, "Missing document")

    def test_source_evidence_and_review_history(self):
        with Archive(":memory:") as archive:
            correction = dict(RECORD, document_number="C1-2023-28996",
                              correction_of={"document_number": RECORD["document_number"]})
            self.add_fr(archive, correction)
            self.assertEqual(archive.relationships(), [])
            original = dict(RECORD, citation="89 FR 101", comments_close_on="2024-03-01")
            self.add_fr(archive, original)
            self.assertEqual(archive.history(2)[0]["event"]["original"]["citation"], "89 FR 101")
            self.assertEqual(self.add_fr(archive, correction)["new_revisions"], 0)
            self.add_fr(archive, correction)
            link, = archive.relationships()
            self.assertEqual((link["kind"], link["status"], link["origin"]),
                             ("corrects", "suggested", "source_metadata"))
            self.assertEqual(archive.evidence(link["response_sha256"]), payload(correction))
            with self.assertRaises(ValueError):
                archive.review_relationship(link["id"], "confirmed", " ", "reviewer")
            archive.review_relationship(link["id"], "confirmed", "Edition verified", "reviewer")
            archive.review_relationship(link["id"], "rejected", "Later evidence conflicts", "reviewer")
            self.assertEqual(archive.relationships(link["id"])[0]["status"], "rejected")
            self.assertEqual([r["outcome"] for r in archive.relationship_history(link["id"])],
                             ["confirmed", "rejected"])
            for source, target in ((1, 1), (1, 999), (1, 2)):
                with self.assertRaises(sqlite3.IntegrityError):
                    archive.add_relationship(source, target, "corrects", "Duplicate or invalid")
            with self.assertRaises(ValueError):
                archive.add_relationship(1, 2, "invented", "Invalid kind")

    def test_same_page_collision_blocks_correction_suggestion(self):
        correction = dict(RECORD, document_number="C1-2023-28996",
                          correction_of=RECORD["document_number"])
        collision = dict(RECORD, title="A different document with the same number")
        with Archive(":memory:") as archive:
            self.add_fr(archive, RECORD)
            page = payload(correction, collision)
            for _ in range(2):
                archive.ingest(FederalRegister(Mock(return_value=page)), DAY, DAY)
                self.assertEqual(archive.relationships(), [])
                self.assertEqual(len(archive.identity_observations()), 1)

    def test_v1_upgrade_rollback_and_reopen(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "archive.db"
            with Archive(path) as archive:
                self.add_fr(archive, RECORD)
                self.add_fr(archive, dict(RECORD, title="Changed"))
                observation, = archive.identity_observations()
                archive.decide_identity(observation["id"], "unresolved", "Pending")
                event = archive.create_canonical_event("Legacy event")
                archive.link_document(event, 1)
                with archive.connection as db:
                    db.execute("INSERT INTO identity_review_candidates VALUES (?, ?, ?, ?)",
                               ("federal_register", RECORD["document_number"], 1, "Legacy candidate"))
                archive.resolve_source_identity("federal_register", RECORD["document_number"], 1, "Legacy decision")
                snapshots = {t: [tuple(r) for r in archive.connection.execute("SELECT * FROM " + t)]
                             for t in ("sources", "source_documents", "source_revisions", "bodies", "retrievals",
                                       "identity_observations", "identity_decisions", "identity_review_candidates",
                                       "source_identity_resolutions", "canonical_events", "canonical_event_documents")}
                archive.connection.executescript("""
                    DROP TABLE ai_reviews;
                    DROP TABLE ai_analyses;
                    DROP TABLE ai_attempts;
                    DROP TABLE ai_jobs;
                    DROP TABLE relationship_reviews;
                    DROP TABLE policy_relationships;
                    DROP TABLE matter_events;
                    DROP TABLE matter_documents;
                    DROP TABLE policy_matters;
                    PRAGMA user_version=1;
                """)
            with patch("intelligence.storage.LIFECYCLE_SCHEMA", "CREATE TABLE partial(i); INVALID SQL;"):
                with self.assertRaises(sqlite3.OperationalError):
                    Archive(path)
            db = sqlite3.connect(path)
            try:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
                self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='partial'").fetchone())
            finally:
                db.close()
            with Archive(path) as archive:
                self.assertEqual(archive.connection.execute("PRAGMA user_version").fetchone()[0], 3)
                for table, before in snapshots.items():
                    self.assertEqual([tuple(r) for r in archive.connection.execute("SELECT * FROM " + table)], before)
                matter = archive.save_matter("Preserved")
            with Archive(path) as archive:
                self.assertEqual(archive.matters(matter)[0]["title"], "Preserved")
                self.assertEqual(archive.connection.execute("PRAGMA foreign_key_check").fetchall(), [])
