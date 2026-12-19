# QuantLab Intelligence API

Milestone 7F adds a local FastAPI service backed by the existing intelligence archive. FastAPI provides typed request validation, a lifespan hook, and ASGI middleware. Flask is a viable smaller alternative but would require more manual request validation. Django would add an ORM and application stack alongside the existing archive. Each operation opens and closes its own archive connection. Writes use the existing transaction boundaries. The analysis endpoint only enqueues jobs. The existing CLI remains the single-worker entry point.

## Authentication and access

Configure a managed OIDC issuer and a dedicated API audience. The [frontend](frontend.md) obtains a short-lived access token using authorization code with PKCE and sends it as an `Authorization: Bearer` header. Use an API audience distinct from the frontend client ID, and configure the issuer to mint RS256 JWT access tokens. QuantLab validates the signature against the configured HTTPS JWKS endpoint and requires issuer, audience, subject, and expiration. It never trusts role claims or a reviewer name from the client. Operators map verified subjects to roles through server configuration. Review records contain the verified subject scoped to the issuer.

Auth0 is a practical managed pilot option because it supports custom API audiences and avoids operating an identity server. Keycloak supports the same general OIDC architecture with more control and ongoing operational responsibility. An organization that already runs a compatible issuer can reuse it. Confirm the actual issuer's token profile, JWKS rotation, dedicated audience, PKCE, and logout flow in staging. Tests use locally signed RSA tokens and a fixture JWKS. [Auth0 access-token validation](https://auth0.com/docs/secure/tokens/access-tokens/validate-access-tokens) · [Keycloak documentation](https://www.keycloak.org/documentation) · [PyJWT validation](https://pyjwt.readthedocs.io/en/stable/api.html)

| Role | Permissions |
| --- | --- |
| Viewer | Read archive documents, revisions, events, matters, timelines, relationships and search results. |
| Researcher | Viewer access plus enqueue mock analysis, inspect jobs, analyses, evidence and usage. |
| Reviewer | Researcher access plus inspect pending reviews, record approval or rejection and read review history. |
| Administrator | Reviewer access plus inspect service configuration status. Change role mappings and settings outside the HTTP API. |

There are no HTTP operations to modify historical source records, identity decisions, or confirmed relationships. Approval records a review of AI output. Source facts and analyst output have separate routes and data models. Analyses and jobs are shared within the research roles of one archive rather than individually owned.

## Start locally

```bash
python3 -m pip install -r requirements-api.txt
export PYTHONPATH=python-research
export QUANTLAB_OIDC_ISSUER='https://tenant.example/'
export QUANTLAB_OIDC_AUDIENCE='https://quantlab-api.example'
export QUANTLAB_OIDC_JWKS_URL='https://tenant.example/.well-known/jwks.json'
export QUANTLAB_API_ROLES='{"issuer-assigned-subject":"viewer"}'
python3 -m intelligence list --limit 1
python3 -m uvicorn intelligence.api:create_app --factory --host 127.0.0.1 --port 8766 --no-proxy-headers --no-access-log
```

The URLs and subject above are placeholders. Replace them with the configured identity provider's values. Initialize or migrate the intended archive using the CLI before running the API. The sample command initializes the default SQLite path. If using a custom path or PostgreSQL, select the same archive in both commands. A health probe works without a token. The API rejects protected requests until the issuer can provide a valid token for an allowlisted subject. Keep tokens out of URLs and logs.

