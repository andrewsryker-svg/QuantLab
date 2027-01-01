# QuantLab production deployment guide

> **Budget decision, December 20, 2026:** QuantLab has a strict $0/month, no-card requirement. The root `render.yaml` defines one Free Render web service, with Neon configured externally and optional, disabled scheduled processing through GitHub Actions. Use the [free hosting architecture](free_hosting_architecture.md) and [zero-cost operations runbook](zero_cost_operations.md) for actual configuration, setup, limits, backups and rollback. Sections 1 and 3–7 below describe the historical paid alternative from the previous milestone and are retained for reference only. The Auth0 configuration in section 2 remains applicable to the free service. No resources have been provisioned.

Preparation date: December 19, 2026. Reviewed release: `3cf85eb50a0e74c54d41a9e8f149625734931690` on `main`, which contains the passing Linux image rehearsal commit `c6d6fbe`. PR #1 is merged and local main was fast-forwarded to origin/main. The [main-branch Linux rehearsal](https://github.com/andrewsryker-svg/QuantLab/actions/runs/50552363190) also passed in 2 minutes 4 seconds. This guide describes a future, separately authorized deployment. No Render resources, Auth0 tenant, paid services or production imports were created during preparation.

**7R release gate (December 20, 2026).** QuantLab's GitHub repository is public and the revised workflows use standard Linux runners. Hosted activation requires a successful run of the updated production-image rehearsal at 512 MiB RAM, 0.1 CPU, no swap and 64 tasks, including bounded worker recovery, restart and fault injection. Local suite success and the old merged Linux result do not establish this revision's resource behavior. See [verification scope](zero_cost_operations.md#verification-scope).

## Current zero-cost pilot procedure (7T, December 21, 2026)

PR #2 was owner-approved and merged into `main` at `4e324dcd86555277c6f3ccc42f81e297d39b7ea8`. Local `main` was fast-forwarded to `origin/main`; the merged tree exactly matches the reviewed head `3e52c85`. The [PR rehearsal](https://github.com/andrewsryker-svg/QuantLab/actions/runs/50704821315) passed with 512 MiB, 0.1 CPU, zero swap and 64 tasks, no OOM kills and 90.7 MiB peak memory on synthetic workloads. The [merged main rehearsal](https://github.com/andrewsryker-svg/QuantLab/actions/runs/50832237206) also passed in 2 minutes 59 seconds with the same cgroup limits, zero OOM kills and a synthetic web-container peak of 95,932,416 bytes (91.5 MiB). All 153 local Python tests passed after the merge, including the independent Statsmodels reference and PostgreSQL logical backup/restore. The disposable local PostgreSQL TLS test accepted a trusted certificate, rejected a wrong hostname and unrelated CA, and verified a restricted web login could enqueue and review while source writes, deletions, DDL and direct analysis inserts were denied. The [hosted pilot checklist](hosted_pilot_checklist.md) is the operator checklist for future setup. Account creation and activation require separate authorization.

1. Confirm the current main rehearsal passed and record the release SHA. Review the $0 plans and cardless account eligibility for all three providers. Use GitHub's standard public-repository runners and keep the background enable variable absent or `false`. If any provider requests a card, paid upgrade, paid trial or purchased domain, stop.
2. Create a dedicated Neon Free database only after approval. Select a direct endpoint in a nearby region, initialize the schema once as the owner using `python -m intelligence.pilot init`, and verify it twice. Keep the owner credential offline. Create a restricted runtime web login with the tested grants in the checklist. The separate background login and GitHub secret are deferred. Use `sslmode=verify-full` with trusted CA roots; reject pooler endpoints and weaker SSL modes. Check real connection latency, quota and connection ceilings before opening access.
3. Create an Auth0 Free SPA and RS256 custom API using section 2 and the checklist. Use the default tenant hostname, a distinct audience, Authorization Code with PKCE and rotating refresh tokens. Restrict public signups and map explicitly approved Auth0 subjects on the server. Leave the allowlist empty until the users are verified. No client secret goes into the browser or source code.
4. Inspect the current `render.yaml` create preview. It defines exactly one Free Docker web service, one instance, automatic deploys off, `/api/v1/health` and no database, worker, cron, disk or pre-deploy command. Select the approved release SHA and the assigned `onrender.com` origin. Populate the web environment from the checklist. Initialize Neon privately before deploying; do not run migrations as a web startup hook. Register the exact final Auth0 callback and logout URLs before testing sign-in. No paid resources are needed.
5. **Market data gate:** keep `QUANTLAB_FETCH_FRENCH_DATA=0` and leave `QUANTLAB_MARKET_DATA_DIR` unset. The official [French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html) expressly prohibits redistribution, including through distributed software, while permitting academic-style analysis and figures. All three downloaded snapshots and row-level series remain local. The first hosted demo uses the C++ simulation and empty intelligence archive. Do not package or fetch French data on Render, link raw snapshots through an API, or present synthetic fixtures as French data. Future synthetic or expressly licensed historical datasets need accurate provenance labeling and review before hosting.
6. Verify free compute selection, $0 preview, no payment method, environment settings, and the single instance before any approved deployment. Check health, manually check readiness, production static assets, exact origin, HTTPS, no fixture authentication, valid invite-only login, role checks and logout. Run a small seeded simulation and confirm the historical-data unavailable state. Test database sleep/reconnection, service restart, empty archive persistence and measured CPU, memory and quotas without keepalive traffic. The local and Linux tests use isolated synthetic providers and do not establish hosted behavior.
7. Rehearse an encrypted local export/restore using a disposable database, document actual Neon recovery and quota behavior, and establish cost and data-growth checks. Leave scheduled ingestion disabled and live AI unavailable. Only after a separate authorized later milestone should any actual archive be imported or processing enabled. Rollback instructions and all verification steps are in the checklist.

The prior paid topology below is retained for historical context only. Current operator instructions are the seven steps above and the linked checklist.

Milestone 7U adds a mandatory hosted startup configuration check and an offline [deployment preflight](zero_cost_operations.md#offline-deployment-gate). Use `.env.example` for the exact web-service variable names. Store actual credentials in provider dashboards, require `verify-full` with an appropriate trusted CA, set hosted limits to `true`, and use an exact HTTPS Auth0 issuer and its same-origin discovery JWKS URL. The production image rejects historical dataset downloads at build time. The revised Linux rehearsal must succeed before proceeding with provider setup. All provider choices remain contingent on a cardless $0 cost preview.

## 1. Original paid Render alternative (inactive)

The original paid Blueprint at the merged baseline proposed one region (Ohio), one web process, one mock worker, one cron job and a new, private PostgreSQL 17 database. Its configuration is historical; the current root Blueprint is free-only. The production app uses the existing C++ engine and FastAPI on the same HTTPS origin.

| Resource | Blueprint plan | Estimated monthly USD |
| --- | --- | ---: |
| Web | 0.5c-512mb | 7 |
| Background worker | 0.5c-512mb, one instance | 7 |
| Federal Register cron | 0.5c-512mb | 1 minimum |
| PostgreSQL | 0.1c-256mb, 1 GB disk | 6 compute |
| PostgreSQL storage | 1 GB | 0.30 |
| Auth0 | Free, if suitable for the pilot | 0 |
| Estimated recurring baseline | | 21.30 |

As checked December 19, Render lists PostgreSQL storage at $0.30/GB/month and cron compute at $0.00016 per active minute, subject to the $1 monthly minimum. Budget approximately $21–30/month for the initial pilot, subject to actual storage, bandwidth, workspace, identity features, restoration drills, taxes and billing terms. Auth0 advertises a free plan up to 25,000 monthly active users, subject to plan limits. There is no live model inference cost in this mock-backed pilot. Confirm the actual create preview, backup policy and resource limits before approving charges. The small web and database plans require capacity testing before wider use.

Sources: [Render pricing](https://render.com/pricing), [cron billing](https://render.com/docs/cronjobs), [Auth0 pricing](https://auth0.com/pricing).

## 2. Auth0 configuration (requires an account and separate authorization)

Use a dedicated US-region Auth0 tenant for this pilot and retain its assigned hostname. The tenant name, domain, application client ID and actual user identifiers must come from the owner's configured account. They are currently unknown. The proposed custom API identifier is `urn:quantlab:pilot-api`, a public logical identifier that does not depend on a domain. Confirm it is unique in the chosen tenant and use the same value everywhere. Auth0 requires an absolute URI for the identifier; it need not serve HTTP.

1. In Auth0 Dashboard → Applications → Applications, create an application named QuantLab Pilot, type Single Page Application. Use the public client ID and browser authorization code flow with PKCE. Set token endpoint authentication to None for the public SPA. Enable Authorization Code and Refresh Token grants, and enable refresh token rotation with a finite expiry. Do not embed a client secret.
2. Under Applications → APIs, create a custom API named QuantLab Pilot API with the exact selected identifier and RS256 signing. Enable Allow Offline Access. Use a short access-token expiry (for example, 15 minutes) appropriate for the pilot. The API expects JWT access tokens with the configured audience, issuer, subject and expiration. An ID token will not authorize API calls.
3. Confirm the final assigned Render hostname before configuring URLs. Define `APP_ORIGIN` as the exact HTTPS origin, with no trailing slash. For the root app, enter these values:

| Auth0 SPA field | Value |
| --- | --- |
| Allowed Callback URLs | APP_ORIGIN followed by `/` |
| Allowed Logout URLs | APP_ORIGIN followed by `/` |
| Allowed Web Origins | APP_ORIGIN |
| Allowed Origins (CORS) | Leave empty unless a separately verified integration requires an exact origin |
| Application type | Single Page Application |
| Token endpoint authentication | None |
| Refresh token rotation | Enabled |

4. Enable only intended login connections. For an invite-only pilot, create intended users through an authorized administrator and disable public signup on the enabled database connection. Enable available MFA and account protection, and record any plan limitations. Confirm each user's exact Auth0 `user_id` (the access token's `sub`), through Auth0 User Management. Public user signup, if inadvertently left on, must not grant application access.
5. Configure the server-side subject allowlist in Render. Auth0 role claims and frontend controls do not authorize QuantLab API operations. The existing API accepts one of these role strings per exact subject.

| Role | Operations |
| --- | --- |
| viewer | Read archive and asset metadata |
| researcher | Viewer plus quantitative operations, mock analysis enqueue and results |
| reviewer | Researcher plus human analysis review |
| administrator | All roles plus operational status |

Use `{}` as a safe empty map until the owner explicitly authorizes real subjects. The required format is a JSON object mapping exact subject strings to one of the four role names. Keep it in server environment settings. An unlisted but valid identity receives 403. Record reviewers by issuer-scoped verified subject. Start with the lowest necessary access and reload the app configuration when changing roles. Removing a mapped subject removes application access after the new process starts.

The browser uses Auth0 SPA SDK, memory-only tokens, refresh rotation and a cookie-dependent silent renewal fallback. A logout clears the app session and returns to the registered root URL. Existing JWTs remain valid until expiry unless access is removed server-side. Verify real browser behavior, including refresh and logout, before inviting users. [Auth0 SPA refresh configuration](https://support.auth0.com/center/s/article/How-to-Use-Refresh-Tokens-in-a-SPA) · [Allowed origins guidance](https://support.auth0.com/center/s/article/What-is-the-difference-between-Allowed-Origins-CORS-and-Allowed-Web-Origins)

### Owner configuration checklist

Populate the following in the provider dashboards when authorized. Keep an operator copy outside the repository. The identifier and resource labels are proposed settings; the remaining values must be obtained from the actual accounts.

- [ ] Auth0 tenant domain and exact discovery issuer.
- [ ] Auth0 application: QuantLab Pilot, Single Page Application, public client ID recorded.
- [ ] Auth0 custom API: QuantLab Pilot API, identifier `urn:quantlab:pilot-api` (confirm availability), RS256, short access-token lifetime and Allow Offline Access.
- [ ] Application grants: Authorization Code with PKCE and rotating Refresh Token; no client secret.
- [ ] Final Render HTTPS hostname; callback and logout set to that origin followed by `/`; web origin set to the same origin without trailing slash.
- [ ] Intended login connection, restricted signup, available MFA and owner account protections.
- [ ] Exact Auth0 subject(s) verified for the intended server-side roles; start with `{}` until approved.
- [ ] Real sign-in, renewal, logout, expired-token rejection, unmapped-user rejection and role tests.

## 3. Historical paid Render service variables (inactive)

Connect the approved repository and main branch to Render's Blueprint creation preview. Inspect all four resources and estimated costs. The Blueprint prompts for `sync: false` values. Do not accept the preview before provisioning has been approved. [Blueprint reference](https://render.com/docs/blueprint-spec)

| Variable | Service | Required value and handling |
| --- | --- | --- |
| QUANTLAB_POSTGRES_DSN | web, worker, cron | Generated by `fromDatabase.connectionString` for quantlab-pilot-db. Internal direct DSN. Secret, never put in Git, browser responses or logs. |
| QUANTLAB_PUBLIC_ORIGIN | web | Actual HTTPS origin, no trailing slash, path, query, fragment or port. Must match the Auth0 origins and Render health-check Host. |
| QUANTLAB_AUTH0_CLIENT_ID | web | Public client ID from SPA application. |
| QUANTLAB_OIDC_ISSUER | web | Exact issuer from Auth0 discovery, normally `https://<tenant-domain>/`, including trailing slash. |
| QUANTLAB_OIDC_JWKS_URL | web | Exact HTTPS JWKS URI from discovery, normally `https://<tenant-domain>/.well-known/jwks.json`. |
| QUANTLAB_OIDC_AUDIENCE | web | Exact custom API identifier. |
| QUANTLAB_API_ROLES | web | JSON subject-to-role mapping; begin with `{}` if users are not approved. |
| QUANTLAB_INGEST_START | cron | Approved first publication date, YYYY-MM-DD, not later than yesterday in America/New_York. Choose a small recent window. |
| QUANTLAB_PILOT_BACKGROUND_ENABLED | worker, cron | Blueprint sets `false` initially. Change to `true` separately per service after explicit approval and successful initialization and sign-in checks. |

Additional settings supplied by the platform or image:

- PORT: Render-managed listening port, default 10000. The Uvicorn entrypoint binds to 0.0.0.0 inside the container.
- PGSSLMODE=require: image default for encrypted private PostgreSQL connections. Render internal certificates are self-signed; hostname verification is not available on that internal path. Keep public database IP allowlist empty, all services in the same region, and use the direct DSN for session advisory locks.
- PYTHONPATH=/opt/quantlab/python-research, QUANTLAB_ENGINE=/opt/quantlab/bin/quantlab, PYTHONDONTWRITEBYTECODE=1, PYTHONUNBUFFERED=1, OPENBLAS_NUM_THREADS=1 and OMP_NUM_THREADS=1: set by image.
- QUANTLAB_API_RATE_PER_MINUTE: optional web setting, defaults to 120. Uvicorn process concurrency limit is 24. The hosted factory explicitly disables cross-origin API access, so leave QUANTLAB_API_ORIGINS unset.
- QUANTLAB_WEB_DIR: optional static asset directory, default /opt/quantlab/web.
- QUANTLAB_MARKET_DATA_DIR: optional path to approved read-only snapshots. The production image's QUANTLAB_FETCH_FRENCH_DATA build argument defaults to 0. Leave it off until rights and snapshot distribution are approved.

Hosted startup uses `Archive(postgres_dsn=..., initialize=False)` directly; QUANTLAB_ARCHIVE_BACKEND and QUANTLAB_SQLITE_PATH are for the local API/CLI and do not select hosted storage. No provider API key is required. Use the mock provider only. [Render database connectivity](https://render.com/docs/postgresql-creating-connecting)

## 4. Historical paid deployment sequence (inactive)

1. Verify the exact main SHA has a successful Linux rehearsal. Record the image digest and resolved Python dependency manifest for a reproducible rollback reference. Review the proposed monthly cost and approve it separately.
2. Prepare the Auth0 tenant/application/API and public settings above. Resolve the actual public hostname before activating the SPA URLs. Do not grant roles until identity is verified.
3. Create the Blueprint with the new Ohio PostgreSQL 17 database, 1 GB storage, private access only. Retain autoDeployTrigger off and one instance each for web and worker. Confirm deployment uses the approved revision. The revised Blueprint sets QUANTLAB_PILOT_BACKGROUND_ENABLED=false for the worker and cron. They can start concurrently but will log their disabled state without opening the archive; the worker waits for shutdown and the cron exits. The idle worker is still billed. Do not change either flag until the initializer finishes and readiness and login checks pass.
4. The web preDeployCommand is `python -m intelligence.pilot init`. It initializes the current archive schema and quantlab_pilot_state table. Run it from a private service context with the generated DSN if the predeploy step is unsuccessful. Inspect the structured archive_initialized event. The existing initializer checks schema version and does not perform arbitrary PostgreSQL upgrades.
5. Verify `/api/v1/health` returns 200, and `/api/v1/ready` returns 200 only when the database is reachable and both the archive and pilot state table are initialized. Review production static assets, `/config.json`, HTTPS, trusted Host and CSP. Unauthenticated protected calls should return 401. A valid unmapped principal should return 403.
6. From a verified invited account, test sign-in, refresh, logout, account role, viewer read permissions and blocked mutations. Test researcher and reviewer behavior with intended roles and one small seeded simulation. Verify the public HTML contains no fixture token form. Historical financial functions require approved French snapshots; their absence should produce the documented unavailable state.
7. Only after database and login checks and explicit approval, set QUANTLAB_PILOT_BACKGROUND_ENABLED=true in the Environment settings for the worker, then deploy that service. Confirm it acquires its lock and starts polling. Repeat for cron and verify its successful deploy before triggering a run. Render cron environment changes apply only after a successful deployment. Since the Blueprint defines the initial false value, a later Blueprint sync can reset the flag to false; recheck activation after every sync. For a durable enabled baseline, make a separately approved Blueprint revision reflecting the intended state. The worker command is `python -m intelligence.pilot worker`. It polls every 10 seconds, takes a session lock and processes queued mock jobs. The cron command is `python -m intelligence.pilot ingest`, running at 14:15 UTC daily (09:15 EST or 10:15 EDT). Ingestion handles at most seven publication dates through yesterday, rechecks two dates and advances its checkpoint only after all pages succeed. [Render cron environment changes](https://render.com/docs/cronjobs) · [Blueprint synchronization](https://render.com/docs/infrastructure-as-code)
8. Inspect worker heartbeat, job attempts and latest processed job through the administrator status endpoint. Run one bounded cron attempt and inspect its real source provenance and replay behavior. Submit a mock job and verify evidence, review and unchanged source history. Restart the web process and verify persistence. Observe a subsequent scheduled ingestion and worker activity while the Mac is off.
9. Confirm backup/restore procedure below before accepting a real archive or broad access. Record deployment ID, commit, public URL, database plan, backup window, status checks, measured resource use and actual billing forecast.

For the complete pilot operator details see [Render runbook](render_deployment.md) and [quantitative workspace](quantitative_workspace.md).

## 5. Historical paid database initialization, migration and backups

Initial deployment should use an empty archive. Do not copy development fixtures or historical archives. Before a future import, obtain approval identifying the exact source and target. Pause web writes, worker and cron and use a separate empty initialized PostgreSQL destination. Take a consistent SQLite schema-v3 backup using SQLite backup API or CLI; keep the original intact. Transfer the snapshot through a private authorized operator channel. With the private DSN provided as an environment secret, run:

```bash
python -m intelligence --backend postgres import-sqlite /secure/path/snapshot.sqlite3
python -m intelligence --backend postgres import-sqlite /secure/path/snapshot.sqlite3 --verify-only
```

The importer verifies counts and SHA-256 digests across all 20 archive tables, preserves response bytes and revision/review history and rolls back on mismatch. Save its report privately; verify sample source hashes and links before switching connections. Never apply the importer to a populated production destination to combine archives.

Render documents paid PostgreSQL point-in-time recovery (PITR), with a three-day Hobby window and seven days on Pro or higher. Verify the actual dashboard Recovery tab and retention for the selected plan. Create a logical export, retain it in approved encrypted storage, and rehearse restoration into a separate database. Obtain approval for any separately billed restore instance. Verify schema, representative document digests and review history against the source. Define retention and recovery time/point objectives with the owner. [Render recovery documentation](https://render.com/docs/postgresql-backups)

## 6. Historical paid rollback

- Keep automatic deployments off. For code failures, suspend cron and worker and stop new writes. For an orderly restart, set their activation flags to false and successfully deploy the disabled configuration before resuming other work; a saved cron setting without deployment will not stop runs using the prior deployed configuration. For an in-flight run, suspend/cancel through Render and verify it has stopped. If there is a previously successful, schema-compatible deployment, use the service's Deploys page to roll back to that artifact. Treat a first deployment with no previous working artifact as a stop-and-diagnose situation. Do not fall back to an unauthenticated local fixture.
- Recheck environment configuration and authentication after rollback. The web predeploy initializer must be compatible with the current database. For future schema changes, preserve a verified backup before a migration and ensure the older app can read the restored schema. A code rollback does not roll back persisted writes.
- For data corruption, select an approved restore point or logical export and restore to a separate PostgreSQL instance. Pause all writers, compare schema, source hashes, revision history and review records, and change all three services' DSNs in a coordinated cutover only after validation. Preserve the original database. Account for writes since the recovery point before resuming ingestion and the worker.
- After recovery, verify health/readiness, sign-in and roles, mock job status, worker lock ownership, cron checkpoint and source evidence. Resume one worker and cron only once the target is verified. Record incident and recovery results. [Render rollback documentation](https://render.com/docs/rollbacks)

## 7. Historical paid security and verification gates

Already implemented: RS256 JWT verification using exact issuer, audience and subject mapping; memory-only browser access tokens; no production fixture entry point; private PostgreSQL access; same-origin requests; trusted Host; CSP, HSTS, no-referrer and nosniff; process-local rate limits and 16 KiB mutation cap with 10-second body deadline; fixed C++ executable and bounded subprocess time; one mock worker; credential-sanitized service logs.

Outstanding before hosted acceptance:

- Real Auth0 tenant setup, verified origins, user provisioning, signup restrictions, MFA and real login/refresh/logout/rotation tests.
- Verify Render TLS termination, internal DB encryption, IP restriction, actual secret settings and credential rotation procedures. The Linux rehearsal disabled database TLS only inside its isolated Docker network; production uses PGSSLMODE=require.
- Production proxy and abuse limits, including readiness/health monitoring. Current peer-based limiter sees the proxy because forwarded headers are ignored; clients can share a rate bucket. Configure trusted edge protection or measured capacity controls before broad access. There is no distributed rate limit.
- Confirm public security headers and CSP do not interfere with real auth. Verify static assets, denial of unauthorized actions, no callback queries or credentials in host logs, and audit retrieval/analysis review provenance. Limit administrator access.
- Confirm actual PostgreSQL backup retention and a successful restore, resource headroom on the proposed small plans, data growth, cron and worker alerts. No hosted operations have been verified.

Without provisioning, the existing CI establishes Linux image build, C++ execution, dependency installation, disposable PostgreSQL and production entrypoint, static packaging, real test-JWKS HTTPS verification, role enforcement and representative quantitative/intelligence behavior. Local synthetic smoke and unit suites can be repeated. Actual tenant identity, hosted domain, private routing, production TLS, live scheduling, availability when the Mac is off, billing, real backup and French dataset permissions remain separate verification tasks. See [Linux rehearsal](linux_container_rehearsal.md).
