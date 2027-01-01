# QuantLab zero-cost operations

Milestone 7Q, December 20, 2026. The selected services have a $0 plan and require no purchases. Verify cardless eligibility and billing settings at account setup. No provider resources exist as part of this work. The [architecture and quota reference](free_hosting_architecture.md) records current provider terms, assumptions and the implications of exhausted quotas.

## Service configuration

- Single Render Hobby web service on Free compute as defined in `render.yaml`, Docker runtime, one instance, automatic deployments off, liveness `/api/v1/health`. Manually check `/api/v1/ready` for actual initialized database connectivity. No database, paid disk, cron or worker is created by the Blueprint. Confirm cost preview is $0; stop if a card is requested.
- One Neon Free project, preferably PostgreSQL 17, direct connection to a dedicated database using certificate and hostname verification. The external database holds archive data across Render restarts. Render's 15-minute idle sleep and approximately one-minute startup may delay requests. Never use artificial keepalive traffic. Use the provided hostname and a dedicated Auth0 Free tenant with the provided tenant domain.
- Auth0 SPA configuration, PKCE with rotating refresh tokens, custom API RS256 audience, exact callback and logout origins, server-side subject roles follow the [identity checklist](production_deployment_guide.md#2-auth0-configuration-requires-an-account-and-separate-authorization). Begin with `{}` for roles, then add the verified subject and the minimum required role. No public signup. Avoid paid features, custom domains requiring card verification and live AI.

### Required web environment

| Variable | Value |
| --- | --- |
| `QUANTLAB_POSTGRES_DSN` | Secret direct Neon DSN with `sslmode=verify-full`, no pooler |
| `QUANTLAB_PUBLIC_ORIGIN` | Actual assigned HTTPS origin, no trailing slash |
| `QUANTLAB_AUTH0_CLIENT_ID` | Actual SPA public client ID |
| `QUANTLAB_OIDC_ISSUER` | Exact Auth0 discovery issuer with trailing slash |
| `QUANTLAB_OIDC_JWKS_URL` | Exact discovery JWKS URL |
| `QUANTLAB_OIDC_AUDIENCE` | Exact custom API identifier |
| `QUANTLAB_API_ROLES` | JSON object mapping verified subjects to viewer, researcher, reviewer or administrator |
| `QUANTLAB_HOSTED_LIMITS` | `true` |
| `QUANTLAB_REQUIRE_VERIFIED_DB_TLS` | `true` |
| `PGSSLMODE` | `verify-full` |
| `PGSSLROOTCERT` | `/etc/ssl/certs/ca-certificates.crt` in image |

Supply the DSN privately; the database-opening checks reject an explicit weaker SSL mode and a Neon pooler hostname when verified TLS is enabled. Production TLS compatibility still requires a real provider check. The image defines the binary, Python and static paths. For the hosted pilot, leave `QUANTLAB_MARKET_DATA_DIR` unset and keep `QUANTLAB_FETCH_FRENCH_DATA=0`. The [French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html) prohibits redistribution of its data, including in distributed software. Historical endpoints may return 503; Monte Carlo does not depend on market data. Keep French snapshots local. See the [hosted pilot checklist](hosted_pilot_checklist.md) for tested non-owner web grants and future verification steps. Never write a persistent archive to the Render filesystem.

Free Render has no pre-deploy command. From an approved local checkout, install dependencies in the project venv, set the owner DSN and verified TLS settings privately, run `PYTHONPATH=python-research python -m intelligence.pilot init` and verify success. This initializes the archive and checkpoint table. Do not import a historical archive. Create the single free service only after owner approval, configure Auth0 after its hostname is known, and verify health, readiness, real login, role denial, logout, renewal, representative research, CSP and logs before authorizing background runs. Keep the original local archive intact.

## Offline deployment gate

From the project virtual environment, install the optional pinned YAML dependency, then run:

```sh
.venv/bin/python -m pip install -r requirements-deployment.txt
.venv/bin/python scripts/deployment_preflight.py
```

This checks the exact single free-service Blueprint, placeholder file, TLS and authentication configuration names, Docker entrypoint and data guards, Git exclusions and release-state warnings. No provider requests are made. Once the authorized operator has privately loaded actual settings, the optional `--runtime` flag validates their format and consistency without making network connections or displaying values. The actual web factory uses the same validation and fails startup on invalid required settings. It uses only the verified-token Auth0-compatible API, with four direct database connections at most per web process. Health checks do not need PostgreSQL; readiness and requests requiring the archive fail safely when the database is unavailable, and reconnect on subsequent requests. The web process cannot initialize the archive. Use the separate owner initialization step.

The `.env.example` file is a reference only. Put the DSN and subject-role map in the provider's private environment dashboard. Public SPA client ID, HTTPS origin, issuer, JWKS URL and API audience are configuration, not passwords. Keep the actual owner and background DSNs separate. The image now rejects nonzero French-data fetch build arguments. The rehearsal mounts synthetic data solely for isolated testing.

## Monthly cost and quota review

Reviewed December 22, 2026. Before any account creation or resource changes, confirm the live plan and checkout preview still show $0 with no card. Review usage weekly and before enabling any future processing. At approximately 75% of a free allowance, pause new workload and investigate. Never add a card, accept a trial with automatic conversion, upgrade or buy credits to restore capacity.

| Provider | Free allowance and response |
| --- | --- |
| Render | 750 shared instance hours per calendar month, plus workspace-specific included bandwidth and build minutes. It sleeps after 15 idle minutes and may take about a minute to wake. Review usage and billing dashboard; if quota is exhausted keep the service suspended until reset. Avoid keepalives and repeated builds. [Free limits](https://render.com/docs/free) |
| Neon | 100 CU-hours, 1 GB PostgreSQL storage, 5 GB public transfer per project per month for compute and transfer. Storage is continuous. Compute scales to zero after five idle minutes; first query may incur extra latency. Exhausted compute or transfer suspends access until reset; storage-increasing operations fail at the cap. Pause writes, retain verified backups locally and wait for reset rather than upgrading. [Neon plans](https://neon.com/docs/introduction/plans) |
| Auth0 | 25,000 MAUs on Free according to its current FAQ, with rate limits and feature restrictions. Disable public registration, monitor tenant usage, and keep the pilot owner-only. If access stops, pause the pilot and operate locally. [Auth0 FAQ](https://auth0.com/faq) |
| GitHub Actions | Standard hosted runners are free for public repositories. Check repository visibility and usage before running; private repositories have different limits. Keep the schedule disabled, avoid larger runners, and stop workflows when applicable quotas are reached. [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) |

Use the local encrypted backup and restore drill in this runbook before increasing archive usage, major configuration changes, or migrations. Never upload backups to Git or Actions. Provider plans, quotas and card requirements can change independently of source code; static preflight cannot guarantee future pricing or inspect account settings. A card request, nonzero cost preview, unexpected billing setting or changed free-tier terms blocks activation. Continue local research while access is suspended.

## GitHub Actions setup and permissions

The default-branch workflow `zero-cost-intelligence.yml` is intentionally gated by the repository Actions variable `QUANTLAB_FREE_BACKGROUND_ENABLED=true`. Review before enabling. Schedule `15 14 * * *` UTC runs once daily (09:15 EST / 10:15 EDT), with a ten-minute job ceiling; schedule may be delayed or skipped. Public inactive repositories may lose scheduling after 60 days. Manual workflow dispatch can request `ingest`, `mock` or `both`. Only the default branch is accepted. One concurrency group has cancellation disabled, and the archive uses advisory locks. Standard Linux runners, contents-read token, no persisted checkout credentials, no artifact uploads and no paid packages. Private-repository GitHub Free has 500 MB artifact storage and $12 included compute (approximately 2,000 standard Linux minutes at current rates). The schedule consumes at most 310 job minutes in a 31-day month, excluding CI/manual runs. Enforce no payment method and applicable $0 stop-usage budgets. See [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) and [runner rates](https://docs.github.com/en/billing/reference/actions-runner-pricing).

The workflow performs direct database operations. GitHub OIDC authentication to Auth0 would require new federation and a privileged ingestion API, which is unnecessary here. Instead use a dedicated, restricted PostgreSQL login `quantlab_background` with a securely generated password. Do not use the owner DSN, inherit owner/provider-superuser roles or grant membership to the web application's owner role. The existing schema must be initialized before running the grant script as its owner. Create the role via SQL/operator tools privately, with LOGIN, no superuser, no createdb, no createrole, no replication, and no role memberships. Grant only database CONNECT and the permissions in `scripts/ci/background-grants.sql`; inspect existing PUBLIC and inherited grants and revoke unintended privileges if required. The script permits archive reads, ingestion inserts and limited updates, mock queue processing, suggestions and pilot checkpoint writes. It excludes AI/identity/relationship review writes, deletes, schema creation and administrative API roles. Table-level grants still allow writes within ingestion tables if a secret is compromised, so restrict the environment, rotate its secret and audit changes. This is a dedicated database writer credential, not a user token.

Configure GitHub repository Settings → Environments → `quantlab-free-background` (restrict deployment to the default branch where supported on the plan). If required security controls are unavailable for the repository's plan, restrict operators and approved branch access, or use the local manual operation instead. In that environment set secret `QUANTLAB_BACKGROUND_POSTGRES_DSN` to the direct verified TLS DSN for the dedicated role. In Settings → Secrets and variables → Actions → Variables set `QUANTLAB_INGEST_START` to an approved small first publication date and `QUANTLAB_FREE_BACKGROUND_ENABLED` to `false` until activation is authorized. The workflow references these values without embedding credentials, and sets `PGSSLMODE=verify-full`, `PGSSLROOTCERT` and `QUANTLAB_ARCHIVE_STORAGE_LIMIT_BYTES=700000000` itself. Change the enable variable to true after verifying budget, grants and initialized database. Run a manual small batch before relying on the schedule. Any runner with access to the secret must be trusted; do not enable privileged PR jobs.

Ingestion processes at most seven publication dates per call up through yesterday in New York, overlaps the last two, preserves exact evidence bytes, and advances the checkpoint only after success. A replay may add retrieval observations without duplicating unchanged document revisions. Storage size is checked before each page write and before each mock attempt; the 700 MB threshold is a soft safety check, since page writes can grow usage and provider quotas measure differently. Use provider metrics for compute, egress, and storage, and disable runs at any 70% warning until reviewed. `worker-once` processes at most one attempt by default, recovers interrupted mock work under the worker lock, retries on a later invocation and exits even when the queue is empty. `--max-jobs` permits 1–10 attempts for manual use. Workflow process deadlines are 420s ingestion-only, 120s mock-only, or 360s ingestion plus 120s mock for both. Logs record events, dates, job IDs and statuses without credentials. On timeout inspect job status, verify prior worker has exited and replay the bounded commands. Advisory locks release on disconnect. Never run the standalone `ai-worker-once` concurrently with a pilot worker.

## Hosted quantitative limits

`QUANTLAB_HOSTED_LIMITS=true` enables the shared single calculation slot and a subprocess for each authenticated quantitative operation, including market metadata. Its process group is killed on deadline; the child sets `RLIMIT_AS` before imports and does not receive DSN or identity credentials. The Linux kernel and the Render container memory limit provide the final resource boundary. Memory applies per process, including inherited limit in the C++ executable, and is a virtual-address limit rather than a whole-service RSS guarantee. Linux verification is still necessary. On macOS, keep this profile disabled because its address-space limits differ; use the native local workflow.

| Environment variable (prefix `QUANTLAB_QUANT_MAX_`) | Default | Maximum configurable |
| --- | ---: | ---: |
| `PATHS` | 2,000 | 20,000 |
| `STEPS` | 63 | 252 |
| `ASSETS` | 8 | 25 |
| `FRONTIER_POINTS` | 8 | 50 |
| `OBSERVATIONS` | 3,000 | 5,000 |
| `ROLLING_WINDOWS` | 12 | 30 |
| `TIMEOUT_SECONDS` | 40 | 120 |
| `MEMORY_MB` | 320 | 384 |

Historical date range is explicit and inclusive, optional in the portfolio builder or API (`start_date`, `end_date`). Unspecified dates mean the complete snapshot. The observation cap restricts the selected return series, which also bounds VaR backtesting. Rolling count is checked without changing the existing rolling estimation window/step. Optimization accepts `frontier_points` (default 8, minimum 2). Inputs beyond the configured cap receive 422; busy operations 429; timeouts 504; process failures 503. The API never substitutes a shorter sample or partial frontier to satisfy a cap. The existing output presentation of attribution records is unchanged. The local dashboard and Python research scripts continue to use their original full capabilities and mathematical conventions. For expensive runs use `.venv/bin/python python-research/dashboard_server.py` and the loopback URL in its output. Build C++ with `cmake -S . -B build` and `cmake --build build` if necessary. Real historical and peak-memory performance on Render remains unverified.

## Backup and recovery

Neon Free currently includes six hours of restore history and one manual snapshot. The actual provider logical storage and network quotas are 1 GB and 5 GB per project; 100 CU-hours monthly. If compute or egress runs out, even exports can fail until the quota resets. Storage exhaustion blocks growth. Monitor metrics before reaching the limits. [Neon pricing](https://neon.com/pricing).

GitHub Actions artifacts are shared with CI, are metered by retained storage time, and their visibility depends on repository access. A public repository is inappropriate for unencrypted private data, and even encrypted large artifacts can consume the shared quota. A scheduled export also requires secret encryption-key management and consumes Neon transfer. Choose manual independent encrypted backups using the owner's existing encrypted disk or encrypted volume; never upload the dump or commit it. Use a dedicated owner-controlled backup account or connection and an approved PostgreSQL client matching the server version. Pause background tasks and new writes. Configure `PGHOST`, `PGDATABASE`, `PGUSER`, `PGSSLMODE=verify-full`, `PGSSLROOTCERT` and protected password file or other private credential mechanism. Use a private directory on the encrypted volume with restrictive access.

```sh
umask 077
pg_dump --format=custom --no-owner --no-acl --file "$BACKUP_DIR/quantlab.dump"
cd "$BACKUP_DIR"
shasum -a 256 quantlab.dump > quantlab.dump.sha256
shasum -a 256 -c quantlab.dump.sha256
```

Retain dated encrypted copies and a checksum file. Use a separate disposable **local** PostgreSQL database and local connection settings for the drill, not the source DSN. Verify checksum before restoring, then run `pg_restore --exit-on-error --no-owner --no-acl --dbname "$EMPTY_LOCAL_DB" "$BACKUP_DIR/quantlab.dump"`. Check row counts and deterministic digests of all 20 archive tables plus schema version and pilot checkpoint, including exact response bytes, identity decisions, legal relationships, AI attempts and review history. Grants/roles are excluded from the backup and must be recreated according to the runbook when moving hosts. The automated synthetic local test exercises export, checksum copy and full logical row digest comparison after restore; it is not an actual hosted backup or proof of encrypted-volume setup.

Rollback by disabling the repository enable variable and workflow, confirming no running background work, pausing hosted writes and selecting a reviewed schema-compatible free deployment. Keep the original DB intact; restore to a separate local database and verify before reconnecting with separately approved DSNs. If the free service is suspended, use local research and wait for the quota reset. Never switch to a paid plan, add a card or purchase storage to recover availability.

## Verification scope

The repository test suite covers restricted grants, bounded mock execution, replay and worker overlap, database readiness, explicit hosted request validation, shared slots, selected date limits and local logical export/restore when PostgreSQL clients are available. CI now runs its synthetic research smoke checks using a 512 MB / 0.1 CPU container and hosted request caps. Actual Linux workflow execution and hosted Render, Neon, Auth0, account billing configuration, TLS, real scheduling and full-size research latency remain acceptance gates. No real archive was imported or backed up during this milestone.

Local verification on December 20: 153 Python tests passed with no skips (including Statsmodels 0.14.4 numerical reference, disposable PostgreSQL 17.12, restricted login grants and synthetic `pg_dump`/`pg_restore` SHA-256 drill). C++ CTest passed 1/1, frontend unit tests passed 10/10, static packaging verified the pinned Auth0 SDK digest and actionlint passed both workflows. Tests used temporary local dependencies and clients. Docker was unavailable, and macOS rejected the Linux `RLIMIT_AS` configuration when exercised directly. The isolated hosted process must still pass the Linux rehearsal, including actual memory and deadline enforcement, before hosted activation.

### Milestone 7R production-constraint gate (December 20, 2026)

`gh repo view` verified QuantLab is public and its default branch is `main`. GitHub's standard hosted runners are free for public repositories. The private-plan allowances above only apply if repository visibility changes. The revised CI workflow removes artifact upload and build-cache export, retaining synthetic diagnostics in the normal action log. No production credentials are supplied to the container rehearsal, and the background workflow stays disabled until its explicit enable variable and separately authorized restricted secret are configured. The restricted role script now enumerates readable tables and permits original AI result inserts by column, excluding `parent_id` and review writes. Reapply grants only to a newly created dedicated role, with no inherited administrative permissions.

After separate authorization to push a reviewed branch, run the Linux container rehearsal on its pull request or manually dispatch the workflow on that revision. On a Linux Docker host, run `docker build --platform linux/amd64 -t quantlab:ci .` followed by `bash scripts/ci/rehearse-image.sh quantlab:ci /tmp/quantlab-rehearsal-logs`. The script requires cgroup v2 and GNU timeout. It asserts both Docker settings and actual web cgroups: 512 MiB RAM, 0.1 CPU, zero swap, 64 tasks and no OOM kills, and reports peak memory. The main profile retains the 40-second request deadline and 320 MiB child address-space cap. Separate deliberate fault profiles use a eight-second deadline with a stalled synthetic executable that writes a launch marker, and a 16 MiB address-space cap. The production entrypoint and HTTP checks run under identical container constraints. A 25-minute workflow timeout, 480-second probe cap, 120-second bounded worker deadline and 15-second interruption experiment bound execution time.

Synthetic checks cover startup, liveness/readiness, signed fixture JWKS authentication, role denial, static packaging, seeded C++ simulation, all four optimization objectives, CAPM/FF3/FF5 and oversized requests. Disposable PostgreSQL uses restricted ingestion, duplicate replay, competing locks, a killed durable mock claim and the real worker-once CLI. The second job must remain pending. Known source response SHA-256 and review history are checked after a real database outage, reconnection and app restart. Any failed assertion fails the rehearsal. No resource setting is relaxed to rescue a slow calculation. Database and identity diagnostic files stay on the ephemeral runner, and failure output contains only sanitized synthetic application and worker logs. No artifact or archive export is uploaded.

7R local results: 153/153 Python tests passed with zero skips, C++ build/CTest 1/1, frontend 10/10, pinned production static package and both actionlint checks passed. Native synthetic PostgreSQL tests also passed ingestion replay, competing locks, actual process termination after five seconds, bounded mock recovery, four optimization objectives and three factor-model research calculations. Native HTTP liveness remained 200 while a real disposable database was stopped and readiness returned 503; database reconnection and application restart preserved the source hash and reviewer decision. The first native JWKS attempt failed certificate verification with macOS's default trust context. The retest explicitly trusted the temporary synthetic CA, retaining certificate and hostname verification, and succeeded. Production authentication was not changed for this retest.

The Mac has no Docker/Podman/VM runtime available. No commit or push is authorized, so the updated Linux rehearsal has not actually run. The successful native checks do not measure Linux cgroups, child address-space exhaustion, the Render proxy/cold-start behavior, or Neon/Auth0 network/TLS and billing behavior. Hosted activation remains blocked pending successful Linux execution and explicit provider setup authorization.

### Milestone 7T merged-release verification

PR #2 was merged with explicit owner approval on December 21, 2026. Local `main` and `origin/main` matched `4e324dcd86555277c6f3ccc42f81e297d39b7ea8` before documentation edits. [Main Linux CI](https://github.com/andrewsryker-svg/QuantLab/actions/runs/50832237206) passed in 2m59s; the synthetic main web profile peaked at 95,932,416 bytes with zero OOM kills and all configured limits. The 153-test Python suite passed on merged main with zero skips. Disposable TLS tests accepted the trusted certificate and rejected wrong hostname and unrelated CA, and restricted web grants passed. This establishes local PostgreSQL and synthetic Linux behavior, not actual provider credentials, cold-start timing or hosted network reliability. The [hosted pilot checklist](hosted_pilot_checklist.md) supersedes earlier setup assumptions, including the explicit prohibition on distributing French Library source datasets. No provider resource or background workflow was activated.

### Milestone 7U provider-integration preparation (December 22, 2026)

Local verification passed 160 Python tests, zero skipped, including real disposable PostgreSQL, backup/restore, independent numerical references and seven new production configuration/preflight tests. CTest passed 1/1, frontend passed 10/10, the pinned static SDK build, workflow syntax and offline preflight passed. A separate native test using the revised rehearsal-generated database certificate successfully opened an encrypted connection, initialized twice, started the hosted app, checked health/readiness and rejected an unauthenticated admin request. Wrong hostname and absent trust anchor failed with sanitized errors. The revised Linux rehearsal has not run because Docker is unavailable locally and the changes are intentionally uncommitted. Before hosted provider configuration, run the updated rehearsal on an authorized release PR. No external service was provisioned and no expenditure was incurred.
