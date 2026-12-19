"""SQLite storage for source documents, immutable revisions, and event links."""
from dataclasses import asdict
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

from .models import CanonicalEvent
from .lifecycle import Lifecycle, SCHEMA as LIFECYCLE_SCHEMA
from .analysis import Analysis, SCHEMA as ANALYSIS_SCHEMA


SCHEMA_VERSION = 3
SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    key TEXT PRIMARY KEY,
    metadata TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bodies (
    sha256 TEXT PRIMARY KEY,
    content BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS retrievals (
    id INTEGER PRIMARY KEY,
    source_key TEXT NOT NULL REFERENCES sources(key),
    source_metadata TEXT NOT NULL,
    request_url TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    sha256 TEXT NOT NULL REFERENCES bodies(sha256)
);
CREATE TABLE IF NOT EXISTS source_documents (
    id INTEGER PRIMARY KEY,
    source_key TEXT NOT NULL REFERENCES sources(key),
    source_document_identifier TEXT,
    external_id TEXT NOT NULL,
    publication_date TEXT,
    source_metadata TEXT NOT NULL,
    UNIQUE (source_key, external_id),
    UNIQUE (source_key, source_document_identifier)
);
CREATE INDEX IF NOT EXISTS source_documents_publication
    ON source_documents(publication_date, id);
CREATE TABLE IF NOT EXISTS source_revisions (
    source_document_id INTEGER NOT NULL REFERENCES source_documents(id),
    revision INTEGER NOT NULL,
    retrieval_id INTEGER NOT NULL REFERENCES retrievals(id),
    ingested_at TEXT NOT NULL,
    record_sha256 TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (source_document_id, revision)
);
CREATE TABLE IF NOT EXISTS identity_review_candidates (
    source_key TEXT NOT NULL REFERENCES sources(key),
    source_document_identifier TEXT NOT NULL,
    source_document_id INTEGER NOT NULL REFERENCES source_documents(id),
    reason TEXT NOT NULL,
    PRIMARY KEY (source_key, source_document_identifier, source_document_id)
);
CREATE TABLE IF NOT EXISTS source_identity_resolutions (
    source_key TEXT NOT NULL,
    source_document_identifier TEXT NOT NULL,
    source_document_id INTEGER NOT NULL REFERENCES source_documents(id),
    rationale TEXT NOT NULL,
    resolved_at TEXT NOT NULL,
    PRIMARY KEY (source_key, source_document_identifier),
    FOREIGN KEY (source_key, source_document_identifier, source_document_id)
        REFERENCES identity_review_candidates(source_key, source_document_identifier, source_document_id)
);
CREATE TABLE IF NOT EXISTS identity_observations (
    id INTEGER PRIMARY KEY,
    source_key TEXT NOT NULL REFERENCES sources(key),
    identifier TEXT NOT NULL,
    payload TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    record_sha256 TEXT NOT NULL,
    retrieval_id INTEGER NOT NULL REFERENCES retrievals(id),
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    reason TEXT NOT NULL,
    UNIQUE (source_key, fingerprint)
);
CREATE TABLE IF NOT EXISTS identity_decisions (
    id INTEGER PRIMARY KEY,
    observation_id INTEGER NOT NULL REFERENCES identity_observations(id),
    outcome TEXT NOT NULL CHECK(outcome IN ('existing', 'distinct', 'unresolved')),
    document_id INTEGER REFERENCES source_documents(id),
    rationale TEXT NOT NULL,
    decided_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS identity_decisions_observation ON identity_decisions(observation_id, id);
CREATE INDEX IF NOT EXISTS identity_observations_identifier ON identity_observations(source_key, identifier);
CREATE TABLE IF NOT EXISTS canonical_events (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    metadata TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS canonical_event_documents (
    canonical_event_id INTEGER NOT NULL REFERENCES canonical_events(id),
    source_document_id INTEGER NOT NULL REFERENCES source_documents(id),
    relationship TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (canonical_event_id, source_document_id, relationship)
);
"""


class AmbiguousSourceIdentity(ValueError):
    """Raised when source metadata cannot identify one existing document safely."""


def _json(value):
    return json.dumps(value, default=lambda item: item.isoformat(),
                      ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _matches_pre_migration_payload(previous_payload, previous_hash, document, payload, record_hash):
    """Recognize an identical v0 observation without rewriting its stored payload."""
    if previous_payload == payload and previous_hash == record_hash:
        return True
    try:
        old = json.loads(previous_payload)
        current = json.loads(payload)
    except (TypeError, ValueError):
        return False
    if "source_document_identifier" in old or "source_metadata" in old:
        return False
    current.pop("source_document_identifier", None)
    current.pop("source_metadata", None)
    source_identifier = document.source_document_identifier
    old_date = old.get("publication_date")
    if (source_identifier and old.get("external_id") == "{}/{}".format(old_date, source_identifier)
            and (old.get("original") or {}).get("document_number") == source_identifier):
        current["external_id"] = old["external_id"]
    return old == current and previous_hash == record_hash


def _migrate_v0(connection):
    """Atomically migrate the original events/revisions schema to v1."""
    connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""CREATE TABLE source_documents_new (
            id INTEGER PRIMARY KEY,
            source_key TEXT NOT NULL REFERENCES sources(key),
            source_document_identifier TEXT,
            external_id TEXT NOT NULL,
            publication_date TEXT,
            source_metadata TEXT NOT NULL,
            UNIQUE (source_key, external_id),
            UNIQUE (source_key, source_document_identifier)
        )""")
        connection.execute("""CREATE TABLE source_revisions_new (
            source_document_id INTEGER NOT NULL REFERENCES source_documents(id),
            revision INTEGER NOT NULL,
            retrieval_id INTEGER NOT NULL REFERENCES retrievals(id),
            ingested_at TEXT NOT NULL,
            record_sha256 TEXT NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY (source_document_id, revision)
        )""")

        old_documents = list(connection.execute(
            "SELECT id, source_key, external_id, publication_date FROM events ORDER BY id"))
        revision_rows = list(connection.execute(
            "SELECT event_id, revision, retrieval_id, ingested_at, record_sha256, payload "
            "FROM revisions ORDER BY event_id, revision"))
        by_document = {row["id"]: [] for row in old_documents}
        for row in revision_rows:
            by_document[row["event_id"]].append(row)

        identifiers_by_document = {}
        documents_by_identifier = {}
        metadata_by_document = {}
        for document in old_documents:
            identifiers = set()
            latest_metadata = {}
            for revision in by_document[document["id"]]:
                payload = json.loads(revision["payload"])
                original = payload.get("original") or {}
                identifier = (payload.get("source_document_identifier")
                              or original.get("document_number")
                              or payload.get("external_id"))
                if identifier:
                    identifiers.add(str(identifier))
                latest_metadata = payload.get("source_metadata") or original
            identifiers_by_document[document["id"]] = identifiers
            metadata_by_document[document["id"]] = latest_metadata
            for identifier in identifiers:
                documents_by_identifier.setdefault((document["source_key"], identifier), set()).add(document["id"])

        candidates = []
        for document in old_documents:
            identifiers = identifiers_by_document[document["id"]]
            stable_identifier = next(iter(identifiers)) if len(identifiers) == 1 else None
            for identifier in identifiers:
                candidate_reasons = []
                if len(identifiers) > 1:
                    candidate_reasons.append("historical revisions contain conflicting source identifiers")
                if len(documents_by_identifier[(document["source_key"], identifier)]) > 1:
                    candidate_reasons.append("source identifier occurs on multiple historical document IDs")
                if candidate_reasons:
                    candidates.append((document["source_key"], identifier, document["id"],
                                       "; ".join(candidate_reasons)))
            if len(identifiers) > 1 or any(
                    len(documents_by_identifier[(document["source_key"], identifier)]) > 1
                    for identifier in identifiers):
                stable_identifier = None
            connection.execute(
                "INSERT INTO source_documents_new "
                "(id, source_key, source_document_identifier, external_id, publication_date, source_metadata) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (document["id"], document["source_key"], stable_identifier, document["external_id"],
                 document["publication_date"], _json(metadata_by_document[document["id"]])),
            )

        for row in revision_rows:
            connection.execute(
                "INSERT INTO source_revisions_new "
                "(source_document_id, revision, retrieval_id, ingested_at, record_sha256, payload) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (row["event_id"], row["revision"], row["retrieval_id"], row["ingested_at"],
                 row["record_sha256"], row["payload"]),
            )

        connection.execute("DROP TABLE revisions")
        connection.execute("DROP TABLE events")
        connection.execute("ALTER TABLE source_documents_new RENAME TO source_documents")
        connection.execute("ALTER TABLE source_revisions_new RENAME TO source_revisions")
        connection.execute("CREATE INDEX source_documents_publication ON source_documents(publication_date, id)")
        connection.execute("CREATE TABLE identity_review_candidates (source_key TEXT NOT NULL REFERENCES sources(key), "
                           "source_document_identifier TEXT NOT NULL, source_document_id INTEGER NOT NULL "
                           "REFERENCES source_documents(id), reason TEXT NOT NULL, "
                           "PRIMARY KEY (source_key, source_document_identifier, source_document_id))")
        connection.execute("CREATE TABLE source_identity_resolutions (source_key TEXT NOT NULL, "
                           "source_document_identifier TEXT NOT NULL, source_document_id INTEGER NOT NULL "
                           "REFERENCES source_documents(id), rationale TEXT NOT NULL, resolved_at TEXT NOT NULL, "
                           "PRIMARY KEY (source_key, source_document_identifier), "
                           "FOREIGN KEY (source_key, source_document_identifier, source_document_id) "
                           "REFERENCES identity_review_candidates(source_key, source_document_identifier, "
                           "source_document_id))")
        for candidate in candidates:
            connection.execute(
                "INSERT INTO identity_review_candidates "
                "(source_key, source_document_identifier, source_document_id, reason) VALUES (?, ?, ?, ?)",
                candidate,
            )
        # Create v1's event/link structures without executescript's implicit commit.
        connection.execute("CREATE TABLE canonical_events (id INTEGER PRIMARY KEY, title TEXT NOT NULL, "
                           "description TEXT, metadata TEXT NOT NULL, created_at TEXT NOT NULL)")
        connection.execute("CREATE TABLE canonical_event_documents (canonical_event_id INTEGER NOT NULL "
                           "REFERENCES canonical_events(id), source_document_id INTEGER NOT NULL "
                           "REFERENCES source_documents(id), relationship TEXT NOT NULL, created_at TEXT NOT NULL, "
                           "PRIMARY KEY (canonical_event_id, source_document_id, relationship))")
        violations = list(connection.execute("PRAGMA foreign_key_check"))
        if violations:
            raise sqlite3.IntegrityError("Foreign-key validation failed during archive migration: {!r}"
                                         .format([tuple(row) for row in violations]))
        if connection.execute("SELECT count(*) FROM source_documents").fetchone()[0] != len(old_documents):
            raise sqlite3.IntegrityError("Source-document row count changed during archive migration")
        if connection.execute("SELECT count(*) FROM source_revisions").fetchone()[0] != len(revision_rows):
            raise sqlite3.IntegrityError("Revision row count changed during archive migration")
        connection.execute("PRAGMA user_version = 1")
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.execute("PRAGMA foreign_keys = ON")


