"""PostgreSQL adapter for the archive's shared SQL and single-writer contract."""
from contextlib import contextmanager
import re


class PostgresError(RuntimeError):
    """Safe database error for CLI output."""


_LOCK = 714202603
_GENERATED = frozenset({
    "retrievals", "source_documents", "identity_observations", "identity_decisions",
    "canonical_events", "policy_matters", "policy_relationships", "relationship_reviews",
    "ai_jobs", "ai_analyses", "ai_reviews",
})
_INSERT = re.compile(r"^INSERT(?: OR IGNORE)? INTO (\w+)", re.I)


def _sql(statement):
    """Translate the fixed SQL emitted by archive code, never user input."""
    statement = statement.strip()
    match = _INSERT.match(statement)
    ignore = statement.upper().startswith("INSERT OR IGNORE")
    if ignore:
        statement = re.sub(r"^INSERT OR IGNORE", "INSERT", statement, flags=re.I)
        statement += " ON CONFLICT DO NOTHING"
    generated = bool(match and match[1].lower() in _GENERATED)
    if generated:
        statement = re.sub(r"(\bVALUES\s*\()NULL\b", r"\1DEFAULT", statement, flags=re.I)
        statement += " RETURNING id"
    statement = statement.replace("? IS NULL", "CAST(? AS bigint) IS NULL")
    statement = statement.replace("max(last_seen, ?)", "greatest(last_seen, ?)")
    return statement.replace("?", "%s"), generated


class Cursor:
    def __init__(self, cursor, generated):
        self._cursor = cursor
        self.lastrowid = None
        if generated:
            row = cursor.fetchone()
            self.lastrowid = row[0] if row else None

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def __iter__(self):
        return iter(self._cursor)


def _row_factory(cursor):
    names = tuple(column.name for column in cursor.description or ())

    class Row(dict):
        def __getitem__(self, key):
            return super().__getitem__(names[key] if isinstance(key, int) else key)

    return lambda values: Row(zip(names, values))


class Postgres:
    def __init__(self, dsn):
        try:
            import psycopg
        except ImportError:
            raise PostgresError("Install requirements-postgres.txt to use PostgreSQL") from None
        self._driver = psycopg
        try:
            self._conn = psycopg.connect(dsn, autocommit=True, connect_timeout=5, row_factory=_row_factory)
        except psycopg.Error:
            raise PostgresError("Could not connect to the PostgreSQL archive") from None
        self._tx = None
        try:
            self.raw("SET search_path TO public")
            self.raw("SET lock_timeout TO '5s'")
            if self.raw("SHOW server_encoding").fetchone()[0] != "UTF8":
                raise PostgresError("The PostgreSQL archive database must use UTF8")
        except BaseException:
            self.close()
            raise

    def close(self):
        self._conn.close()

    def raw(self, sql, params=()):
        try:
            return self._conn.execute(sql, params or None)
        except self._driver.Error as error:
            code = error.sqlstate or "unknown"
            raise PostgresError(f"PostgreSQL archive operation failed (SQLSTATE {code})") from None

    @contextmanager
    def _write(self):
        try:
            with self._conn.transaction():
                self.raw("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
                self.raw("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
                yield
        except self._driver.Error:
            raise PostgresError("PostgreSQL archive transaction failed") from None

    def __enter__(self):
        if self._tx is not None:
            raise RuntimeError("Nested archive write transaction")
        tx = self._write()
        tx.__enter__()
        self._tx = tx
        return self

    def __exit__(self, *error):
        tx, self._tx = self._tx, None
        return tx.__exit__(*error)

    def execute(self, statement, params=()):
        if statement.strip() == "BEGIN IMMEDIATE":
            if self._tx is None:
                raise RuntimeError("Archive write transaction required")
            return None
        sql, generated = _sql(statement)
        return Cursor(self.raw(sql, params), generated)

    def initialize(self, ddl, version):
        if self.raw("SELECT to_regclass('public.quantlab_schema')").fetchone()[0] is not None:
            self.check_version(version)
            return
        with self:
            self.raw("CREATE TABLE IF NOT EXISTS quantlab_schema (version integer PRIMARY KEY)")
            rows = self.raw("SELECT version FROM quantlab_schema").fetchall()
            if rows:
                if [row[0] for row in rows] != [version]:
                    raise PostgresError("Unsupported PostgreSQL archive schema version")
                return
            if self.raw("""SELECT 1 FROM pg_tables WHERE schemaname='public'
                           AND tablename <> 'quantlab_schema' LIMIT 1""").fetchone():
                raise PostgresError("Use a dedicated empty PostgreSQL database")
            ddl = ddl.replace("id INTEGER PRIMARY KEY", "id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY")
            ddl = re.sub(r"\bINTEGER\b", "BIGINT", ddl)
            ddl = ddl.replace(" BLOB ", " BYTEA ")
            ddl = ddl.replace(" TEXT ", ' TEXT COLLATE "C" ')
            ddl = ddl.replace("parent_id BIGINT REFERENCES ai_analyses(id)",
                              "parent_id BIGINT REFERENCES ai_analyses(id) DEFERRABLE")
            for statement in ddl.split(";"):
                if statement.strip():
                    self.raw(statement)
            self.raw("INSERT INTO quantlab_schema VALUES (%s)", (version,))

    def check_version(self, version):
        rows = self.raw("SELECT version FROM quantlab_schema").fetchall()
        if [row[0] for row in rows] != [version]:
            raise PostgresError("Unsupported PostgreSQL archive schema version")
