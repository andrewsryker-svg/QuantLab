"""Copy and verify a SQLite v3 archive using a consistent read-only snapshot."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from .postgres import Postgres, _GENERATED
from .storage import SCHEMA_VERSION


# Parent tables precede their dependents. The self-referencing analysis parent
# constraint is deferred until all analysis versions have been imported.
TABLES = (
    "sources", "bodies", "retrievals", "source_documents", "source_revisions",
    "identity_review_candidates", "source_identity_resolutions", "identity_observations",
    "identity_decisions", "canonical_events", "canonical_event_documents",
    "policy_matters", "matter_documents", "matter_events", "policy_relationships",
    "relationship_reviews", "ai_jobs", "ai_attempts", "ai_analyses", "ai_reviews",
)


def _identifier(value):
    return '"' + value.replace('"', '""') + '"'


def _table_layout(source, table):
    fields = source.execute(f"PRAGMA table_info({_identifier(table)})").fetchall()
    if not fields:
        raise ValueError(f"Source table is missing: {table}")
    columns = ", ".join(_identifier(row[1]) for row in fields)
    keys = sorted((row for row in fields if row[5]), key=lambda row: row[5])
    sqlite_order = ", ".join(_identifier(row[1]) for row in keys)
    pg_order = ", ".join(_identifier(row[1]) + (' COLLATE "C"' if row[2] == "TEXT" else "")
                         for row in keys)
    if not keys:
        raise ValueError(f"Source table has no primary key: {table}")
    return fields, columns, sqlite_order, pg_order


def _digest(table, rows):
    count = 0
    digest = hashlib.sha256()
    for row in rows:
        if table == "bodies" and hashlib.sha256(row[1]).hexdigest() != row[0]:
            raise ValueError("Response bytes do not match their recorded SHA-256")
        normalized = [{"bytes": bytes(value).hex()} if isinstance(value, (bytes, memoryview)) else value
                      for value in row]
        digest.update(json.dumps(normalized, ensure_ascii=True, separators=(",", ":")).encode() + b"\n")
        count += 1
    return {"count": count, "sha256": digest.hexdigest()}


def import_sqlite(path, destination, *, verify_only=False):
    """Import into an empty destination or verify an existing exact copy."""
    db = destination.connection
    if not isinstance(db, Postgres):
        raise ValueError("Import requires a PostgreSQL destination")
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as source, db:
        source.execute("BEGIN")
        if source.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            raise ValueError("Import requires a SQLite schema v3 snapshot")
        if source.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("SQLite archive has foreign-key violations")
        source_tables = {row[0] for row in source.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if source_tables != set(TABLES):
            raise ValueError("Unexpected SQLite archive tables")
        occupied = any(db.raw(f"SELECT 1 FROM {_identifier(table)} LIMIT 1").fetchone()
                       for table in TABLES)
        copy = not occupied and not verify_only
        if copy:
            db.raw("SET CONSTRAINTS ALL DEFERRED")
        report = {"mode": "imported" if copy else "verified", "schema_version": SCHEMA_VERSION,
                  "tables": {}}
        for table in TABLES:
            name = _identifier(table)
            fields, columns, sqlite_order, pg_order = _table_layout(source, table)
            read = f"SELECT {columns} FROM {name} ORDER BY {sqlite_order}"
            original = _digest(table, source.execute(read))
            if copy:
                slots = ", ".join(["%s"] * len(fields))
                insert = f"INSERT INTO {name} ({columns}) VALUES ({slots})"
                for row in source.execute(read):
                    db.raw(insert, row)
            stored = _digest(table, (tuple(row.values()) for row in db.raw(
                f"SELECT {columns} FROM {name} ORDER BY {pg_order}")))
            if original != stored:
                raise ValueError(f"Archive verification failed for {table}; no records were committed")
            report["tables"][table] = {"sqlite": original, "postgresql": stored}
        if copy:
            # PostgreSQL rejects ALTER TABLE while deferred FK trigger events are pending.
            db.raw("SET CONSTRAINTS ALL IMMEDIATE")
            for table in TABLES:
                if table in _GENERATED:
                    name = _identifier(table)
                    maximum = db.raw(f"SELECT max(id) FROM {name}").fetchone()[0] or 0
                    restart = max(1, maximum + 1)
                    db.raw(f"ALTER TABLE {name} ALTER COLUMN id RESTART WITH {restart}")
        return report
