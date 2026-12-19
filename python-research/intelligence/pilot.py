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
    return Archive(postgres_dsn=dsn, initialize=initialize)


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


def work(archive, stop, interval=10):
    with exclusive(archive, WORKER_LOCK) as acquired:
        if not acquired:
            log("worker_skipped_locked")
            return
        db = archive.connection
        for row in db.raw("SELECT id FROM ai_jobs WHERE status='running' ORDER BY id"):
            state = archive.retry_analysis(row["id"], interrupted=True)
            log("worker_recovered_job", job_id=row["id"], status=state)
        for row in db.raw("SELECT id FROM ai_jobs WHERE status='retryable' AND provider='mock' ORDER BY id"):
            archive.retry_analysis(row["id"])
        log("worker_started")
        while not stop.is_set():
            mark(archive, "worker", "polling")
            job = archive.process_analysis({"mock": MockProvider()})
            if job is None:
                stop.wait(interval)
                continue
            log("analysis_completed", job_id=job["id"], status=job["status"])
            if job["status"] == "retryable":
                stop.wait(interval)
                if not stop.is_set():
                    archive.retry_analysis(job["id"])
        mark(archive, "worker", "stopped")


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
    parser.add_argument("operation", choices=["init", "ingest", "worker"])
    args = parser.parse_args()
    try:
        if args.operation == "init":
            initialize()
            log("archive_initialized")
            return
        with open_archive() as archive:
            if args.operation == "ingest":
                from .federal_register import FederalRegister
                through = datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=1)
                initial = date.fromisoformat(os.environ["QUANTLAB_INGEST_START"])
                ingest_once(archive, FederalRegister(), through, initial)
            else:
                stop = Event()
                signal.signal(signal.SIGTERM, lambda *_: stop.set())
                signal.signal(signal.SIGINT, lambda *_: stop.set())
                work(archive, stop)
    except Exception as failure:
        log("pilot_operation_failed", operation=args.operation, error_type=type(failure).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
