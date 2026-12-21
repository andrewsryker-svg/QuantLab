"""Render pilot entry points for a single web process, ingester and mock worker."""
import argparse
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import signal
from threading import Event
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .providers import MockProvider
from .storage import Archive

INGEST_LOCK = 7160701
WORKER_LOCK = 7160702
FRONTEND = Path(os.environ.get("QUANTLAB_WEB_DIR", "/opt/quantlab/web"))


def now():
    return datetime.now(timezone.utc).isoformat()


def log(event, **fields):
    print(json.dumps({"event": event, "at": now(), **fields}), flush=True)


def open_archive(*, initialize=False):
    dsn = os.environ["QUANTLAB_POSTGRES_DSN"]
    if not dsn.strip():
        raise ValueError("Configure the pilot PostgreSQL connection")
    if os.getenv("QUANTLAB_REQUIRE_VERIFIED_DB_TLS") == "true":
        from psycopg.conninfo import conninfo_to_dict
        connection = conninfo_to_dict(dsn)
        if connection.get("sslmode", os.getenv("PGSSLMODE")) != "verify-full":
            raise ValueError("Hosted archive requires verified PostgreSQL TLS")
        if "-pooler" in connection.get("host", ""):
            raise ValueError("Hosted archive requires a direct PostgreSQL connection")
    archive = Archive(postgres_dsn=dsn, initialize=initialize)
    if not initialize:
        try:
            archive.connection.raw("SELECT 1 FROM quantlab_pilot_state LIMIT 0")
        except BaseException:
            archive.connection.close()
            raise
    return archive


def initialize():
    with open_archive(initialize=True) as archive:
        with archive.connection:
            archive.connection.raw("""CREATE TABLE IF NOT EXISTS quantlab_pilot_state (
                name TEXT PRIMARY KEY, checkpoint TEXT, status TEXT NOT NULL, updated_at TEXT NOT NULL
            )""")


@contextmanager
def exclusive(archive, key):
    db = archive.connection
    acquired = db.raw("SELECT pg_try_advisory_lock(%s)", (key,)).fetchone()[0]
    try:
        yield acquired
    finally:
        if acquired:
            db.raw("SELECT pg_advisory_unlock(%s)", (key,))


def mark(archive, name, status, checkpoint=None):
    archive.connection.raw(
        """INSERT INTO quantlab_pilot_state VALUES (%s, %s, %s, %s)
           ON CONFLICT(name) DO UPDATE SET
           checkpoint=coalesce(excluded.checkpoint, quantlab_pilot_state.checkpoint),
           status=excluded.status, updated_at=excluded.updated_at""",
        (name, checkpoint, status, now()),
    )


def ingest_once(archive, source, through, initial):
    with exclusive(archive, INGEST_LOCK) as acquired:
        if not acquired:
            log("ingestion_skipped_locked")
            return None
        row = archive.connection.raw(
            "SELECT checkpoint FROM quantlab_pilot_state WHERE name='ingestion'"
        ).fetchone()
        checkpoint = date.fromisoformat(row[0]) if row and row[0] else None
        if initial > through or (checkpoint and checkpoint > through):
            raise ValueError("Ingestion dates are out of order")
        start = max(initial, checkpoint - timedelta(days=1)) if checkpoint else initial
        end = min(through, start + timedelta(days=6))
        mark(archive, "ingestion", "running")
        log("ingestion_started", start=start.isoformat(), end=end.isoformat())
        try:
            result = archive.ingest(source, start, end)
        except Exception:
            mark(archive, "ingestion", "failed")
            raise
        mark(archive, "ingestion", "succeeded", end.isoformat())
        log("ingestion_completed", through=end.isoformat(), **result)
        return result


def work(archive, stop, interval=10, *, max_jobs=None, storage_limit=None):
    with exclusive(archive, WORKER_LOCK) as acquired:
        if not acquired:
            log("worker_skipped_locked")
            return
        db = archive.connection
        for row in db.raw("SELECT id FROM ai_jobs WHERE status='running' AND provider='mock' ORDER BY id"):
            state = archive.retry_analysis(row["id"], interrupted=True)
            log("worker_recovered_job", job_id=row["id"], status=state)
        retry_sql = "SELECT id FROM ai_jobs WHERE status='retryable' AND provider='mock' ORDER BY id"
        retry_rows = db.raw(retry_sql + " LIMIT %s", (max_jobs,)) if max_jobs else db.raw(retry_sql)
        for row in retry_rows:
            archive.retry_analysis(row["id"])
        log("worker_started")
        completed = 0
        while not stop.is_set() and (max_jobs is None or completed < max_jobs):
            if storage_limit is not None:
                check_storage(archive, storage_limit)
            mark(archive, "worker", "polling")
            if max_jobs is None:
                job = archive.process_analysis({"mock": MockProvider()})
            else:
                row = db.raw("SELECT id FROM ai_jobs WHERE status='pending' AND provider='mock' ORDER BY id LIMIT 1").fetchone()
                job = archive.process_analysis({"mock": MockProvider()}, job_id=row[0]) if row else None
            if job is None:
                if max_jobs is not None:
                    break
                stop.wait(interval)
                continue
            completed += 1
            log("analysis_completed", job_id=job["id"], status=job["status"])
            if job["status"] == "retryable":
                if max_jobs is not None:
                    continue
                stop.wait(interval)
                if not stop.is_set():
                    archive.retry_analysis(job["id"])
        mark(archive, "worker", "stopped")
        log("worker_completed", attempts=completed)