def _migrate_lifecycle(connection):
    try:
        connection.executescript("BEGIN IMMEDIATE;\n" + SCHEMA + LIFECYCLE_SCHEMA
                                 + "\nPRAGMA user_version = 2;\nCOMMIT;")
    except BaseException:
        connection.rollback()
        raise


def _migrate_analysis(connection):
    try:
        connection.executescript("BEGIN IMMEDIATE;\n" + ANALYSIS_SCHEMA
                                 + "\nPRAGMA user_version = 3;\nCOMMIT;")
    except BaseException:
        connection.rollback()
        raise


class Archive(Lifecycle, Analysis):
    def __init__(self, path="data/intelligence.sqlite3", *, postgres_dsn=None, initialize=True):
        if postgres_dsn is not None:
            from .postgres import Postgres
            self.connection = Postgres(postgres_dsn)
            try:
                if initialize:
                    self.connection.initialize(SCHEMA + LIFECYCLE_SCHEMA + ANALYSIS_SCHEMA, SCHEMA_VERSION)
                else:
                    self.connection.check_version(SCHEMA_VERSION)
            except BaseException:
                self.connection.close()
                raise
            return
        location = path if initialize else Path(path).resolve().as_uri() + "?mode=rw"
        self.connection = sqlite3.connect(location, timeout=5, uri=not initialize)
        self.connection.row_factory = sqlite3.Row
        try:
            self.connection.execute("PRAGMA foreign_keys = ON")
            version = self.connection.execute("PRAGMA user_version").fetchone()[0]
            if not initialize:
                if version != SCHEMA_VERSION:
                    raise sqlite3.OperationalError("Initialize or migrate the archive with the CLI")
                return
            tables = {row[0] for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if version == 0 and "events" in tables:
                _migrate_v0(self.connection)
            elif version not in (1, 2, SCHEMA_VERSION) and not (version == 0 and not tables):
                raise ValueError("Unsupported intelligence archive schema version: {}".format(version))
            if version < 2:
                _migrate_lifecycle(self.connection)
            if version < 3:
                _migrate_analysis(self.connection)
        except Exception:
            self.connection.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.connection.close()

    def record(self, source, page):
        """Atomically store a page; source identity and revision history are stable."""
        db = self.connection
        revision_count = 0
        corrections = []
        metadata = _json(asdict(source))
        digest = hashlib.sha256(page.raw).hexdigest()
        if page.retrieved_at.utcoffset() is None:
            raise ValueError("Retrieval time must have a timezone")
        now = datetime.now(timezone.utc).isoformat()
        with db:
            db.execute("INSERT INTO sources VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET metadata=excluded.metadata",
                       (source.key, metadata))
            db.execute("INSERT OR IGNORE INTO bodies VALUES (?, ?)", (digest, page.raw))
            retrieval_id = db.execute(
                """INSERT INTO retrievals (source_key, source_metadata, request_url, retrieved_at, sha256)
                   VALUES (?, ?, ?, ?, ?)""",
                (source.key, metadata, page.request_url,
                 page.retrieved_at.astimezone(timezone.utc).isoformat(), digest),
            ).lastrowid
            for document in page.events:
                identifier = document.source_document_identifier or document.external_id
                if not isinstance(identifier, str) or not identifier.strip():
                    raise ValueError("Source documents require a non-empty stable source identifier")
                identifier = identifier.strip()
                external_match = db.execute(
                    "SELECT id, source_document_identifier FROM source_documents "
                    "WHERE source_key=? AND external_id=?", (source.key, document.external_id),
                ).fetchone()
                identifier_match = db.execute(
                    "SELECT id, external_id FROM source_documents "
                    "WHERE source_key=? AND source_document_identifier=?", (source.key, identifier),
                ).fetchone()
                reason = None
                if external_match and identifier_match and external_match["id"] != identifier_match["id"]:
                    reason = "External ID and source identifier refer to different documents"
                if (external_match and external_match["source_document_identifier"] is not None
                        and external_match["source_document_identifier"] != identifier):
                    reason = reason or "External ID conflicts with the existing source identifier"
                candidate = db.execute(
                    "SELECT source_document_id FROM identity_review_candidates "
                    "WHERE source_key=? AND source_document_identifier=? LIMIT 1",
                    (source.key, identifier),
                ).fetchone()
                if candidate or (external_match and external_match["source_document_identifier"] is None):
                    reason = reason or "Historical identity requires observation review"
                match = external_match or identifier_match
                row = db.execute("SELECT * FROM source_documents WHERE id=?", (match["id"],)).fetchone() if match else None
                if row:
                    if source.key == "federal_register":
                        old = json.loads(row["source_metadata"])
                        fields = ("document_number", "publication_date", "html_url", "pdf_url",
                                  "title", "type", "agencies", "action", "correction_of")
                        if (row["external_id"] not in (document.external_id, f'{old.get("publication_date")}/{identifier}')
                                or any(old.get(field) != document.original.get(field) for field in fields)):
                            reason = reason or "Federal Register identity metadata changed"
                    elif row["external_id"] != document.external_id:
                        reason = reason or "Stable identifier matches but external ID changed"
                shared = db.execute(
                    """SELECT 1 FROM identity_observations o JOIN identity_decisions d ON d.observation_id=o.id
                       WHERE o.source_key=? AND o.identifier=? AND d.outcome='distinct' LIMIT 1""",
                    (source.key, identifier),
                ).fetchone()
                if shared:
                    reason = reason or "Identifier is shared with a confirmed distinct document"
                payload = _json(asdict(document))
                record_hash = hashlib.sha256(_json(document.original).encode("utf-8")).hexdigest()
                fingerprint = hashlib.sha256(payload.encode("utf-8")).hexdigest()
                seen = page.retrieved_at.astimezone(timezone.utc).isoformat()
                if db.execute(
                    """UPDATE identity_observations SET last_seen=max(last_seen, ?)
                       WHERE source_key=? AND fingerprint=?""", (seen, source.key, fingerprint),
                ).rowcount:
                    continue
                if reason:
                    db.execute(
                        """INSERT INTO identity_observations
                           (source_key, identifier, payload, fingerprint, record_sha256, retrieval_id,
                            first_seen, last_seen, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (source.key, identifier, payload, fingerprint, record_hash, retrieval_id,
                         seen, seen, reason),
                    )
                    continue
                pub_date = document.publication_date.isoformat() if document.publication_date else None
                source_metadata = document.source_metadata or document.original
                if row is None:
                    cursor = db.execute(
                        "INSERT INTO source_documents "
                        "(source_key, source_document_identifier, external_id, publication_date, source_metadata) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (source.key, identifier, document.external_id, pub_date, _json(source_metadata)),
                    )
                    document_id = cursor.lastrowid
                else:
                    document_id = row["id"]
                    # Publication dates are mutable source metadata. Keep the
                    # last known non-null value when a later source omits it.
                    updated_date = pub_date if pub_date is not None else row["publication_date"]
                    db.execute("UPDATE source_documents SET publication_date=?, source_metadata=? WHERE id=?",
                               (updated_date, _json(source_metadata), document_id))
                previous = db.execute(
                    "SELECT revision, payload, record_sha256 FROM source_revisions "
                    "WHERE source_document_id=? ORDER BY revision DESC LIMIT 1", (document_id,),
                ).fetchone()
                if previous and _matches_pre_migration_payload(
                        previous["payload"], previous["record_sha256"], document, payload, record_hash):
                    if document.original.get("correction_of"):
                        corrections.append((document.original, document_id, previous["revision"]))
                    continue
                revision = previous["revision"] + 1 if previous else 1
                db.execute("INSERT INTO source_revisions VALUES (?, ?, ?, ?, ?, ?)",
                           (document_id, revision, retrieval_id, now, record_hash, payload))
                if document.original.get("correction_of"):
                    corrections.append((document.original, document_id, revision))
                revision_count += 1
            # A later record in this page can reveal an ambiguous correction target.
            for original, document_id, revision in corrections:
                self._suggest_correction(source.key, original, document_id, revision)
        return revision_count

    def identity_observations(self, observation_id=None):
        """List pending observations or inspect an observation by ID."""
        condition = ("(d.outcome IS NULL OR d.outcome='unresolved')" if observation_id is None else "o.id=?")
        rows = self.connection.execute(
            """SELECT o.*, t.sha256 AS response_sha256, t.source_metadata AS source,
                      coalesce(d.outcome, 'unresolved') AS status, d.rationale, d.document_id
               FROM identity_observations o JOIN retrievals t ON t.id=o.retrieval_id
               LEFT JOIN identity_decisions d ON d.id=(
                   SELECT max(id) FROM identity_decisions WHERE observation_id=o.id)
               WHERE """ + condition + " ORDER BY o.id",
            () if observation_id is None else (observation_id,),
        )
        result = [dict(row) for row in rows]
        for item in result:
            item["payload"] = json.loads(item["payload"])
            item["source"] = json.loads(item["source"])
        return result

    def identity_history(self, observation_id):
        return [dict(row) for row in self.connection.execute(
            "SELECT * FROM identity_decisions WHERE observation_id=? ORDER BY id", (observation_id,))]

    def decide_identity(self, observation_id, outcome, rationale, document_id=None):
        """Record a local operator decision and any resulting revision atomically."""
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError("Identity decision requires a nonempty rationale")
        if outcome not in ("existing", "distinct", "unresolved") or (
                (outcome == "existing") != (document_id is not None)):
            raise ValueError("Specify a target document only for an existing-document decision")
        db = self.connection
        now = datetime.now(timezone.utc).isoformat()
        with db:
            db.execute("BEGIN IMMEDIATE")
            rows = self.identity_observations(observation_id)
            if not rows or rows[0]["status"] != "unresolved":
                raise ValueError("Identity observation is missing or already confirmed")
            observation = rows[0]
            item = observation["payload"]
            metadata = _json(item.get("source_metadata") or item["original"])
            published = item["publication_date"]
            if outcome == "existing":
                updated = db.execute(
                    """UPDATE source_documents SET publication_date=coalesce(?, publication_date),
                       source_metadata=? WHERE id=? AND source_key=?""",
                    (published, metadata, document_id, observation["source_key"]),
                )
                if updated.rowcount != 1:
                    raise ValueError("Target must be an existing document from the same source")
            elif outcome == "distinct":
                document_id = db.execute(
                    """INSERT INTO source_documents (source_key, external_id, publication_date, source_metadata)
                       VALUES (?, ?, ?, ?)""",
                    (observation["source_key"], f"review:{observation_id}", published, metadata),
                ).lastrowid
            if document_id is not None:
                revision = db.execute(
                    "SELECT coalesce(max(revision), 0)+1 FROM source_revisions WHERE source_document_id=?",
                    (document_id,),
                ).fetchone()[0]
                db.execute("INSERT INTO source_revisions VALUES (?, ?, ?, ?, ?, ?)",
                           (document_id, revision, observation["retrieval_id"], now,
                            observation["record_sha256"], _json(item)))
                self._suggest_correction(observation["source_key"], item["original"], document_id, revision)
            db.execute(
                """INSERT INTO identity_decisions
                   (observation_id, outcome, document_id, rationale, decided_at) VALUES (?, ?, ?, ?, ?)""",
                (observation_id, outcome, document_id, rationale.strip(), now),
            )
        return document_id

    def ingest(self, adapter, start, end):
        pages = revisions = 0
        for page in adapter.pages(start, end):
            revisions += self.record(adapter.source, page)
            pages += 1
        return {"pages": pages, "new_revisions": revisions}

    @staticmethod
    def _decode(row):
        result = dict(row)
        result["event"] = json.loads(result.pop("payload"))
        result["source"] = json.loads(result.pop("source_metadata"))
        if "document_metadata" in result:
            result["document_metadata"] = json.loads(result.pop("document_metadata"))
        return result

    def list(self, start=date.min, end=date.max, limit=50, *, offset=0, source="", text=""):
        if start > end or not 1 <= limit <= 1000 or offset < 0:
            raise ValueError("Specify an ordered date range and a limit between 1 and 1000")
        include_undated = start == date.min and end == date.max
        date_clause = "(d.publication_date BETWEEN ? AND ? OR d.publication_date IS NULL)" if include_undated \
            else "d.publication_date BETWEEN ? AND ?"
        filters = []
        parameters = [start.isoformat(), end.isoformat()]
        if source:
            filters.append("d.source_key=?")
            parameters.append(source)
        if text:
            filters.append("LOWER(r.payload) LIKE ? ESCAPE '!'")
            parameters.append("%" + text.lower().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%")
        where = " AND ".join([date_clause, *filters])
        rows = self.connection.execute(
            """SELECT d.id, d.source_key, d.source_document_identifier, d.external_id,
                      d.publication_date, d.source_metadata AS document_metadata,
                      r.revision, r.payload, r.ingested_at, r.record_sha256,
                      t.request_url, t.retrieved_at, t.sha256, t.source_metadata
               FROM source_documents d JOIN source_revisions r ON r.source_document_id=d.id
               JOIN retrievals t ON t.id=r.retrieval_id
               WHERE {} AND r.revision=(SELECT MAX(revision) FROM source_revisions """.format(where) +
            "WHERE source_document_id=d.id) ORDER BY d.publication_date IS NULL, d.publication_date DESC, d.id DESC LIMIT ? OFFSET ?",
            (*parameters, limit, offset),
        )
        return [self._decode(row) for row in rows]

    def history(self, source_document_id):
        rows = self.connection.execute(
            """SELECT r.source_document_id AS id, d.source_key, d.source_document_identifier,
                      d.external_id, d.publication_date, d.source_metadata AS document_metadata,
                      r.revision, r.payload, r.ingested_at, r.record_sha256,
                      t.request_url, t.retrieved_at, t.sha256, t.source_metadata
               FROM source_revisions r JOIN source_documents d ON d.id=r.source_document_id
               JOIN retrievals t ON t.id=r.retrieval_id
               WHERE r.source_document_id=? ORDER BY r.revision""", (source_document_id,),
        )
        return [self._decode(row) for row in rows]

    def migration_identity_reviews(self):
        """Return unresolved migrated identifiers and their preserved document IDs."""
        rows = self.connection.execute(
            "SELECT c.source_key, c.source_document_identifier, c.source_document_id, c.reason "
            "FROM identity_review_candidates c LEFT JOIN source_identity_resolutions r "
            "ON r.source_key=c.source_key AND r.source_document_identifier=c.source_document_identifier "
            "WHERE r.source_document_id IS NULL "
            "ORDER BY c.source_key, c.source_document_identifier, c.source_document_id")
        return [dict(row) for row in rows]

    def resolve_source_identity(self, source_key, identifier, source_document_id, rationale):
        """Record an explicit reviewed routing decision without merging historical documents."""
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError("Identity resolution requires a non-empty rationale")
        with self.connection:
            self.connection.execute(
                "INSERT INTO source_identity_resolutions "
                "(source_key, source_document_identifier, source_document_id, rationale, resolved_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(source_key, source_document_identifier) DO UPDATE SET "
                "source_document_id=excluded.source_document_id, rationale=excluded.rationale, "
                "resolved_at=excluded.resolved_at",
                (source_key, identifier, source_document_id, rationale.strip(),
                 datetime.now(timezone.utc).isoformat()),
            )

    def create_canonical_event(self, title, description=None, metadata=None):
        """Create an unlinked canonical event; no automatic clustering is performed."""
        if isinstance(title, CanonicalEvent):
            title, description, metadata = title.title, title.description, title.metadata
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Canonical event title must be non-empty")
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO canonical_events (title, description, metadata, created_at) VALUES (?, ?, ?, ?)",
                (title.strip(), description, _json(metadata or {}), datetime.now(timezone.utc).isoformat()),
            )
        return cursor.lastrowid

    def link_document(self, canonical_event_id, source_document_id, relationship="describes"):
        """Explicitly associate a source document with a canonical event."""
        if not isinstance(relationship, str) or not relationship.strip():
            raise ValueError("Relationship must be a non-empty string")
        with self.connection:
            self.connection.execute(
                "INSERT OR IGNORE INTO canonical_event_documents "
                "(canonical_event_id, source_document_id, relationship, created_at) VALUES (?, ?, ?, ?)",
                (canonical_event_id, source_document_id, relationship.strip(), datetime.now(timezone.utc).isoformat()),
            )

    def canonical_event_documents(self, canonical_event_id):
        rows = self.connection.execute(
            "SELECT source_document_id, relationship, created_at FROM canonical_event_documents "
            "WHERE canonical_event_id=? ORDER BY source_document_id, relationship", (canonical_event_id,))
        return [dict(row) for row in rows]

    def evidence(self, sha256):
        row = self.connection.execute("SELECT content FROM bodies WHERE sha256=?", (sha256,)).fetchone()
        return row["content"] if row else None
