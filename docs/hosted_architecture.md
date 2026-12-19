# QuantLab hosted architecture

Planning baseline: `df4a0eed55a3797f0dd077eaa89826ad25feb8a2`. Indicative USD pricing snapshot: December 12, 2026, Eastern time. This design has not been deployed.

## Recommended topology

Start with one region on Render. Serve the existing browser assets and a small Python ASGI API from one paid web service. Use paid managed PostgreSQL on its private network. Run one ingestion cron and one dedicated analysis worker. A managed OIDC login supplies identity. Start with a public login page and invite-only access to the application. Cloud jobs run from versioned images against cloud storage, so the Mac can stay off.

```mermaid
flowchart LR
    Browser -->|HTTPS| Website["Website and API"]
    Website <-->|Login| IdP["Managed OIDC"]
    Website --> DB[("Private PostgreSQL")]
    Scheduler --> Ingest["Ingestion cron"]
    Ingest --> Source["Federal Register"]
    Ingest --> DB
    Worker["Analysis worker"] --> DB
    Worker -.->|Optional live inference| Provider["Model API"]
    DB --> Backup["Encrypted backup destination"]
    Website --> Monitoring
    Ingest --> Monitoring
    Worker --> Monitoring
```

The existing Python CLI covers archive ingestion, identity review, policy relationships, search, and analysis. Federal Register ingestion already bounds response size and follows validated pagination with retries. Preserve raw response bytes, cursors, revisions, and evidentiary links. SQLite migrations currently reach v3. The analysis queue stores jobs, attempts and reviews and uses `BEGIN IMMEDIATE` with a global running-job check and explicit interrupted-job recovery. The only provider is the deterministic mock.

The existing dashboard server binds to loopback and invokes the C++ executable through a subprocess. Reuse HTML and tested research functions behind authenticated, bounded API operations. Package the C++20 executable in the Linux image only for features that need it. Keep the pinned NumPy and SciPy research dependencies in the relevant image or dependency group. Gate expensive simulations behind quotas and a separate bounded execution path if enabled. Keep the local dashboard, CLI and SQLite workflow available.

The initial API needs paginated archive and relationship reads, search and timelines, analysis inspection, and authenticated reviewer actions. Keep import, migration, raw job recovery and bulk backfill as operator tools. Expose restricted evidence through an authorized endpoint with size and content-type controls. The web process should enqueue work and return a job ID rather than hold a request open during inference.

## Hosting comparison

Monthly figures are planning ranges, excluding taxes, domain registration, paid identity plans, inference, and unusual egress or backup growth. Assume low traffic in a US region, one database, one worker, and a few GB of archive data. The capable case increases CPU, memory, archive size, or throughput. It does not imply a high-availability database.

| Approach | Development | Small continuous | Additional capacity |
| --- | ---: | ---: | ---: |
| Render web, Postgres, cron and worker | $0 disposable preview, or about $14 with paid web, database and a short cron | $21–30 | $70–100 |
| Railway web, PostgreSQL service with volume, cron and worker | $5–10 paid development | $14–30 | $45–90 |
| Cloud Run service and scheduled jobs, Cloud Scheduler, Neon Postgres | $0–15 within development allowances | $25–50 | $70–130 |