def check_storage(archive, limit):
    size = archive.connection.raw("SELECT pg_database_size(current_database())").fetchone()[0]
    if size >= limit:
        log("archive_storage_threshold", bytes=size, limit_bytes=limit)
        raise ValueError("Archive storage safety threshold reached")


class BoundedSource:
    """Check archive growth before storing each page."""
    def __init__(self, adapter, archive, limit):
        self.adapter, self.archive, self.limit = adapter, archive, limit
        self.source = adapter.source

    def pages(self, start, end):
        for page in self.adapter.pages(start, end):
            check_storage(self.archive, self.limit)
            yield page


def operational_status(archive):
    db = archive.connection
    jobs = db.raw(
        """SELECT id, status, completed_at FROM ai_jobs
           WHERE status IN ('succeeded', 'failed') ORDER BY completed_at DESC, id DESC LIMIT 10"""
    )
    return {
        "worker_control": "single background worker",
        "processes": [dict(row) for row in db.raw("SELECT * FROM quantlab_pilot_state ORDER BY name")],
        "recent_finished_jobs": [dict(row) for row in jobs],
    }


def create_app():
    from fastapi.responses import JSONResponse
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from starlette.staticfiles import StaticFiles
    from .api import create_app as create_api

    issuer = urlsplit(os.environ["QUANTLAB_OIDC_ISSUER"])
    origin = urlsplit(os.environ["QUANTLAB_PUBLIC_ORIGIN"])
    if (origin.scheme != "https" or not origin.hostname or origin.username or origin.password or
            origin.path or origin.query or origin.fragment or origin.port):
        raise ValueError("Configure an exact HTTPS public origin")
    client_id = os.environ["QUANTLAB_AUTH0_CLIENT_ID"].strip()
    if not client_id:
        raise ValueError("Configure the Auth0 SPA client ID")
    app = create_api(archive_factory=open_archive, origins=[], operational_status=operational_status)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[origin.hostname])
    issuer_origin = "https://" + issuer.netloc

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
            "form-action 'self'; worker-src 'self'; "
            f"connect-src 'self' {issuer_origin}; frame-src {issuer_origin}"
        )
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/config.json")
    def frontend_config():
        return JSONResponse({
            "auth0Domain": issuer.hostname,
            "clientId": client_id,
            "audience": os.environ["QUANTLAB_OIDC_AUDIENCE"],
            "apiOrigin": origin.geturl(),
        }, headers={"Cache-Control": "no-store"})

    app.mount("/", StaticFiles(directory=FRONTEND, html=True))
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["init", "ingest", "worker", "worker-once"])
    parser.add_argument("--max-jobs", type=int, default=1)
    args = parser.parse_args()
    try:
        if args.operation == "init":
            initialize()
            log("archive_initialized")
            return
        enabled = os.getenv("QUANTLAB_PILOT_BACKGROUND_ENABLED", "true").lower()
        if enabled not in ("true", "false"):
            raise ValueError("Configure QUANTLAB_PILOT_BACKGROUND_ENABLED as true or false")
        stop = Event()
        if not 1 <= args.max_jobs <= 10:
            raise ValueError("Maximum jobs must be between 1 and 10")
        if args.operation in ("worker", "worker-once"):
            signal.signal(signal.SIGTERM, lambda *_: stop.set())
            signal.signal(signal.SIGINT, lambda *_: stop.set())
        if enabled == "false":
            log("pilot_background_disabled", operation=args.operation)
            if args.operation == "worker":
                stop.wait()
            return
        with open_archive() as archive:
            limit = int(os.getenv("QUANTLAB_ARCHIVE_STORAGE_LIMIT_BYTES", "0"))
            if limit < 0:
                raise ValueError("Invalid archive storage limit")
            if limit:
                check_storage(archive, limit)
            if args.operation == "ingest":
                from .federal_register import FederalRegister
                through = datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=1)
                initial = date.fromisoformat(os.environ["QUANTLAB_INGEST_START"])
                source = FederalRegister()
                if limit:
                    source = BoundedSource(source, archive, limit)
                ingest_once(archive, source, through, initial)
            else:
                work(archive, stop, max_jobs=args.max_jobs if args.operation == "worker-once" else None,
                     storage_limit=limit or None)
    except Exception as failure:
        log("pilot_operation_failed", operation=args.operation, error_type=type(failure).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