| Variable | Purpose |
| --- | --- |
| `QUANTLAB_OIDC_ISSUER`, `QUANTLAB_OIDC_AUDIENCE`, `QUANTLAB_OIDC_JWKS_URL` | Exact trusted issuer, dedicated API audience and HTTPS key endpoint. |
| `QUANTLAB_API_ROLES` | JSON object mapping issuer-assigned subjects to roles. Defaults to an empty allowlist. |
| `QUANTLAB_API_ORIGINS` | Comma-separated explicit HTTP or HTTPS origins. Defaults to no cross-origin access. |
| `QUANTLAB_API_RATE_PER_MINUTE` | Per-peer fixed-window request limit, default 120. A process-wide limit is ten times that value. |
| `QUANTLAB_ARCHIVE_BACKEND` | Defaults to `sqlite`. Set `postgres` and install the optional PostgreSQL driver to use PostgreSQL. |
| `QUANTLAB_SQLITE_PATH` | SQLite archive file, default `data/intelligence.sqlite3`. |
| `QUANTLAB_POSTGRES_DSN` | PostgreSQL DSN when selected. Use secret configuration and TLS verification for remote connections. |

## Endpoint reference

All paths are relative to `/api/v1`. List endpoints accepting `limit` and `offset` default to 25 rows, with a maximum of 100. Search uses `q` and a maximum of 25 matches per result type.

| Method and path | Access and behavior |
| --- | --- |
| GET `/health`, `/ready`, `/version` | Public minimal probes and version information. Readiness checks the archive connection and key tables. |
| GET `/account` | Viewer. Verified subject and effective archive role. |
| GET `/archive/documents`, `/archive/documents/{id}/links` | Viewer. Paginated document browse with optional literal text filter `q` and exact `source` key. Links include matters, relationships and pending identity indicators. |
| GET `/admin/status` | Administrator. Non-secret runtime capabilities. |
| GET `/archive/search` | Viewer. Search the local archive by keyword. AI references are visible to research roles. |
| GET `/archive/documents/{id}`, `/archive/documents/{id}/revisions`, `/archive/documents/{id}/revisions/{revision}` | Viewer. Latest revision, revision list and exact revision. |
| GET `/archive/events`, `/archive/matters`, `/archive/matters/{id}/timeline`, `/archive/relationships/{id}` | Viewer. Existing lifecycle records. |
| POST `/ai/jobs` | Researcher. JSON with integer `document_id`, optional integer `revision` and optional `task` (`extract` or `compare`). Returns 202 and the idempotent mock job. |
| GET `/ai/jobs/{id}`, `/ai/analyses`, `/ai/analyses/{id}`, `/ai/analyses/{id}/evidence`, `/ai/usage` | Researcher. Status, analysis output, verified citation excerpts and usage. Known counts and charges are summarized separately from estimates. |
| GET `/ai/reviews/pending`, `/ai/analyses/{id}/reviews` | Reviewer. Pending work and recorded review history. |
| POST `/ai/analyses/{id}/reviews` | Reviewer. JSON with `outcome` (`approved` or `rejected`) and a nonblank `rationale`. |

Errors have an `error.code` and `error.message`. Protected routes require a bearer token. JSON mutation requests are limited to 16 KiB, and unknown body fields are rejected. Archived text and model output are returned as inert JSON, with no MIME sniffing and no caching. Frontends must render strings as text and treat provided links as untrusted.

The rate limiter is local to one process and uses the socket peer address. Configure distributed limits and an appropriate trusted proxy boundary before public access. Timeline and search materialization still depend on archive size. External identity-provider integration and production hosting have not been exercised.

## Test

Install the optional API dependencies and run the signed-token fixture tests. They use a temporary SQLite file. For the PostgreSQL workflow, install `requirements-postgres.txt` and set `QUANTLAB_TEST_POSTGRES_DSN` to a local test server with a role that can create disposable databases. See the [PostgreSQL setup](hosted_architecture.md#local-postgresql-setup-and-archive-import).

```bash
python3 -m unittest discover -s python-research/tests -p 'test_intelligence_api.py' -v
```

The authenticated `GET /api/v1/archive/overview` returns archive totals, recent archived retrievals and the latest revision ingestion timestamp. Research roles see job counts, and reviewers and administrators see the pending review total. Stored retrievals and revisions do not measure the success of a complete ingestion run.