- **Render.** The small baseline is $7 web + $6 entry PostgreSQL + $7 worker + $1 minimum for a short cron. The larger baseline is $25 web + $25 worker + $19 database + cron, before storage and overages. Verify sustained memory use before choosing the smallest database and raise the tier if needed. Cron runs are metered and terminate between runs. Free preview services and free database limits make them suitable for disposable development. Check the workspace bandwidth allowance and paid database storage and PITR window before launch. Keep credentials in Render environment settings with per-service access. Use external OIDC and export encrypted logical backups to independent storage. Deployment is straightforward with a common container and Render service definitions. Service definitions and private networking are platform-specific. [Pricing](https://render.com/pricing?trk=public_profile__reactions-text) · [Cron](https://render.com/docs/cronjobs) · [Backups and PITR](https://render.com/tutorials/postgres-on-render/backups-and-pitr) · [Free services](https://render.com/docs/free) · [Secrets](https://render.com/docs/configure-environment-variables)
- **Railway.** Use a single public web/API service, private PostgreSQL with a volume, a worker service, and a cron command that exits after each run. Hobby has a $5 usage floor and Pro a $20 floor, credited toward usage. With a 30-day month, the public service rates are about $10 per resident GB, $20 per average vCPU, $0.16 per volume GB, and $0.05 per GB of service egress. A sample small workload of 1.2 GB across services, 0.12 average vCPU, 5 GB volume and 5 GB egress totals about $15 on Hobby. A larger example with 4 GB, 0.6 vCPU, 25 GB volume and 30 GB egress totals about $58. Free credits, sleeping containers and small volumes limit continuous use. Use variables and private networking with external OIDC. Validate volume backup recovery alongside independent database exports and budget for database upkeep. Containers are portable, while service templates and volume recovery are platform-specific. [Rates and allowances](https://railway.com/pricing) · [Cron](https://docs.railway.com/cron-jobs) · [Volume backups](https://docs.railway.com/volumes/backups) · [Variables](https://docs.railway.com/variables)
- **Cloud Run + Neon.** Serve website and API on Cloud Run. Use two Cloud Scheduler triggers for ingestion and queue-drain jobs with bounded execution and authenticated invocations. Use Secret Manager and service identities, external OIDC for the application, and a TLS connection to Neon with a small pool. Illustrative Neon Launch compute at $0.106/CU-hour costs $19.08 for 180 CU-hours, plus $1.75 for 5 GB at $0.35/GB-month, before restore history and transfer. At 500 CU-hours and 20 GB the same components cost $60. A persistent worker or always-warm API increases Cloud Run compute. Development and small estimates rely on a scale-to-zero API, scheduled batches and available free allowances. Track egress across the two providers and watch database wake time. Budget backup storage, Neon restore history and Cloud Run logs. This option requires more IAM, billing, and networking setup. The container and PostgreSQL data remain portable. [Cloud Run pricing](https://cloud.google.com/run/pricing) · [Cloud Scheduler pricing](https://cloud.google.com/scheduler/pricing) · [Secret Manager](https://cloud.google.com/secret-manager/docs/overview) · [Neon rates and restore limits](https://neon.com/pricing)

Use Render for the first continuous pilot because it keeps the database, web service, worker and cron in one operational dashboard. Budget $21–30 per month for hosting, then add inference and any selected auth, backup or observability subscriptions. Check region, billing and plan availability before authorizing provisioning.

In the Render estimate, the Hobby workspace includes 5 GB of monthly bandwidth with $0.15 per GB thereafter. Paid database storage beyond the included 1 GB is listed at $0.30 per GB per month. In the Cloud Run estimate, compute and job invocation costs vary with runtime and region. Cloud Scheduler has three free jobs per billing account and charges $0.10 per job per month thereafter. Neon Free lists 100 CU-hours and 1 GB of database storage per project with a short restore window. Neon Launch lists 500 GB of included egress and a configurable restore window of up to seven days with separate history charges. [Render allowances](https://render.com/pricing?sid=93834062-7fa6-44c4-b876-6d727f14cebd) · [Cloud Run pricing](https://cloud.google.com/run/pricing) · [Cloud Scheduler](https://cloud.google.com/scheduler/pricing) · [Neon pricing](https://neon.com/pricing)

## Model costs and rollout

Keep mock mode for development. Evaluate GPT-5.4 mini first for extraction and GPT-5.4 for selected comparisons. Benchmark Claude Haiku and Sonnet as alternatives using the same archived examples and reviewer rubric. Choose by evidence validity, extraction quality, latency and unit cost. Pin a model version when available. The current adapter interface already separates provider configuration, usage, estimated cost and reported charges.

Illustrative standard uncached text prices per million input/output tokens are $0.75/$4.50 for GPT-5.4 mini, $2.50/$15 for GPT-5.4 at short context, $1/$5 for Claude Haiku 4.5, and $3/$15 for Claude Sonnet 4.6. Verify availability and prices before enabling. GPT-5.4 mini advertises a 400K context window, but the initial request budget should stay small. Include instructions, schema, evidence, and any billed reasoning tokens in estimates. [OpenAI model and limits](https://developers.openai.com/api/docs/models/gpt-5.4-mini) · [OpenAI pricing](https://developers.openai.com/api/docs/pricing) · [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)

| Monthly extraction jobs | All mini | 90% mini, 10% GPT-5.4 | All Haiku 4.5 |
| ---: | ---: | ---: | ---: |
| 1,000 | $7.20 | $8.88 | $9.00 |
| 5,000 | $36.00 | $44.40 | $45.00 |
| 20,000 | $144.00 | $177.60 | $180.00 |

Each call assumes 6,000 input and 600 output tokens. Formula: calls × (input tokens × input rate + output tokens × output rate) / 1,000,000. Larger comparisons, retries, taxes and optional features are excluded. Add a 25% planning buffer pending measured usage. Start with daily spend and concurrency caps in the app, token reservations before requests, provider budget alerts, and a kill switch. Use the account's actual request and token limits. Back off with jitter on transient errors and respect Retry-After. Permanent validation or authorization errors require review. Keep attempted, reported and reconciled charges distinct, since a timeout can occur after the provider has accepted the request. Live inference, billing and adapter compatibility remain unverified.

## Database, jobs and operations

### Local PostgreSQL setup and archive import

Milestone 7E shares archive, policy, review and queue logic between the SQLite and PostgreSQL backends. SQLite remains the default. PostgreSQL uses Psycopg 3, a dedicated UTF-8 database, and a version marker. The adapter handles parameter binding, generated identities, byte storage and transaction differences. Its transaction-scoped advisory lock serializes writes from cooperating QuantLab processes. The AI worker still uses the single-running-job policy and explicit interruption recovery. This milestone does not add job leases, multiple production workers, a connection pool or a hosted service.

Create a dedicated empty local database using your PostgreSQL tools. The account used for initial setup and import must be able to create tables and restart identity sequences in that database. Set `QUANTLAB_POSTGRES_DSN` in your shell using your credential manager or PostgreSQL client configuration. Credentials are not passed in CLI arguments. Use TLS with certificate verification for remote database connections. Use a dedicated database and keep its `public` schema writable only by trusted roles. An initialized database can be opened by a role with access to the version marker and the grants needed for its operations.

```bash
python3 -m pip install -r requirements-postgres.txt
export PYTHONPATH=python-research
python3 -m intelligence --db data/intelligence.sqlite3 list
python3 -m intelligence --backend postgres import-sqlite /path/to/archive-v3.sqlite3 > migration-report.json
python3 -m intelligence --backend postgres import-sqlite /path/to/archive-v3.sqlite3 --verify-only
QUANTLAB_ARCHIVE_BACKEND=postgres python3 -m intelligence list
```

Use a consistent SQLite backup, made with the SQLite backup API or the SQLite CLI's `.backup` command. A plain file copy of a live WAL database can omit committed records. Use a schema v3 snapshot. If the archive is older, run the normal SQLite migration on a separate backup copy first. The importer opens the source read-only and reads it in a single transaction. It copies all archive tables into an empty destination in dependency order, preserves supplied IDs and original text and bytes, and restarts generated identities above the imported IDs.

The JSON report includes source and destination row counts and SHA-256 digests for every table, including the BLOB contents. Stored response hashes are checked against the bytes. Timestamp and JSON columns are imported as text to preserve the original representation. Destination constraints and the report comparison run before commit. An interrupted copy rolls back imported rows and identity restarts. If a prior attempt committed, retrying verifies the exact copy and adds no archive rows. A divergent populated destination is rejected. After normal application writes, use a fresh destination to repeat a historical import. PostgreSQL cannot store literal NUL characters in text columns. An archive with such text will fail the import and roll back. The import also requires IDs that leave space for the next generated ID.

To run the real-server tests, install the optional driver and set `QUANTLAB_TEST_POSTGRES_DSN` to a local maintenance database using a role with `CREATEDB`. The tests create and drop only their own randomly named databases.

```bash
python3 -m unittest discover -s python-research/tests -p 'test_postgres_archive.py' -v
```

The test suite skips real PostgreSQL tests when the test DSN is absent. The verification report is generated against your actual destination by the import command.

### Future hosted operations

- Run schema upgrades with a dedicated role and use small, separate web and worker pools. Preserve serialized evidence and hashed bytes even when adding PostgreSQL search indexes. Close transactions before calling providers. Bind values as parameters and keep generated SQL identifiers within the archive schema.
- Import into a fresh database from a consistent SQLite snapshot. Preserve IDs, hashes, foreign keys, raw payloads, identity decisions and review histories. Reset generated ID sequences after import. Compare row counts, hash inventories and sampled timeline/review outputs. Rehearse restore and cutover before pausing the old writer. Keep the backup available for rollback before hosted writes begin. After cutover, preserve new hosted decisions when recovering.
- Replace the SQLite global claim with PostgreSQL transactions using row locks and `FOR UPDATE SKIP LOCKED` for queue candidates. Start with one configured worker. Before increasing parallelism, add database uniqueness for job identity and successful results, leases with expiry and heartbeats, a fencing token per attempt, and atomic finalization guarded by the current lease. A stale worker must be unable to publish results. Use bounded retries and dead-letter review. Provider calls are at-least-once on crash recovery unless the provider supports an applicable idempotency mechanism.
- Schedule incremental ingestion with overlap for amended records, a durable checkpoint updated after commit, and a per-source lock. Resume from the last committed page or bounded date window. Detect source throttling, missed runs and shape changes. Keep historical backfills operator-controlled and bounded.
- Authenticate with OIDC and server-side sessions using Secure, HttpOnly cookies and CSRF protection for mutations. Give readers, reviewers and operators distinct permissions. Record the authenticated actor ID and rationale for reviews. Use separate deployment environments, database roles and secrets. Restrict public access to the API and HTTPS, keep the database and worker private where practical, and enforce pagination, request budgets and user quotas.
- Treat archived content and model output as untrusted. Escape it in the UI and serve raw responses as data. Keep model tools disabled, use bounded context and structured response validation, and verify cited evidence. Require a reviewer to judge claims. Log IDs, timing and sanitized errors without prompt bodies, keys, or full response dumps. Use a provider only after checking data handling and retention terms.
- Start with exact response bytes in PostgreSQL for modest volume. Measure growth in response bodies, indexes, WAL and backups. Consider content-addressed object storage once it reduces measured operational cost. Preserve byte hashes and restore both layers together. Set explicit retention for logs and temporary jobs. Historical evidence and review records should survive routine cleanup.
- Monitor ingestion lag, queue age, retry exhaustion, worker heartbeat, API errors, DB utilization and spend. Proposed pilot targets are a 24-hour recovery point and recovery within four hours, subject to a timed restore rehearsal. Enable paid PITR where available, export encrypted logical backups off-platform, and run periodic restores into an isolated database with evidence hash checks.

## Identity provider selection

Auth0 is the pilot recommendation for hosted user management, PKCE, rotating refresh tokens and a dedicated RS256 API audience. Its Free plan was announced with up to 25,000 monthly active users. Clerk Hobby lists 50,000 monthly retained users and a fixed seven-day session. Its session-token and renewal profile needs separate integration. Supabase Free lists 50,000 monthly active users and pauses inactive projects. It supports PKCE and asymmetric JWKS, but the project issuer, algorithm and audience need separate evaluation. Self-hosted Keycloak supports OIDC, JWKS, PKCE and renewal, with infrastructure and operator costs. Confirm current plan limits before tenant selection. [Auth0 pricing](https://auth0.com/pricing) · [Clerk pricing](https://clerk.com/pricing) · [Supabase pricing](https://supabase.com/pricing) · [Keycloak](https://www.keycloak.org/)

The [Render pilot runbook](render_deployment.md) describes the prepared single-origin image, services, cost and operational gates.
