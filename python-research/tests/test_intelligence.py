"""Federal Register fixture and persistent archive tests."""
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import sqlite3
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from intelligence.federal_register import BASE, FederalRegister, _SafeRedirect
from intelligence.models import Event, EvidencePage, Source
from intelligence.storage import Archive, AmbiguousSourceIdentity


DAY = date(2024, 1, 3)
RECORD = {
    "document_number": "2023-28996", "publication_date": "2024-01-03",
    "html_url": "https://www.federalregister.gov/documents/example",
    "pdf_url": "https://www.govinfo.gov/example.pdf",
    "title": "Example proposed rule", "type": "Proposed Rule",
    "abstract": "Example evidence", "agencies": [{"name": "Example Agency"}],
    "effective_on": None, "action": "Proposed rule.",
}


def payload(*records, **extra):
    return json.dumps({"results": records, **extra}).encode()


def create_legacy_archive(path, documents):
    """Build the shipped v0 schema with literal legacy IDs and revision rows."""
    db = sqlite3.connect(path)
    db.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE sources (key TEXT PRIMARY KEY, metadata TEXT NOT NULL);
        CREATE TABLE bodies (sha256 TEXT PRIMARY KEY, content BLOB NOT NULL);
        CREATE TABLE retrievals (id INTEGER PRIMARY KEY, source_key TEXT NOT NULL REFERENCES sources(key),
            source_metadata TEXT NOT NULL, request_url TEXT NOT NULL, retrieved_at TEXT NOT NULL,
            sha256 TEXT NOT NULL REFERENCES bodies(sha256));
        CREATE TABLE events (id INTEGER PRIMARY KEY, source_key TEXT NOT NULL REFERENCES sources(key),
            external_id TEXT NOT NULL, publication_date TEXT NOT NULL, UNIQUE(source_key, external_id));
        CREATE INDEX events_publication ON events(publication_date, id);
        CREATE TABLE revisions (event_id INTEGER NOT NULL REFERENCES events(id), revision INTEGER NOT NULL,
            retrieval_id INTEGER NOT NULL REFERENCES retrievals(id), ingested_at TEXT NOT NULL,
            record_sha256 TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(event_id, revision));
    """)
    db.execute("INSERT INTO sources VALUES (?, ?)", ("federal_register", '{"key":"federal_register"}'))
    for document in documents:
        doc_id = document["id"]
        db.execute("INSERT INTO events VALUES (?, ?, ?, ?)",
                   (doc_id, "federal_register", document["external_id"], document["publication_date"]))
        for revision, record in enumerate(document["revisions"], 1):
            raw = record["raw"]
            digest = hashlib.sha256(raw).hexdigest()
            retrieval_id = doc_id * 100 + revision
            db.execute("INSERT OR IGNORE INTO bodies VALUES (?, ?)", (digest, raw))
            db.execute("INSERT INTO retrievals VALUES (?, ?, ?, ?, ?, ?)",
                       (retrieval_id, "federal_register", '{"key":"federal_register"}',
                        "https://fixture.invalid/page", "2024-01-03T12:00:00+00:00", digest))
            db.execute("INSERT INTO revisions VALUES (?, ?, ?, ?, ?, ?)",
                       (doc_id, revision, retrieval_id, "2024-01-03T12:01:00+00:00",
                        record["record_hash"], record["payload"]))
    db.commit()
    db.close()


def legacy_revision(number, abstract, raw):
    original = dict(RECORD, document_number=number, abstract=abstract)
    payload_text = json.dumps({"original": original, "title": "Legacy evidence"},
                              sort_keys=True, separators=(",", ":"))
    return {"raw": raw, "payload": payload_text,
            "record_hash": hashlib.sha256(json.dumps(original, sort_keys=True,
                separators=(",", ":")).encode()).hexdigest()}


class IntelligenceTests(unittest.TestCase):
    def test_cursor_pagination_and_date_precision(self):
        next_url = BASE + "?page=2&search_after_cursor=example"
        rule = dict(RECORD, document_number="2024-00001", type="Rule", action="Final rule.", effective_on="2024-02-01")
        fetch = Mock(side_effect=[payload(RECORD, next_page_url=next_url), payload(rule)])
        sleep = Mock()
        pages = list(FederalRegister(fetch, sleep).pages(DAY, DAY))
        initial = parse_qs(urlsplit(fetch.call_args_list[0].args[0]).query)
        self.assertEqual(initial["conditions[publication_date][gte]"], ["2024-01-03"])
        self.assertEqual(initial["conditions[publication_date][lte]"], ["2024-01-03"])
        fetch.assert_called_with(next_url)
        sleep.assert_called_once_with(1)
        proposal, published = (page.events[0] for page in pages)
        self.assertEqual(proposal.policy_status, "proposed")
        self.assertEqual(published.policy_status, "rule_published")
        self.assertEqual(published.effective_date, date(2024, 2, 1))
        self.assertIsNone(published.published_at)
        self.assertIsNone(published.event_date)
        self.assertEqual(proposal.organizations, ("Example Agency",))

    def test_real_empty_response_shape_and_malformed_response(self):
        empty = Mock(return_value=b'{"count":0,"total_pages":0}')
        self.assertEqual(list(FederalRegister(empty).pages(DAY, DAY))[0].events, ())
        with self.assertRaisesRegex(ValueError, "no document list"):
            list(FederalRegister(Mock(return_value=b'{"count":1}')).pages(DAY, DAY))

    def test_agency_action_distinguishes_correction_from_proposal(self):
        record = dict(RECORD, action="Proposed rule; correction.")
        adapter = FederalRegister(Mock(return_value=payload(record)))
        page, = adapter.pages(DAY, DAY)
        event, = page.events
        self.assertEqual(event.policy_status, "correction_published")
        self.assertEqual(event.original["action"], "Proposed rule; correction.")
        self.assertEqual(event.source_document_identifier, RECORD["document_number"])
        self.assertEqual(event.source_metadata, record)

    def test_action_classification_and_ambiguous_metadata(self):
        cases = {"Withdrawal of proposed rule.": "withdrawal", "Extension of comment period.": "comment_period_extension", "Notice of hearing.": "hearing", "Notice.": "notice_published", "Interim final rule; request for comments.": "needs_review", "": "needs_review"}
        for action, expected in cases.items():
            with self.subTest(action=action):
                page, = FederalRegister(Mock(return_value=payload(dict(RECORD, action=action)))).pages(DAY, DAY)
                self.assertEqual(page.events[0].policy_status, expected)

    def test_missing_next_page_does_not_silently_truncate(self):
        adapter = FederalRegister(Mock(return_value=payload(RECORD, total_pages=2)))
        with Archive(":memory:") as archive:
            with self.assertRaisesRegex(ValueError, "missing the next page"):
                archive.ingest(adapter, DAY, DAY)
            self.assertEqual(archive.list(), [])

    def test_redirect_to_untrusted_host_is_rejected_before_request(self):
        with self.assertRaisesRegex(ValueError, "pagination URL"):
            _SafeRedirect().redirect_request(None, None, 302, "Found", {}, "https://other.example/documents")

    def test_transient_retry_and_off_origin_cursor(self):
        rate_limit = HTTPError(BASE, 429, "rate limited", {"Retry-After": "3"}, None)
        retry_fetch = Mock(side_effect=[rate_limit, payload(RECORD)])
        sleep = Mock()
        list(FederalRegister(retry_fetch, sleep).pages(DAY, DAY))
        sleep.assert_called_once_with(3)
        fetch = Mock(return_value=payload(RECORD, next_page_url="https://other.example/documents"))
        with self.assertRaisesRegex(ValueError, "pagination URL"):
            list(FederalRegister(fetch, Mock()).pages(DAY, DAY))
        self.assertEqual(fetch.call_count, 1)

    def test_exhausted_retries_preserve_prior_pages_and_replay(self):
        next_url = BASE + "?page=2&search_after_cursor=example"
        first = payload(RECORD, next_page_url=next_url, total_pages=2)
        second_record = dict(RECORD, document_number="2024-00001")
        failure = HTTPError(BASE, 503, "unavailable", {}, None)
        failing = FederalRegister(Mock(side_effect=[first, failure, failure, failure]), Mock())
        with Archive(":memory:") as archive:
            with self.assertRaises(HTTPError):
                archive.ingest(failing, DAY, DAY)
            self.assertEqual(len(archive.list()), 1)
            replay = FederalRegister(Mock(side_effect=[first, payload(second_record, total_pages=2)]), Mock())
            self.assertEqual(archive.ingest(replay, DAY, DAY), {"pages": 2, "new_revisions": 1})
            self.assertEqual(len(archive.list()), 2)

    def test_pagination_changes_during_ingestion_are_rejected(self):
        next_url = BASE + "?page=2&search_after_cursor=example"
        fetch = Mock(side_effect=[payload(RECORD, next_page_url=next_url, total_pages=2),
                                  payload(RECORD, total_pages=3)])
        with Archive(":memory:") as archive:
            with self.assertRaisesRegex(ValueError, "missing the next page"):
                archive.ingest(FederalRegister(fetch, Mock()), DAY, DAY)
            self.assertEqual(len(archive.list()), 1)

    def test_backfill_replay_revision_and_original_bytes_after_reopen(self):
        original = payload(RECORD)
        updated = payload(dict(RECORD, abstract="Revised evidence"))
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "archive.sqlite3"
            with Archive(db) as archive:
                adapter = FederalRegister(Mock(side_effect=[original, original, updated, original]))
                counts = [archive.ingest(adapter, DAY, DAY)["new_revisions"] for _ in range(4)]
                self.assertEqual(counts, [1, 0, 1, 1])
            with Archive(db) as archive:
                row, = archive.list(DAY, DAY)
                revisions = archive.history(row["id"])
                self.assertEqual([item["revision"] for item in revisions], [1, 2, 3])
                self.assertEqual([item["event"]["description"] for item in revisions],
                                 ["Example evidence", "Revised evidence", "Example evidence"])
                digest = hashlib.sha256(original).hexdigest()
                self.assertEqual(row["sha256"], digest)
                self.assertEqual(archive.evidence(digest), original)
                self.assertEqual(row["source"]["key"], "federal_register")
                self.assertEqual(archive.list(end=date(2023, 12, 31)), [])

    def test_failed_page_is_atomic(self):
        adapter = FederalRegister(Mock(return_value=payload(RECORD)))
        page, = adapter.pages(DAY, DAY)
        bad = replace(page.events[0], title=None, original={"invalid": float("nan")})
        with Archive(":memory:") as archive:
            with self.assertRaisesRegex(ValueError, "Out of range float values"):
                archive.record(adapter.source, replace(page, events=page.events + (bad,)))
            self.assertEqual(archive.list(), [])
            self.assertEqual(archive.connection.execute("SELECT count(*) FROM retrievals").fetchone()[0], 0)

    def test_external_id_and_source_identifier_conflict_rolls_back(self):
        source = Source("test_source", "Test", "https://example.test", "primary", "public")
        first = Event("external-a", "A", "document", "needs_review", DAY,
                      "https://example.test/a", {"record": "a"}, source_document_identifier="stable-a")
        second = replace(first, external_id="external-b", title="B", original={"record": "b"},
                         source_document_identifier="stable-b")
        now = datetime.now(timezone.utc)
        with Archive(":memory:") as archive:
            archive.record(source, EvidencePage("https://example.test", now, b"a", (first,)))
            archive.record(source, EvidencePage("https://example.test", now, b"b", (second,)))
            before = archive.connection.execute("SELECT count(*) FROM source_revisions").fetchone()[0]
            conflict = replace(first, source_document_identifier="stable-b")
            self.assertEqual(archive.record(source, EvidencePage("https://example.test", now, b"conflict", (conflict,))), 0)
            self.assertEqual(archive.connection.execute("SELECT count(*) FROM source_revisions").fetchone()[0], before)
            review, = archive.identity_observations()
            self.assertIn("different documents", review["reason"])
            self.assertEqual(archive.evidence(review["response_sha256"]), b"conflict")

    def test_corrected_publication_date_appends_revision_to_same_document(self):
        first_record = dict(RECORD)
        corrected = dict(RECORD, publication_date="2024-01-04", abstract="Corrected publication metadata")
        first_page, = FederalRegister(Mock(return_value=payload(first_record))).pages(DAY, DAY)
        later_day = date(2024, 1, 4)
        corrected_page, = FederalRegister(Mock(return_value=payload(corrected))).pages(later_day, later_day)
        with Archive(":memory:") as archive:
            archive.record(FederalRegister.source, first_page)
            source_document_id = archive.list(DAY, DAY)[0]["id"]
            before = archive.history(source_document_id)
            self.assertEqual(archive.record(FederalRegister.source, corrected_page), 0)
            self.assertEqual(archive.record(FederalRegister.source, corrected_page), 0)
            review, = archive.identity_observations()
            self.assertEqual(archive.history(source_document_id), before)
            with self.assertRaisesRegex(ValueError, "rationale"):
                archive.decide_identity(review["id"], "existing", " ", source_document_id)
            with self.assertRaisesRegex(ValueError, "same source"):
                archive.decide_identity(review["id"], "existing", "Invalid target", 999)
            self.assertEqual(archive.identity_history(review["id"]), [])
            archive.connection.execute("""
                CREATE TRIGGER fail_decision BEFORE INSERT ON identity_decisions
                BEGIN SELECT raise(ABORT, 'forced decision failure'); END
            """)
            with self.assertRaisesRegex(sqlite3.IntegrityError, "forced decision failure"):
                archive.decide_identity(review["id"], "existing", "Test rollback", source_document_id)
            self.assertEqual(archive.history(source_document_id), before)
            self.assertEqual(archive.identity_history(review["id"]), [])
            archive.connection.execute("DROP TRIGGER fail_decision")
            archive.decide_identity(review["id"], "unresolved", "Check the archived edition")
            archive.decide_identity(review["id"], "existing", "Confirmed corrected date", source_document_id)
            self.assertEqual([d["outcome"] for d in archive.identity_history(review["id"])],
                             ["unresolved", "existing"])
            self.assertEqual(archive.record(FederalRegister.source, corrected_page), 0)
            self.assertEqual(archive.connection.execute("SELECT count(*) FROM source_documents").fetchone()[0], 1)
            self.assertEqual(archive.list()[0]["id"], source_document_id)
            row, = archive.list(later_day, later_day)
            self.assertEqual(row["source_document_identifier"], RECORD["document_number"])
            self.assertEqual([entry["revision"] for entry in archive.history(source_document_id)], [1, 2])
            history = archive.history(source_document_id)
            self.assertEqual(history[0]["event"]["publication_date"], "2024-01-03")
            self.assertEqual(history[1]["event"]["publication_date"], "2024-01-04")
            self.assertEqual(row["document_metadata"]["publication_date"], "2024-01-04")
            self.assertEqual(history[0]["sha256"], before[0]["sha256"])

    def test_reused_number_with_different_url_can_be_confirmed_distinct(self):
        reused = dict(RECORD, html_url="https://www.federalregister.gov/documents/distinct")
        adapter = FederalRegister(Mock(side_effect=[payload(RECORD), payload(reused), payload(reused)]))
        with Archive(":memory:") as archive:
            archive.ingest(adapter, DAY, DAY)
            original, = archive.list()
            before = archive.history(original["id"])
            self.assertEqual(archive.ingest(adapter, DAY, DAY)["new_revisions"], 0)
            review, = archive.identity_observations()
            self.assertEqual(review["payload"]["external_id"], review["payload"]["source_document_identifier"])
            other = archive.decide_identity(review["id"], "distinct", "Official editions differ")
            self.assertNotEqual(other, original["id"])
            self.assertEqual(archive.ingest(adapter, DAY, DAY)["new_revisions"], 0)
            self.assertEqual(archive.history(original["id"]), before)
            promoted, = archive.history(other)
            self.assertEqual(promoted["record_sha256"], review["record_sha256"])
            self.assertEqual(archive.evidence(promoted["sha256"]), payload(reused))

    def test_reopen_preserves_identity_decisions_and_repeat_confirmation_is_rejected(self):
        corrected = dict(RECORD, html_url="https://www.federalregister.gov/documents/corrected")
        first, changed = (next(FederalRegister(Mock(return_value=payload(record))).pages(DAY, DAY))
                          for record in (RECORD, corrected))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "archive.sqlite3"
            with Archive(path) as archive:
                archive.record(FederalRegister.source, first)
                document_id = archive.list()[0]["id"]
                archive.record(FederalRegister.source, changed)
                observation_id = archive.identity_observations()[0]["id"]
                archive.decide_identity(observation_id, "unresolved", "Check the source")
                archive.decide_identity(observation_id, "existing", "Source verified", document_id)
                history = archive.history(document_id)
                decisions = archive.identity_history(observation_id)
                observation, = archive.identity_observations(observation_id)
            with Archive(path) as archive:
                self.assertEqual(archive.identity_observations(observation_id), [observation])
                with self.assertRaisesRegex(ValueError, "already confirmed"):
                    archive.decide_identity(observation_id, "existing", "Retry", document_id)
                self.assertEqual(archive.record(FederalRegister.source, changed), 0)
                self.assertEqual(archive.history(document_id), history)
                self.assertEqual(archive.identity_history(observation_id), decisions)
                for row, page in zip(history, (first, changed)):
                    self.assertEqual(archive.evidence(row["sha256"]), page.raw)

    def test_unchanged_federal_register_replay_after_migration_is_idempotent(self):
        page, = FederalRegister(Mock(return_value=payload(RECORD))).pages(DAY, DAY)
        document = page.events[0]
        legacy_event = asdict(document)
        legacy_event.pop("source_document_identifier")
        legacy_event.pop("source_metadata")
        legacy_event["external_id"] = "{}/{}".format(DAY.isoformat(), RECORD["document_number"])
        legacy_payload = json.dumps(legacy_event, default=lambda value: value.isoformat(),
                                    ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        old = {"id": 8, "external_id": legacy_event["external_id"],
               "publication_date": DAY.isoformat(), "revisions": [{
                   "raw": page.raw, "payload": legacy_payload,
                   "record_hash": hashlib.sha256(json.dumps(document.original, ensure_ascii=False,
                       sort_keys=True, separators=(",", ":")).encode()).hexdigest()}]}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.sqlite3"
            create_legacy_archive(path, [old])
            with Archive(path) as archive:
                self.assertEqual(archive.record(FederalRegister.source, page), 0)
                self.assertEqual(len(archive.history(8)), 1)
                self.assertEqual(archive.connection.execute("SELECT count(*) FROM source_documents").fetchone()[0], 1)

    def test_empty_database_uses_current_schema_and_undated_documents_are_supported(self):
        with Archive(":memory:") as archive:
            self.assertEqual(archive.connection.execute("PRAGMA user_version").fetchone()[0], 2)
            tables = {row[0] for row in archive.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"source_documents", "source_revisions", "canonical_events",
                             "canonical_event_documents"}.issubset(tables))
            source = Source("future_source", "Future source", "https://example.test", "primary", "public")
            document = Event("doc-opaque-1", "Undated source record", "document", "needs_review",
                             None, "https://example.test/doc", {"opaque": "source metadata"})
            page = EvidencePage("https://example.test/feed", datetime(2024, 1, 3, tzinfo=timezone.utc),
                               b'{"evidence":1}', (document,))
            archive.record(source, page)
            row, = archive.list()
            self.assertIsNone(row["publication_date"])
            self.assertEqual(row["source_document_identifier"], "doc-opaque-1")
            self.assertEqual(row["document_metadata"], {"opaque": "source metadata"})

    def test_retrieval_timestamps_are_normalized_to_utc_and_date_filters_are_inclusive(self):
        source = Source("dated_source", "Dated", "https://example.test", "primary", "public")
        document = Event("boundary-doc", "Boundary record", "document", "needs_review", DAY,
                         "https://example.test/doc", {"publication_date": DAY.isoformat()})
        offset_time = datetime(2024, 1, 3, 7, 30, tzinfo=timezone(timedelta(hours=-5)))
        page = EvidencePage("https://example.test/feed", offset_time, b"normalized timestamp", (document,))
        with Archive(":memory:") as archive:
            archive.record(source, page)
            row, = archive.list(DAY, DAY)
            self.assertEqual(row["retrieved_at"], "2024-01-03T12:30:00+00:00")
            self.assertEqual(archive.list(date(2024, 1, 4), date(2024, 1, 4)), [])
            self.assertEqual(archive.list(date(2024, 1, 2), DAY)[0]["id"], row["id"])

    def test_v0_migration_preserves_document_ids_revisions_hashes_and_evidence(self):
        documents = [
            {"id": 41, "external_id": "2024-01-03/2023-28996", "publication_date": "2024-01-03",
             "revisions": [legacy_revision("2023-28996", "first", b"response-41-1"),
                           legacy_revision("2023-28996", "second", b"response-41-2")]},
            {"id": 52, "external_id": "2024-02-01/2023-28996", "publication_date": "2024-02-01",
             "revisions": [legacy_revision("2023-28996", "other historical record", b"response-52-1")]},
            {"id": 63, "external_id": "2024-02-02/2024-00003", "publication_date": "2024-02-02",
             "revisions": [legacy_revision("2024-00003", "unique record", b"response-63-1")]},
            {"id": 74, "external_id": "legacy-conflicting-id", "publication_date": "2024-03-01",
             "revisions": [legacy_revision("2024-00074", "old identifier", b"response-74-1"),
                           legacy_revision("2024-00075", "changed identifier", b"response-74-2")]},
        ]
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.sqlite3"
            create_legacy_archive(path, documents)
            original_payloads = {(doc["id"], i): rev["payload"] for doc in documents
                                 for i, rev in enumerate(doc["revisions"], 1)}
            original_hashes = {(doc["id"], i): rev["record_hash"] for doc in documents
                               for i, rev in enumerate(doc["revisions"], 1)}
            original_bodies = {hashlib.sha256(rev["raw"]).hexdigest(): rev["raw"]
                               for doc in documents for rev in doc["revisions"]}
            with Archive(path) as archive:
                self.assertEqual(archive.connection.execute("PRAGMA user_version").fetchone()[0], 2)
                self.assertEqual([row["id"] for row in archive.list()], [74, 63, 52, 41])
                self.assertEqual([tuple(row) for row in archive.connection.execute(
                    "SELECT source_document_id, revision FROM source_revisions ORDER BY 1, 2").fetchall()],
                    [(41, 1), (41, 2), (52, 1), (63, 1), (74, 1), (74, 2)])
                for document_id, revision in original_payloads:
                    row = archive.connection.execute(
                        "SELECT payload, record_sha256, retrieval_id FROM source_revisions "
                        "WHERE source_document_id=? AND revision=?", (document_id, revision)).fetchone()
                    self.assertEqual(row["payload"], original_payloads[(document_id, revision)])
                    self.assertEqual(row["record_sha256"], original_hashes[(document_id, revision)])
                    self.assertEqual(row["retrieval_id"], document_id * 100 + revision)
                for digest, raw in original_bodies.items():
                    self.assertEqual(archive.evidence(digest), raw)
                reviews = archive.migration_identity_reviews()
                self.assertEqual({(r["source_document_identifier"], r["source_document_id"]) for r in reviews},
                                 {("2023-28996", 41), ("2023-28996", 52),
                                  ("2024-00074", 74), ("2024-00075", 74)})
                unique, = archive.connection.execute(
                    "SELECT source_document_identifier FROM source_documents WHERE id=63").fetchone()
                self.assertEqual(unique, "2024-00003")
                document = Event("2023-28996", "Incoming", "Rule", "needs_review", DAY,
                                 "https://example.test", {"document_number": "2023-28996"},
                                 source_document_identifier="2023-28996")
                page = EvidencePage("https://example.test", datetime.now(timezone.utc),
                                    b"ambiguous", (document,))
                self.assertEqual(archive.record(FederalRegister.source, page), 0)
                observation, = archive.identity_observations()
                self.assertEqual(archive.connection.execute("SELECT count(*) FROM source_documents").fetchone()[0], 4)
                archive.resolve_source_identity("federal_register", "2023-28996", 41,
                                                "Reviewed source document metadata against the archived edition")
                self.assertEqual({(r["source_document_identifier"], r["source_document_id"])
                                  for r in archive.migration_identity_reviews()},
                                 {("2024-00074", 74), ("2024-00075", 74)})
                self.assertEqual(archive.record(FederalRegister.source, page), 0)
                archive.decide_identity(observation["id"], "existing", "Verified this observation", 41)
                self.assertEqual(archive.connection.execute("SELECT count(*) FROM source_documents").fetchone()[0], 4)
                self.assertEqual([row["revision"] for row in archive.history(41)], [1, 2, 3])
                self.assertEqual([row["revision"] for row in archive.history(52)], [1])
                self.assertEqual(archive.connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            # Reopening a v1 archive is idempotent and does not reclassify history.
            with Archive(path) as archive:
                self.assertEqual(archive.connection.execute("SELECT count(*) FROM source_revisions").fetchone()[0], 7)
                self.assertEqual(len(archive.migration_identity_reviews()), 2)

    def test_v0_migration_failure_rolls_back_schema_and_rows(self):
        document = {"id": 7, "external_id": "legacy-id", "publication_date": "2024-01-03",
                    "revisions": [{"raw": b"evidence", "payload": "{malformed",
                                  "record_hash": "preserved-hash"}]}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.sqlite3"
            create_legacy_archive(path, [document])
            with self.assertRaises(json.JSONDecodeError):
                Archive(path)
            db = sqlite3.connect(path)
            try:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 0)
                tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertIn("events", tables)
                self.assertIn("revisions", tables)
                self.assertNotIn("source_documents", tables)
                self.assertEqual(db.execute("SELECT id FROM events").fetchall(), [(7,)])
                self.assertEqual(db.execute("SELECT count(*) FROM revisions").fetchone()[0], 1)
            finally:
                db.close()

    def test_manual_canonical_event_links_multiple_documents_and_leaves_others_unlinked(self):
        with Archive(":memory:") as archive:
            source_a = Source("source_a", "A", "https://a.example", "primary", "public")
            source_b = Source("source_b", "B", "https://b.example", "primary", "public")
            source_c = Source("source_c", "C", "https://c.example", "primary", "public")
            ids = []
            for source, identifier in ((source_a, "a-1"), (source_b, "b-1"), (source_c, "c-1")):
                item = Event(identifier, identifier, "document", "needs_review", None,
                             "https://example.test/" + identifier, {"source": identifier})
                page = EvidencePage("https://example.test/feed", datetime.now(timezone.utc),
                                   identifier.encode(), (item,))
                archive.record(source, page)
                ids.append(archive.list()[0]["id"])
            canonical_id = archive.create_canonical_event("One policy event", "Reviewed relationship",
                                                           {"reviewed": True})
            archive.link_document(canonical_id, ids[0], "announces")
            archive.link_document(canonical_id, ids[1], "official_text")
            self.assertEqual([link["source_document_id"] for link in
                              archive.canonical_event_documents(canonical_id)], ids[:2])
            self.assertEqual(archive.canonical_event_documents(canonical_id + 1), [])

    def test_locked_writer_can_retry_without_partial_write(self):
        adapter = FederalRegister(Mock(return_value=payload(RECORD)))
        page, = adapter.pages(DAY, DAY)
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "archive.sqlite3"
            with Archive(db) as first, Archive(db) as second:
                second.connection.execute("PRAGMA busy_timeout=0")
                first.connection.execute("BEGIN IMMEDIATE")
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    second.record(adapter.source, page)
                first.connection.rollback()
                self.assertEqual(second.record(adapter.source, page), 1)
                self.assertEqual(first.record(adapter.source, page), 0)
                self.assertEqual(len(first.history(first.list()[0]["id"])), 1)
