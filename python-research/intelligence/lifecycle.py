"""Policy matters, evidence-backed relationships, and revision timelines."""
from datetime import datetime, timezone
import json


SCHEMA = """
CREATE TABLE policy_matters (
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, description TEXT, category TEXT,
    organizations TEXT NOT NULL, jurisdiction TEXT, status TEXT,
    provenance TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE matter_documents (
    matter_id INTEGER NOT NULL REFERENCES policy_matters(id),
    member_id INTEGER NOT NULL REFERENCES source_documents(id),
    rationale TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY(matter_id, member_id)
);
CREATE TABLE matter_events (
    matter_id INTEGER NOT NULL REFERENCES policy_matters(id),
    member_id INTEGER NOT NULL REFERENCES canonical_events(id),
    rationale TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY(matter_id, member_id)
);
CREATE TABLE policy_relationships (
    id INTEGER PRIMARY KEY,
    source_document_id INTEGER NOT NULL REFERENCES source_documents(id),
    target_document_id INTEGER NOT NULL REFERENCES source_documents(id),
    kind TEXT NOT NULL, origin TEXT NOT NULL, evidence TEXT NOT NULL,
    evidence_revision INTEGER, created_at TEXT NOT NULL,
    FOREIGN KEY(source_document_id, evidence_revision)
        REFERENCES source_revisions(source_document_id, revision),
    CHECK(source_document_id <> target_document_id),
    UNIQUE(source_document_id, target_document_id, kind)
);
CREATE TABLE relationship_reviews (
    id INTEGER PRIMARY KEY, relationship_id INTEGER NOT NULL REFERENCES policy_relationships(id),
    outcome TEXT NOT NULL CHECK(outcome IN ('confirmed', 'rejected')),
    rationale TEXT NOT NULL, reviewer TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX relationship_review_history ON relationship_reviews(relationship_id, id);
"""

