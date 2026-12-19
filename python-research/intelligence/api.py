"""Versioned local API over the existing intelligence archive."""
from contextlib import asynccontextmanager
import asyncio
import hashlib
import json
import logging
import os
import sqlite3
import time
from typing import Literal, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware

from .api_auth import AccessTokens
from .postgres import PostgresError
from .storage import Archive, SCHEMA_VERSION

API_VERSION = "v1"
APPLICATION_VERSION = "0.1.0"
_ID_MAX = 2**63 - 1
_LOG = logging.getLogger(__name__)
_BODY_LIMIT = 16_384
_BODY_TIMEOUT = 10


def _error(status, code, message, headers=None):
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers=headers)


class RequestLimits:
    """Single-process rate and body limits for the local API."""

    def __init__(self, app, requests_per_minute):
        self.app = app
        self.rate = requests_per_minute
        self.window = -1
        self.requests = {}
        self.total = 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        started = finished = False

        async def respond(message):
            nonlocal started, finished
            if message["type"] == "http.response.start":
                started = True
                message.setdefault("headers", []).extend([
                    (b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff")])
            elif message["type"] == "http.response.body" and not message.get("more_body"):
                finished = True
            await send(message)

        window = int(time.monotonic() // 60)
        if window != self.window:
            self.window, self.requests, self.total = window, {}, 0
        peer = (scope.get("client") or ("unknown", 0))[0]
        if self.total >= self.rate * 10 or self.requests.get(peer, 0) >= self.rate:
            return await _error(429, "rate_limit", "Too many requests", {"Retry-After": "60"})(
                scope, receive, respond)
        self.requests[peer] = self.requests.get(peer, 0) + 1
        self.total += 1
        try:
            if scope["method"] in ("POST", "PUT", "PATCH"):
                body = bytearray()
                deadline = time.monotonic() + _BODY_TIMEOUT
                while True:
                    try:
                        message = await asyncio.wait_for(receive(), timeout=deadline - time.monotonic())
                    except asyncio.TimeoutError:
                        return await _error(408, "body_timeout", "Request body took too long")(
                            scope, receive, respond)
                    if message["type"] == "http.disconnect":
                        return
                    part = message.get("body", b"")
                    if len(part) + len(body) > _BODY_LIMIT:
                        return await _error(413, "body_too_large", "Request body exceeds 16 KiB")(
                            scope, receive, respond)
                    body.extend(part)
                    if not message.get("more_body"):
                        break
                if body and not any(k.lower() == b"content-type" and
                                    v.split(b";", 1)[0].strip().lower() == b"application/json"
                                    for k, v in scope["headers"]):
                    return await _error(415, "content_type", "Use application/json")(scope, receive, respond)
                original_receive = receive
                sent = False

                async def buffered():
                    nonlocal sent
                    if sent:
                        return await original_receive()
                    sent = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}

                receive = buffered
            await self.app(scope, receive, respond)
        except Exception:
            # Avoid logging exception strings, request payloads or credentials.
            _LOG.error("Unhandled intelligence API failure")
            if not started:
                await _error(500, "internal_error", "Unexpected server error")(scope, receive, respond)
            elif not finished:
                # A streaming response may already have sent headers.
                await send({"type": "http.response.body", "body": b"", "more_body": False})


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    document_id: int = Field(gt=0, le=_ID_MAX)
    revision: Optional[int] = Field(default=None, gt=0, le=_ID_MAX)
    task: Literal["extract", "compare"] = "extract"


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    outcome: Literal["approved", "rejected"]
    rationale: str = Field(min_length=1, max_length=2000)

    @field_validator("rationale")
    @classmethod
    def nonblank(cls, value):
        if not value.strip() or "\x00" in value:
            raise ValueError("A valid rationale is required")
        return value.strip()


def _found(rows):
    if not rows:
        raise HTTPException(404)
    return rows[0]


def _origin(value):
    parsed = urlsplit(value)
    return (parsed.scheme in ("https", "http") and parsed.hostname and not parsed.username
            and not parsed.password and not parsed.path and not parsed.query and not parsed.fragment)


def create_app(*, tokens=None, archive_factory=None, origins=None, requests_per_minute=None,
               operational_status=None):
    """Configure the API without contacting an identity provider during startup."""
    if tokens is None:
        tokens = AccessTokens(os.getenv("QUANTLAB_OIDC_ISSUER", ""), os.getenv("QUANTLAB_OIDC_AUDIENCE", ""),
                              os.getenv("QUANTLAB_OIDC_JWKS_URL", ""),
                              json.loads(os.getenv("QUANTLAB_API_ROLES", "{}")))
    if archive_factory is None:
        backend = os.getenv("QUANTLAB_ARCHIVE_BACKEND", "sqlite")
        database = os.getenv("QUANTLAB_SQLITE_PATH", "data/intelligence.sqlite3")
        dsn = os.getenv("QUANTLAB_POSTGRES_DSN") if backend == "postgres" else None
        if backend not in ("sqlite", "postgres") or (backend == "postgres" and not dsn):
            raise ValueError("Configure a valid archive backend")

        def archive_factory():
            return Archive(database, postgres_dsn=dsn, initialize=False)

    if origins is None:
        origins = [value.strip() for value in os.getenv("QUANTLAB_API_ORIGINS", "").split(",") if value.strip()]
    if any(not _origin(origin) for origin in origins):
        raise ValueError("Configure explicit CORS origins")
    if requests_per_minute is None:
        requests_per_minute = int(os.getenv("QUANTLAB_API_RATE_PER_MINUTE", "120"))
    if not 1 <= requests_per_minute <= 10_000:
        raise ValueError("Request limit must be between 1 and 10000 per minute")

    @asynccontextmanager
    async def lifespan(app):
        _LOG.info("QuantLab API started")
        try:
            yield
        finally:
            _LOG.info("QuantLab API stopped")

    app = FastAPI(title="QuantLab Intelligence API", version=API_VERSION, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(RequestLimits, requests_per_minute=requests_per_minute)
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"],
                           allow_headers=["Authorization", "Content-Type"], allow_credentials=False)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request, exc):
        messages = {400: ("invalid_request", "Request is invalid"),
                    401: ("unauthorized", "Valid access token required"), 403: ("forbidden", "Access denied"),
                    404: ("not_found", "Resource not found"), 405: ("method", "Method not allowed"),
                    409: ("conflict", "Resource conflicts with current archive state"),
                    422: ("invalid_request", "Request is invalid")}
        code, message = messages.get(exc.status_code, ("request_failed", "Request failed"))
        return _error(exc.status_code, code, message, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request, _exc):
        return _error(422, "invalid_request", "Request is invalid")

    @app.exception_handler(sqlite3.Error)
    @app.exception_handler(PostgresError)
    async def database_error(_request, _exc):
        _LOG.warning("Intelligence API database operation failed")
        return _error(503, "database_unavailable", "Archive temporarily unavailable")

    bearer = HTTPBearer(auto_error=False)

    def identity(credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer)):
        if credentials is not None and len(credentials.credentials) <= 8192:
            try:
                return tokens.verify(credentials.credentials)
            except (jwt.PyJWTError, ValueError, TypeError, OverflowError):
                pass
        raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})

    def permitted(*roles):
        def authorize(principal=Depends(identity)):
            if principal.role not in roles and principal.role != "administrator":
                raise HTTPException(403)
            return principal
        return authorize

    view = Depends(permitted("viewer", "researcher", "reviewer"))
    research = Depends(permitted("researcher", "reviewer"))
    review = Depends(permitted("reviewer"))
    admin = Depends(permitted())
    router = APIRouter(prefix="/api/v1")
    limit = Query(25, ge=1, le=100)
    offset = Query(0, ge=0, le=100_000)

    @router.get("/health")
    def health():
        return {"status": "ok"}

    @router.get("/ready")
    def readiness():
        with archive_factory() as archive:
            archive.connection.execute("SELECT 1 FROM source_documents LIMIT 0")
            archive.connection.execute("SELECT 1 FROM ai_jobs LIMIT 0")
        return {"status": "ready"}

    @router.get("/version")
    def version():
        return {"application": "QuantLab Intelligence", "application_version": APPLICATION_VERSION,
                "api_version": API_VERSION,
                "archive_schema": SCHEMA_VERSION}

    @router.get("/admin/status", dependencies=[admin])
    def administrative_status():
        if operational_status is None:
            return {**version(), "enabled_analysis_provider": "mock", "worker_control": "local CLI"}
        with archive_factory() as archive:
            return {**version(), "enabled_analysis_provider": "mock", **operational_status(archive)}

    @router.get("/archive/search")
    def search(q: str = Query(min_length=1, max_length=2000), limit: int = Query(10, ge=1, le=25),
               principal=view):
        if not q.strip() or "\x00" in q:
            raise HTTPException(422)
        with archive_factory() as archive:
            result = archive.research(q, limit)
            if principal.role == "viewer":
                result.pop("analyses")
            return result

    @router.get("/account")
    def account(principal=view):
        return {"subject": principal.subject, "role": principal.role}

    @router.get("/archive/overview")
    def archive_overview(principal=view):
        with archive_factory() as archive:
            db = archive.connection
            counts = db.execute(
                "SELECT (SELECT count(*) FROM source_documents) AS documents, "
                "(SELECT count(*) FROM canonical_events) AS events, "
                "(SELECT count(*) FROM policy_matters) AS matters"
            ).fetchone()
            result = {
                "documents": counts["documents"], "events": counts["events"], "matters": counts["matters"],
                "recent_retrievals": [dict(row) for row in db.execute(
                    "SELECT source_key, retrieved_at FROM retrievals ORDER BY retrieved_at DESC, id DESC LIMIT 5"
                )],
                "latest_revision_ingested_at": db.execute(
                    "SELECT max(ingested_at) FROM source_revisions"
                ).fetchone()[0],
            }
            if principal.role != "viewer":
                result["jobs"] = dict((row[0], row[1]) for row in db.execute(
                    "SELECT status, count(*) FROM ai_jobs GROUP BY status ORDER BY status"
                ))
            if principal.role in ("reviewer", "administrator"):
                result["pending_reviews"] = db.execute(
                    "SELECT count(*) FROM ai_analyses a WHERE NOT EXISTS "
                    "(SELECT 1 FROM ai_reviews r WHERE r.analysis_id=a.id)"
                ).fetchone()[0]
            return result

    @router.get("/archive/documents", dependencies=[view])
    def documents(limit: int = limit, offset: int = offset,
                  source: str = Query("", max_length=128), q: str = Query("", max_length=200)):
        if "\x00" in q or "\x00" in source:
            raise HTTPException(422)
        with archive_factory() as archive:
            return archive.list(limit=limit, offset=offset, source=source, text=q.strip())

    @router.get("/archive/documents/{document_id}", dependencies=[view])
    def document(document_id: int = Path(gt=0, le=_ID_MAX)):
        with archive_factory() as archive:
            rows = archive.history(document_id)
            _found(rows)
            return rows[-1]

    @router.get("/archive/documents/{document_id}/revisions", dependencies=[view])
    def revisions(document_id: int = Path(gt=0, le=_ID_MAX), limit: int = limit, offset: int = offset):
        with archive_factory() as archive:
            rows = archive.history(document_id)
            _found(rows)
            return rows[offset:offset + limit]

    @router.get("/archive/documents/{document_id}/links", dependencies=[view])
    def document_links(document_id: int = Path(gt=0, le=_ID_MAX)):
        with archive_factory() as archive:
            row = _found(archive.history(document_id))
            ids = {item[0] for item in archive.connection.execute(
                "SELECT matter_id FROM matter_documents WHERE member_id=? UNION "
                "SELECT m.matter_id FROM matter_events m JOIN canonical_event_documents d "
                "ON d.canonical_event_id=m.member_id WHERE d.source_document_id=?",
                (document_id, document_id))}
            return {
                "matters": [matter for matter in archive.matters() if matter["id"] in ids],
                "relationships": [relation for relation in archive.relationships() if document_id in
                                  (relation["source_document_id"], relation["target_document_id"])],
                "identity": [item for item in archive.migration_identity_reviews()
                             if item["source_document_id"] == document_id] +
                            [{key: item[key] for key in ("id", "status", "identifier", "reason")}
                             for item in archive.identity_observations()
                             if item["source_key"] == row["source_key"] and
                             item["identifier"] == row["source_document_identifier"]],
            }

    @router.get("/archive/documents/{document_id}/revisions/{revision}", dependencies=[view])
    def revision_detail(document_id: int = Path(gt=0, le=_ID_MAX), revision: int = Path(gt=0, le=_ID_MAX)):
        with archive_factory() as archive:
            return _found([row for row in archive.history(document_id) if row["revision"] == revision])

    @router.get("/archive/events", dependencies=[view])
    def events(limit: int = limit, offset: int = offset):
        with archive_factory() as archive:
            rows = archive.connection.execute("SELECT * FROM canonical_events ORDER BY id LIMIT ? OFFSET ?",
                                              (limit, offset))
            return [{**dict(row), "metadata": json.loads(row["metadata"])} for row in rows]

    @router.get("/archive/matters", dependencies=[view])
    def matters(limit: int = limit, offset: int = offset):
        with archive_factory() as archive:
            return archive.matters()[offset:offset + limit]

    @router.get("/archive/matters/{matter_id}/timeline", dependencies=[view])
    def timeline(matter_id: int = Path(gt=0, le=_ID_MAX)):
        with archive_factory() as archive:
            _found(archive.matters(matter_id))
            return archive.timeline(matter_id)

    @router.get("/archive/relationships/{relationship_id}", dependencies=[view])
    def relationship(relationship_id: int = Path(gt=0, le=_ID_MAX)):
        with archive_factory() as archive:
            return _found(archive.relationships(relationship_id))

    @router.post("/ai/jobs", status_code=202, dependencies=[research])
    def submit(data: AnalysisRequest):
        with archive_factory() as archive:
            _found([row for row in archive.history(data.document_id)
                    if data.revision is None or row["revision"] == data.revision])
            job_id = archive.enqueue_analysis(data.document_id, data.revision, task=data.task)
            return _found(archive.analysis_jobs(job_id))

    @router.get("/ai/jobs/{job_id}", dependencies=[research])
    def job(job_id: int = Path(gt=0, le=_ID_MAX)):
        with archive_factory() as archive:
            return _found(archive.analysis_jobs(job_id))

    @router.get("/ai/analyses", dependencies=[research])
    def analyses(limit: int = limit, offset: int = offset):
        with archive_factory() as archive:
            return archive.analyses()[offset:offset + limit]

    @router.get("/ai/analyses/{analysis_id}", dependencies=[research])
    def analysis(analysis_id: int = Path(gt=0, le=_ID_MAX)):
        with archive_factory() as archive:
            row = _found(archive.analyses(analysis_id))
            return {key: value for key, value in row.items() if key not in ("context", "reviews")}

    @router.get("/ai/analyses/{analysis_id}/evidence", dependencies=[research])
    def evidence(analysis_id: int = Path(gt=0, le=_ID_MAX)):
        with archive_factory() as archive:
            row = _found(archive.analyses(analysis_id))
            try:
                archive._verify_packet(row["context"], row["document_id"], row["revision"])
            except (KeyError, TypeError, ValueError):
                raise HTTPException(409) from None
            ids = {citation["id"] for claim in row["output"]["claims"] for citation in claim["evidence"]}
            return [item for item in row["context"]["evidence"] if item["id"] in ids]

    @router.get("/ai/usage", dependencies=[research])
    def usage(limit: int = limit, offset: int = offset):
        with archive_factory() as archive:
            rows = archive.analysis_usage()
            metrics = ("input_tokens", "output_tokens", "total_tokens",
                       "reported_charge_usd", "estimated_cost_usd")
            totals = {}
            for metric in metrics:
                known = [row["usage"][metric] for row in rows if row["usage"].get(metric) is not None]
                totals[metric] = {"total": sum(known) if known else None, "known_attempts": len(known)}
            return {"attempt_count": len(rows), "totals": totals, "attempts": rows[offset:offset + limit]}

    @router.get("/ai/reviews/pending", dependencies=[review])
    def pending(limit: int = limit, offset: int = offset):
        with archive_factory() as archive:
            return archive.analyses(pending=True)[offset:offset + limit]

    @router.get("/ai/analyses/{analysis_id}/reviews", dependencies=[review])
    def review_history(analysis_id: int = Path(gt=0, le=_ID_MAX)):
        with archive_factory() as archive:
            return _found(archive.analyses(analysis_id))["reviews"]

    @router.post("/ai/analyses/{analysis_id}/reviews")
    def decide(data: ReviewRequest, analysis_id: int = Path(gt=0, le=_ID_MAX), principal=review):
        with archive_factory() as archive:
            _found(archive.analyses(analysis_id))
            # OIDC subjects are scoped to their issuer. Keep a stable non-secret
            # issuer identifier alongside the authenticated subject.
            issuer_id = hashlib.sha256(tokens.issuer.encode()).hexdigest()
            try:
                archive.review_analysis(analysis_id, data.outcome, f"{issuer_id}:{principal.subject}",
                                        data.rationale)
            except ValueError:
                raise HTTPException(409) from None
            return {"analysis_id": analysis_id, "outcome": data.outcome}

    from .quant_api import add_quant_routes

    add_quant_routes(router, view=view, research=research)
    app.include_router(router)
    return app
