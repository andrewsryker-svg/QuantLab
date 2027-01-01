# QuantLab zero-cost hosting architecture

Reviewed December 20, 2026 against main `3cf85eb50a0e74c54d41a9e8f149625734931690` and the pending pilot hardening changes. This is a design and operating plan. Provider accounts, capacity and live integration have not been tested. The existing Linux rehearsal passed on the merged revision; it does not establish free-tier performance.

## Budget and recommended topology

The total service budget is **$0 per month**, with no payment method, paid trial, metered upgrade, purchased domain, live inference or automatic purchase. Stop setup if any provider requires payment verification. Quota exhaustion means delayed work, unavailable service or rejected writes. Retain local operation as the fallback. Reconfirm plan terms and billing settings before any future setup.

| Component | Selected plan | Monthly USD |
| --- | --- | ---: |
| Unified HTTPS frontend and API | Render Hobby, one Free Docker web service | 0 |
| Persistent archive | Neon Free, one PostgreSQL project | 0 |
| Identity | Auth0 Free, provider tenant hostname | 0 |
| Background tasks | GitHub Free, standard Linux Actions runners or local manual runs | 0 |
| Offline backup | Existing local disk, encrypted copy | 0 additional service fees |
| Deterministic mock analysis | Existing code | 0 |
| Total | Within these limits | **0** |

Existing internet access, hardware and electricity are assumed. This is a personal research pilot, with no guaranteed uptime or throughput. No paid resources are needed for its intended scale. Render account-specific verification and all dashboard selections remain unverified. If card verification is demanded, do not proceed. There is no guarantee that provider policies will remain unchanged.

```mermaid
flowchart LR
  B[Browser] -->|HTTPS| R[Render Free: FastAPI + static assets + C++]
  B -->|PKCE| A[Auth0 Free]
  R -->|Direct verified TLS| N[Neon Free PostgreSQL]
  G[GitHub Actions or local operator] -->|Bounded ingestion and mock jobs| N
  F[Federal Register API] --> G
  N -->|Manual pg_dump| L[Encrypted local backup]
```

The existing `Dockerfile` builds the static assets and C++ executable, installs Python numerical and API dependencies, and launches `intelligence.pilot:create_app` via Uvicorn as a non-root user. `pilot.py` serves `/config.json` and static files on the same origin as `/api/v1`. `web/auth.mjs` uses the SPA SDK with memory-only tokens and rotating refresh tokens. The production factory enforces trusted Host, has no cross-origin API configuration, and limits CSP connections to its own origin and the issuer. Keeping one origin avoids changes to these protections. `postgres.py` supports a direct external DSN and the pilot uses PostgreSQL session advisory locks. As of 7Q, `render.yaml` defines only the single Free web service with verified TLS and hosted limits. The paid Blueprint has been replaced. See [zero-cost operations](zero_cost_operations.md) for exact setup, workflow permissions and limits.

## Provider limits and payment policy

Figures are from provider documentation reviewed on the date above and must be rechecked at setup.

| Provider | Free allowance and operational behavior | Payment and quota handling |
| --- | --- | --- |
| Render | 0.1 CPU, 512 MB RAM, 750 running hours per workspace each month; Hobby includes 5 GB outbound traffic and 500 build minutes. Idle after 15 minutes; waking takes approximately a minute. Ephemeral filesystem. | Without a payment method, exhausted bandwidth suspends services and exhausted build minutes block new builds. Instance hours also suspend free services. With a payment method, bandwidth/build overages can be charged. Keep it absent. |
| Neon | 100 CU-hours, 1 GB storage and 5 GB network transfer per project per month (storage is a continuous cap); autoscaling up to 2 CU; idle compute sleeps after 5 minutes. | Permanent Free plan with no card. Compute or transfer exhaustion suspends access until reset, including exports. Storage cap causes writes to fail. Data remains present. |
| Auth0 | 25,000 monthly active users on Free; basic attack protection and standard SPA/API login. | No card at signup; custom domains require card verification, so use the default domain. Provider says exceeding MAU requires a paid plan; automatic hard-stop behavior is not established. Disable public signup and restrict to a few invited identities. Stop accepting new users before reaching the cap. |
| GitHub Actions | Standard hosted runners for public repositories are free. Private GitHub Free includes 500 MB storage and currently $12 of monthly compute allowance (approximately 2,000 standard Linux minutes at $0.006/min; check displayed allowance). | Use only standard runners. Without a valid billing method, quota exhaustion blocks extra use. Set applicable spend budgets to $0 with stop-usage enabled and verify no payment method. Keep repository visibility unchanged. |
| Cloudflare Pages (optional) | Static assets can be served free, with 500 builds/month, 20,000 files and 25 MiB per asset on Free. | Advertises cardless signup. Static-only option; skip Functions, Workers paid plans, custom-domain purchase and any billing setup. Exhausted build allowance prevents additional builds. It is not necessary for the selected architecture. |