KINDS = ("proposed_version_of", "final_version_of", "amends", "corrects", "withdraws",
         "delays_effective_date_of", "supersedes", "implements", "related_to")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _required(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("A nonempty title, evidence, reviewer or rationale is required")
    return value.strip()


class Lifecycle:
    """Archive operations for policy research."""

    def save_matter(self, title, *, matter_id=None, description=None, category=None,
                    organizations=(), jurisdiction=None, status=None, provenance=None):
        fields = (_required(title), description, category, json.dumps(list(organizations)),
                  jurisdiction, status, json.dumps(provenance or {}, allow_nan=False))
        with self.connection as db:
            now = _now()
            if matter_id is None:
                return db.execute("INSERT INTO policy_matters VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                  (*fields, now, now)).lastrowid
            updated = db.execute(
                """UPDATE policy_matters SET title=?, description=?, category=?, organizations=?,
                   jurisdiction=?, status=?, provenance=?, updated_at=? WHERE id=?""",
                (*fields, now, matter_id))
            if not updated.rowcount:
                raise ValueError("Policy matter not found")
        return matter_id

    def matters(self, matter_id=None):
        rows = self.connection.execute(
            "SELECT * FROM policy_matters WHERE (? IS NULL OR id=?) ORDER BY id", (matter_id, matter_id))
        result = [dict(row) for row in rows]
        for row in result:
            for key in ("organizations", "provenance"):
                row[key] = json.loads(row[key])
        return result

    def associate_matter(self, matter_id, member_id, rationale, *, event=False):
        table = "matter_events" if event else "matter_documents"
        with self.connection as db:
            db.execute(f"INSERT INTO {table} VALUES (?, ?, ?, ?)",
                       (matter_id, member_id, _required(rationale), _now()))

    def add_relationship(self, source_id, target_id, kind, evidence):
        """Record a manual suggestion. Review is a separate operation."""
        with self.connection:
            return self._add_relationship(source_id, target_id, kind, evidence, "manual", None)

    def _add_relationship(self, source_id, target_id, kind, evidence, origin, revision):
        if kind not in KINDS:
            raise ValueError("Unknown relationship type")
        if kind == "related_to" and origin == "manual":
            source_id, target_id = sorted((source_id, target_id))
        return self.connection.execute(
            """INSERT INTO policy_relationships VALUES (NULL, ?, ?, ?, ?, ?, ?, ?)""",
            (source_id, target_id, kind, origin, _required(evidence), revision, _now())).lastrowid

    def relationships(self, relationship_id=None):
        rows = self.connection.execute(
            """SELECT r.*, coalesce(d.outcome, 'suggested') AS status,
                      t.sha256 AS response_sha256, t.request_url, t.retrieved_at
               FROM policy_relationships r LEFT JOIN relationship_reviews d ON d.id=(
                 SELECT max(id) FROM relationship_reviews WHERE relationship_id=r.id)
               LEFT JOIN source_revisions s ON s.source_document_id=r.source_document_id
                 AND s.revision=r.evidence_revision
               LEFT JOIN retrievals t ON t.id=s.retrieval_id
               WHERE (? IS NULL OR r.id=?) ORDER BY r.id""", (relationship_id, relationship_id))
        return [dict(row) for row in rows]

    def _suggest_correction(self, source_key, original, source_id, revision):
        if source_key != "federal_register":
            return
        reference = original.get("correction_of")
        if isinstance(reference, dict):
            reference = reference.get("document_number")
        if not isinstance(reference, str) or not reference.strip():
            return
        db = self.connection
        target = db.execute(
            """SELECT d.id FROM source_documents d
               WHERE d.source_key=? AND d.source_document_identifier=?
               AND NOT EXISTS (SELECT 1 FROM identity_review_candidates c
                               WHERE c.source_key=d.source_key AND c.source_document_identifier=?)
               AND NOT EXISTS (SELECT 1 FROM identity_observations o
                               WHERE o.source_key=d.source_key AND o.identifier=?)""",
            (source_key, reference, reference, reference)).fetchone()
        if not target or target[0] == source_id:
            return
        if db.execute(
            """SELECT 1 FROM policy_relationships WHERE source_document_id=?
               AND target_document_id=? AND kind='corrects'""", (source_id, target[0])
        ).fetchone():
            return
        self._add_relationship(source_id, target[0], "corrects",
                               f"Federal Register correction_of references {reference}",
                               "source_metadata", revision)

    def review_relationship(self, relationship_id, outcome, rationale, reviewer):
        if outcome not in ("confirmed", "rejected"):
            raise ValueError("Review must confirm or reject the relationship")
        with self.connection as db:
            return db.execute("INSERT INTO relationship_reviews VALUES (NULL, ?, ?, ?, ?, ?)",
                              (relationship_id, outcome, _required(rationale),
                               _required(reviewer), _now())).lastrowid

    def relationship_history(self, relationship_id):
        return [dict(row) for row in self.connection.execute(
            "SELECT * FROM relationship_reviews WHERE relationship_id=? ORDER BY id", (relationship_id,))]

    def timeline(self, matter_id):
        matters = self.matters(matter_id)
        if not matters:
            raise ValueError("Policy matter not found")
        db = self.connection
        events = [dict(row) for row in db.execute(
            """SELECT e.*, m.rationale FROM matter_events m JOIN canonical_events e ON e.id=m.member_id
               WHERE m.matter_id=? ORDER BY e.id""", (matter_id,))]
        for event in events:
            event["metadata"] = json.loads(event["metadata"])
        members = db.execute(
            """SELECT member_id FROM matter_documents WHERE matter_id=?
               UNION SELECT l.source_document_id FROM matter_events m
               JOIN canonical_event_documents l ON l.canonical_event_id=m.member_id
               WHERE m.matter_id=?""", (matter_id, matter_id))
        ids = {row[0] for row in members}
        entries = [row for doc_id in ids for row in self.history(doc_id)]
        links = [r for r in self.relationships()
                 if r["source_document_id"] in ids or r["target_document_id"] in ids]
        relationship_ids = {doc_id: [] for doc_id in ids}
        for link in links:
            for endpoint in ("source_document_id", "target_document_id"):
                if link[endpoint] in ids:
                    relationship_ids[link[endpoint]].append(link["id"])
        for row in entries:
            observation = row["event"]
            row["publication_date"] = observation.get("publication_date")
            row["effective_date"] = observation.get("effective_date")
            row["policy_status"] = observation.get("policy_status")
            row["relationship_ids"] = relationship_ids[row["id"]]
        entries.sort(key=lambda row: (row["publication_date"] is None, row["publication_date"] or "",
                                      row["retrieved_at"], row["id"], row["revision"]))
        documents = [dict(row) for row in db.execute(
            "SELECT member_id AS document_id, rationale, created_at FROM matter_documents "
            "WHERE matter_id=? ORDER BY member_id", (matter_id,))]
        return {"matter": matters[0], "documents": documents, "canonical_events": events,
                "entries": entries, "relationships": links}
