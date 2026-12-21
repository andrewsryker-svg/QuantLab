# Render intelligence pilot

> Historical paid pilot runbook, superseded by [zero-cost operations](zero_cost_operations.md). The current `render.yaml` contains only a Free web service. The paid service topology described below is retained for reference and must not be provisioned under QuantLab's $0 budget.

The Blueprint proposes one Ohio web service, one background worker, one Federal Register cron job and a private PostgreSQL 17 database. The web image serves the unified frontend and FastAPI from one HTTPS origin, including the quantitative workspace and its existing Python and C++ engine. The separate standalone dashboard remains available locally. Nothing in this guide requires a local service to stay running after a hosted pilot is verified.

## Provisioning and cost

Review [the Blueprint](../render.yaml) and the actual create preview before applying it. Use a Git revision containing all intended pilot changes and obtain approval before committing or pushing it. Select a new database and keep automatic deploys off. Set the named service variables through Render, never in tracked files. Provision the web service and run its pre-deploy initializer before triggering cron or expecting the worker to connect.

| Proposed resource | Compute and expected recurring cost |
| --- | --- |
| Web | 0.5 CPU, 512 MB, $7/month |
| Worker | One 0.5 CPU, 512 MB instance, $7/month |
| Cron | 0.5 CPU, 512 MB, $1/month minimum and metered by active runtime |
| PostgreSQL | 0.1 CPU, 256 MB, $6/month compute, 1 GB disk configured |

The compute estimate is **about $21/month** at the cron minimum. Budget up to $0.30/month for the configured disk if billed separately, plus applicable workspace, egress, tax and identity costs. Confirm actual checkout pricing, backup terms and limits before provisioning. Render lists logical exports and PITR for paid PostgreSQL. Externally stored exports can add storage or egress charges. Auth0 is a separate service and the pilot has no inference fee from the deterministic mock. [Render pricing](https://render.com/pricing) · [Cron billing and run limits](https://render.com/docs/cronjobs) · [Auth0 pricing](https://auth0.com/pricing)

## Settings and startup

- For the web service set `QUANTLAB_PUBLIC_ORIGIN` to the exact HTTPS origin with no trailing slash. Use the final Render subdomain unless a verified custom domain has been configured, because Render health checks send that hostname.
- Set `QUANTLAB_OIDC_ISSUER`, `QUANTLAB_OIDC_JWKS_URL`, `QUANTLAB_OIDC_AUDIENCE`, `QUANTLAB_AUTH0_CLIENT_ID`, and `QUANTLAB_API_ROLES`. Register the public origin plus `/` for Auth0 callback and logout, and the origin without the slash in Allowed Web Origins. Use a dedicated RS256 API audience, rotating refresh and offline access. Store only public SPA settings in browser responses.
- Render injects `QUANTLAB_POSTGRES_DSN` from the internal connection string for each process. Docker sets `PGSSLMODE=require` for encrypted private connections. Render internal certificates do not support hostname verification. Keep external access disabled and use the direct internal URL so session advisory locks stay bound to the same connection. [Render internal connections](https://render.com/docs/postgresql-creating-connecting)
- Set `QUANTLAB_INGEST_START` to the earliest desired publication date in ISO format. Start near the present for a small first run. The daily schedule is 14:15 UTC. Each run handles up to seven publication dates through yesterday in America/New_York. It rechecks two completed dates and advances the persistent checkpoint only after all pages succeed. Historical catch-up progresses in bounded steps. Long-delayed corrections outside the overlap require an explicit date-bounded operator backfill.
- The Blueprint starts the worker and cron with `QUANTLAB_PILOT_BACKGROUND_ENABLED=false`. They perform no database work until an operator explicitly sets the value to true and successfully deploys each service. The idle worker still incurs compute charges. Recheck the flag after a Blueprint sync. Existing local and CI invocations retain their default enabled behavior.
- The initializer `python -m intelligence.pilot init` creates or checks the archive schema and creates the pilot status table. `/api/v1/ready` checks the database, archive schema and pilot status table. `/api/v1/health` indicates the HTTP process is alive. Do not enable cron against a destination reserved for an approved import until the import and verification finish.

## Background work and failure recovery

The cron command uses the existing Federal Register pagination, retry, idempotency and provenance logic. Render serializes runs of a cron service. An additional PostgreSQL session lock rejects competing pilot invocations. A crash can leave completed pages archived without moving the checkpoint. Replay starts from the same bounded range and preserves revision history.

The worker polls every 10 seconds, accepts only the mock provider and takes an exclusive session lock. After acquiring that lock it recovers an interrupted claim using the archive's attempt limits. An overlapping worker exits before touching the queue. Keep the replica count at one and do not run the legacy CLI worker against the hosted queue. After a rollout confirm the replacement worker is running and posting fresh heartbeats. This is a single-worker pilot, with no multi-worker scheduling or fencing.

The administrator status endpoint includes worker heartbeat, ingestion checkpoint/outcome and recent succeeded or failed jobs. A stale status or stale checkpoint requires investigation even when HTTP readiness passes. Check Render logs for structured start, finish, lock skip and failure events. The API keeps its 16 KiB mutation cap and process-local limiter. Since forwarded headers are ignored, requests behind Render can share a rate bucket. HTTPS is terminated by Render, the app enforces the configured Host, and the browser API is same origin. Revisit rate limiting and load testing before opening broad access.

## Optional archive import with separate approval

1. Obtain explicit approval identifying the exact archive and target. Keep the source database in place. Use SQLite's backup command or API to create a consistent schema-v3 snapshot. Do not copy a live WAL database with a plain file copy.
2. Use a new, initialized PostgreSQL destination with all archive tables empty. Pause ingestion and the worker. Transfer only the approved snapshot through a secure operator channel to an environment on the private network. Never add it to Git or an image.
3. With the internal DSN already available as an environment secret, run `python -m intelligence --backend postgres import-sqlite /secure/path/snapshot.sqlite3`. Keep the 20-table digest report and rerun with `--verify-only` before resuming writers. A mismatch aborts the transaction. The pilot status table is separate from the archive tables.
4. Open the hosted workspace and verify representative documents, revision provenance, citations and review history before enabling ingestion. Retain the local original and the verified snapshot under the agreed retention policy.

## Backup verification and acceptance

In the actual database dashboard confirm PITR availability and the displayed retention window. Render documents a three-day window on Hobby and seven days on Pro or higher for applicable paid databases. Create a logical export and verify it can be restored into a separate database using the Render recovery workflow. Keep the original database available, pause writers for cutover, and compare archive counts and representative bytes or digests before switching. Backup availability and restoration cannot be signed off from a YAML file. [Render recovery and backups](https://render.com/docs/postgresql-backups)

After deployment verify HTTPS, unconfigured and expired sessions, Auth0 callback and logout, viewer/researcher/reviewer permissions, a real cron run and replay, a mock job and human review, and PostgreSQL persistence after restarting the web service. Then stop local processes and confirm a subsequent hosted cron run and hosted worker attempt. Record the URL, logs, cost preview and restore results. Local tests and the Blueprint alone do not satisfy these hosted checks.

The unified image now includes the [quantitative workspace](quantitative_workspace.md) and builds the C++ engine. Historical quantitative features require approved French Library snapshots. Review the optional data build argument in that guide before enabling it.