Sources: [Render free services](https://render.com/docs/free), [Render compute](https://render.com/docs/compute-plans), [Render pricing](https://render.com/pricing), [Render build minutes](https://render.com/docs/build-pipeline), [Render billing FAQ](https://render.com/docs/faq), [Neon pricing](https://neon.com/pricing), [Auth0 pricing](https://auth0.com/pricing), [Auth0 FAQ](https://auth0.com/faq), [GitHub allowances](https://docs.github.com/en/billing/reference/product-usage-included), [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions), [Actions runner pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing), [Pages signup](https://www.cloudflare.com/products/pages/), [Pages limits](https://developers.cloudflare.com/pages/platform/limits/), [Pages routing](https://developers.cloudflare.com/pages/functions/routing/).

Render can suspend a free web service for unusual outbound traffic, including access to external databases. Render Free PostgreSQL expires after 30 days and has no managed backups; free web disks are ephemeral. Free workers, cron and pre-deploy commands are unavailable. [Render free limitations](https://render.com/docs/free) and [deployment commands](https://render.com/docs/deploys).

Cloudflare Pages cannot execute the existing Python/SciPy/C++ container. Separating the static host would require a deliberately scoped API CORS allowlist, CSP changes, trusted API origin configuration, static `config.json`, Auth0 callback changes and cross-origin browser tests. Defer this unless measured static traffic warrants it.

## Feature coverage and resource budget

| Existing feature | Proposed operation and limitation |
| --- | --- |
| C++ Monte Carlo | Existing fixed executable and JSON interface. Hosted defaults permit 2,000 paths and 63 steps, with a 40-second request deadline. Local mode permits 20,000 and 252 via the dashboard, with a 45-second subprocess deadline. |
| Portfolio construction, risk statistics, CAPM/FF3/FF5, rolling regressions, attribution and chronological backtesting | Existing `dashboard_server.py` and `intelligence/quant_api.py`; require approved French portfolio/factor snapshots. Limit interactive scope initially and use local workflows for long samples if hosted performance is inadequate. |
| All four optimization objectives and efficient frontier, holdout comparisons | Existing SciPy engine and authenticated routes. Preserve objective/constraint semantics, test small asset counts first and use local execution for expensive frontiers. |
| Archive, policy research and review | PostgreSQL-backed API, evidence and review history. Start with recent dates only; stop ingestion before storage fills. |
| Mock AI | Enqueue through the existing authenticated API; process one job at a time in a bounded operator run. Review remains authenticated. |
| Authentication and roles | Existing signed RS256 access tokens, exact issuer/audience, subject allowlist, viewer/researcher/reviewer/administrator permissions. |

The image requires `QUANTLAB_FETCH_FRENCH_DATA=0` and rejects attempts to enable the former download step. Leave `QUANTLAB_MARKET_DATA_DIR` unset for the hosted pilot. The [official French Data Library usage statement](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html), reviewed December 21, 2026, permits academic-style analysis and figures but prohibits data redistribution, including in distributed software. Keep all three source archives and row-level series local; hosted historical functions will report unavailable while Monte Carlo remains independent. Independently generated synthetic history would require accurate synthetic provenance labeling before use. See [market data rights](hosted_pilot_checklist.md#e-market-data-rights-and-permitted-demo-scope). All algorithms and interfaces remain available locally.

The 7Q hosted profile shares one calculation slot and runs the existing calculations in an isolated subprocess with a Linux address-space cap and process-group deadline. The input validation, 16 KiB request-body limit, rate limiting and Uvicorn concurrency cap remain. Historical dates can be explicitly selected in the portfolio builder and are applied to all historical functions. Over-limit requests are rejected. The Linux rehearsal now specifies 512 MB and 0.1 CPU, but the current version has not run on Linux. Measure peak RSS, CPU time, payload sizes and latency before acceptance. The cap covers each process's virtual address space, not total service RSS, and the 512 MB container limit remains the ultimate ceiling. Archive query memory, numerical library imports and child processes require real measurement.

Neon 100 CU-hours is a compute-size-times-active-duration allowance (at 0.25 CU, about 400 active hours). Readiness polling and idle connections may keep compute awake; measure actual metrics, never send keepalive traffic to avoid sleep, and prefer a liveness health check to repeated database probing. Monitor connection and transaction lifetime. Use one Uvicorn process and direct DSNs to preserve session locks. Check actual `SHOW max_connections` and observed concurrent connections on the selected compute before inviting users. No assumed connection maximum or usable throughput is certified.

## Background processing design

For initial operation use local commands from the approved revision, with project dependencies and `PYTHONPATH=python-research`. Supply `QUANTLAB_POSTGRES_DSN` from a private environment, use `QUANTLAB_PILOT_BACKGROUND_ENABLED=true` only for an intentional run, and set `QUANTLAB_INGEST_START` to an approved recent date no later than yesterday in New York.

```sh
python -m intelligence.pilot ingest
python -m intelligence.pilot worker-once --max-jobs 1
```

Ingestion already locks its operation, processes at most seven publication dates, rechecks the latest two and advances the checkpoint after successful completion. Replaying a failed batch is safe by existing archive conventions. The new pilot `worker-once` takes the same worker lock as the continuous pilot worker, recovers interrupted mock jobs, processes at most the specified number of mock attempts (1–10), and exits without polling. Retries are deferred to later bounded invocations. Set `QUANTLAB_ARCHIVE_STORAGE_LIMIT_BYTES=700000000` to check approximate database size before each page and job; in-flight writes can increase size beyond that threshold. The old standalone CLI remains for local use and should not be run concurrently.

For Mac-independent operation, `.github/workflows/zero-cost-intelligence.yml` implements manual dispatch and daily schedule `15 14 * * *` UTC. It is disabled unless the explicit repository variable is true and shares a concurrency group. No workflow has run against a hosted database. Operational details:

- Use standard Ubuntu runners, approved default-branch code, minimal `contents: read` permission, a dedicated protected environment and a secret direct DSN. No privileged pull-request execution, no third-party secret exposure and no archive artifacts in Actions. Existing CI continues independently.
- The daily run performs one bounded ingestion and one mock attempt; manual dispatch chooses ingest, mock or both. Ten-minute job timeout and shorter command timeouts apply. At maximum 31 daily ten-minute jobs consume 310 runner minutes before any manual tasks or existing CI. Track actual shared allowance.
- The finite mock worker uses `WORKER_LOCK`, retry/recovery and mock-only provider mapping. The workflow concurrency group has cancellation disabled, plus database locks within each operation. A workflow concurrency group is not a durable queue; a skipped or canceled run is recovered by a later run. Do not run the continuous `pilot worker` as a cron substitute.
- Scheduled workflows can be delayed or dropped, run from the default branch and may be disabled after 60 days of public-repository inactivity. Inspect last successful date, pending jobs and provider usage manually. Trigger a manual bounded catch-up within quota after downtime. Avoid exposing database credentials or enabling billing to catch up.

See [GitHub scheduled events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

## Setup sequence (future authorization required)

1. Review provider Free plans, confirm no payment method or trial and no paid features. Confirm existing GitHub billing limits and repo access. Abort if any required service requires a card. Review the pending pilot hardening changes and verify the approved revision in Linux CI before deployment.
2. Create a dedicated Neon Free project in a nearby supported region, preferably PostgreSQL 17 if offered. Use the direct connection string without a `-pooler` hostname. Keep secrets outside Git. Use `sslmode=verify-full` and the trusted OS CA bundle (`sslrootcert=system` for compatible libpq or explicit OS CA file path). Test hostname/certificate rejection and connection latency using the pinned container dependencies. Use least privileges consistent with schema initialization and the existing archive operations; verify grants after initialization. [Neon TLS](https://neon.com/docs/connect/connect-securely).
3. Locally run `python -m intelligence.pilot init` with `PYTHONPATH=python-research` and the new secret DSN once. This creates the archive and pilot state; repeating initialization validates the version. Keep the database empty until authorized recent ingestion. Free Render has no pre-deploy command, so this separate initialization is necessary. Do not put a DSN in a Docker build argument.
4. Create Auth0 Free SPA and custom API using the [Auth0 checklist](production_deployment_guide.md#2-auth0-configuration-requires-an-account-and-separate-authorization). Use RS256, exact API audience `urn:quantlab:pilot-api` if available, Authorization Code with PKCE, public client with no secret, rotating refresh tokens and Allow Offline Access. Restrict signup and invite intended users only; use available account security features within Free. Use the default tenant domain. Once Render assigns the actual HTTPS hostname, set callback/logout to its root URL with trailing slash and web origin to the exact origin without trailing slash.
5. Inspect the revised single-service `render.yaml` Blueprint preview or create its exact equivalent as one standalone Render web service. Choose approved Git branch, Docker runtime, root Dockerfile, Free compute in Hobby workspace, one instance, auto-deploy off. Use Docker CMD as-is, no pre-deploy command, and `/api/v1/health` as liveness health check after confirming Render's Host header matches trusted Host. Perform `/api/v1/ready` manually for database health. Select the assigned `onrender.com` hostname.
6. Set the following environment variables in the web service. `QUANTLAB_POSTGRES_DSN` is the verified TLS direct secret. `QUANTLAB_PUBLIC_ORIGIN` is the actual HTTPS origin without trailing slash; `QUANTLAB_AUTH0_CLIENT_ID`, `QUANTLAB_OIDC_ISSUER`, `QUANTLAB_OIDC_JWKS_URL`, and `QUANTLAB_OIDC_AUDIENCE` come from Auth0 SPA/API/discovery; `QUANTLAB_API_ROLES` starts as `{}` and then maps exact verified Auth0 subjects to approved roles. Optionally set `QUANTLAB_API_RATE_PER_MINUTE` after measurement. Leave CORS disabled and fixture authentication unused. `PORT`, binary and asset paths and numerical thread settings are supplied by the platform or image. Do not set any paid model credentials. Keep build argument `QUANTLAB_FETCH_FRENCH_DATA=0` pending data rights approval.
7. Check the final plan and cost preview before activation. Verify health and ready, login/renew/logout, 401 and 403 behavior, server-side role checks, CSP, no fixture token form, and representative small simulation and archive calls. Exercise historical research only with approved data. Record cold and warm timing and inspect resource metrics. Confirm persistence across sleep/restart without writing anything to the ephemeral archive filesystem.
8. Run the manual background commands after approval for initial intake. Verify checkpoint, evidence hashes and mock review. Configure the implemented Actions workflow with the dedicated role and enable it only after the local and Linux gates and separate authorization. Observe a daily run with the Mac off. Monitor budgets and export backups regularly.

## Persistence, backup and rollback

Neon storage persists across compute sleep and monthly compute suspension. The Free plan currently provides six hours of restore history (up to 1 GB of changes) and one manual snapshot. This is limited recovery, not independent long-term backup. At most weekly and before any schema change, pause background operations and take an encrypted logical backup on the owner's existing disk. Check storage, compute and network usage first; a database at its compute or egress limit may not permit even an export until reset.

Use local PostgreSQL client tooling compatible with the database server version. Keep credentials in a private environment or protected password file, and the destination outside the repository. With `PGHOST`, `PGDATABASE`, `PGUSER`, `PGSSLMODE=verify-full`, `PGSSLROOTCERT` and credentials configured securely, run `pg_dump --format=custom --no-owner --no-acl --file /private/approved/path/quantlab.dump`. Compute a SHA-256 checksum. Verify restoration using `pg_restore --exit-on-error --no-owner --no-acl --dbname <empty-local-test-db> /private/approved/path/quantlab.dump` targeting a disposable local PostgreSQL instance, never the live source. Compare counts, archive digests, exact response bytes, revisions, identity and review decisions, job state and pilot checkpoints. Keep multiple dated encrypted copies on existing storage. Never commit backup contents or expose them as public CI artifacts.

Monitor `pg_database_size(current_database())` and provider storage usage (which may differ), immediately pause ingestion at a conservative 70% of the provider cap, and inspect monthly compute/transfer counters at 70% as well. These are proposed operator thresholds, not automatic guards. Avoid destructive pruning of the append-only archive. Export before caps are exhausted, pause new work, and operate locally if sustained growth makes the Free database unsuitable.

For rollback disable scheduled Actions, cancel active background jobs only with subsequent recovery checks, pause new writes and use a previously validated schema-compatible free deployment if available. If the service cannot safely roll back, suspend it and continue locally. Restore to an empty local database, verify hashes/state and preserve the original. Repoint hosted DSNs only after separate approval and capacity verification. Reassess any writes since the backup before resuming. No upgrade or paid restore is part of this procedure.

## Remaining work before a hosted pilot

**7T status (December 21, 2026):** PR #2 and merged `main` (`4e324dc`) passed the constrained Linux rehearsal. The main run verified 512 MiB, 0.1 CPU, no swap, 64 tasks and zero OOM kills. The measured peak was 91.5 MiB with synthetic inputs. The 7R pending-run notes below are historical. See the [current hosted pilot checklist](hosted_pilot_checklist.md) for the actual setup gates and explicit French data reuse restriction.

**Milestone 7R update (December 20, 2026).** `gh repo view` verified this repository is public with default branch `main`. Standard GitHub-hosted runners are free for public repositories. The private-repository allowances above remain relevant if visibility changes. The Linux CI workflow no longer uploads diagnostics or exports build caches. The updated rehearsal asserts actual cgroup-v2 limits of 512 MiB, 0.1 CPU, zero swap and 64 tasks, checks OOM events, and reports peak memory. It exercises bounded mock recovery, database outage/reconnect, application restart and fault profiles for calculation timeout and address-space failure. See [zero-cost operations](zero_cost_operations.md#verification-scope) for exact checks and results. Docker is unavailable locally, and this revision has not been pushed, so the new Linux run remains pending.

- Account-specific cardless eligibility, billing/overage behavior and actual plan selection remain unverified, especially Render verification and Auth0 quota enforcement. If a required feature demands billing, stay local.
- Rehearse Linux resource limits and real Neon TLS, latency, readiness, connection use, quota growth and restore. Auth0 real login and roles require actual tenant configuration. Verify browser and provider logging redacts sensitive values, restrict secret access, and check abuse handling (existing process-local rate limiter can group all proxied clients).
- Configure and verify the bounded locked mock worker workflow against the actual free database. Until hosted verification, use manual commands with one active operator. No historical archive imports or live AI.
- The source explicitly prohibits redistribution of the French snapshots. Keep historical data local and pursue a clearly labeled independent synthetic or expressly licensed data source only in a future milestone. Expensive workloads may stay local permanently. Always-on availability and guaranteed throughput are unreasonable on these free plans. A small cardless research demo is plausible, but the complete hosted acceptance criteria are unverified.
