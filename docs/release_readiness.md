# QuantLab release readiness

> Historical 7K audit. The paid deployment topology described below has been superseded by the [zero-cost operations runbook](zero_cost_operations.md). The merged baseline passed Linux CI, but the revised free-tier rehearsal must run again before hosted acceptance.

The 7D–7J working tree passed the local functional and integration checks below. It is ready for a Linux container rehearsal. Production release is gated on that rehearsal, real Auth0 authentication and Render operational verification. The audited baseline is `df4a0eed55a3797f0dd077eaa89826ad25feb8a2` on `main`. Local and remote-tracking refs matched. No files were staged, committed, pushed or deleted.

## Complete change inventory

Files that span milestones are listed once under their primary concern. Except for the five entries explicitly marked modified, all files in this inventory are untracked against the audited baseline.

| Milestone | Files and review |
| --- | --- |
| 7D hosted design | `docs/hosted_architecture.md`, `docs/deployment_roadmap.md`. Deployment sequencing and cost assumptions. |
| 7E PostgreSQL and import | `python-research/intelligence/postgres.py`, `import_archive.py`, `requirements-postgres.txt`, `python-research/tests/test_postgres_archive.py`, and modified `python-research/intelligence/storage.py` and `python-research/intelligence/__main__.py`. Optional adapter, explicit schema initialization and transactional snapshot verification. |
| 7F HTTP API | `python-research/intelligence/api.py`, `api_auth.py`, `python-research/tests/test_intelligence_api.py`, `requirements-api.txt`, `docs/api.md`. Authorization, lifecycle reads, AI review writes and usage. |
| 7G intelligence web | `web/app.mjs`, `client.mjs`, `index.html`, `style.css`, `dev_fixture.py`, `web/tests/client.test.mjs`, `docs/frontend.md`. Archive, timeline, research and review workflows. |
| 7H sign-in | `web/auth.mjs`, `start.mjs`, `fixture.mjs`, `config.json`, `build.sh`, `web/tests/auth.test.mjs`. Auth0 SPA boundary and isolated fixture. |
| 7I pilot | `.dockerignore`, `Dockerfile`, `render.yaml`, `python-research/intelligence/pilot.py`, `python-research/tests/test_render_pilot.py`, `docs/render_deployment.md`. Same-origin app, PostgreSQL, scheduled ingestion and one mock worker. |
| 7J unified quantitative research | Modified `python-research/dashboard.html` and `dashboard_server.py`. New `python-research/quantitative.mjs`, `quantitative-local.mjs`, `quantitative.css`, `python-research/intelligence/quant_api.py`, `python-research/tests/test_quant_api.py`, `web/quant-workspace.mjs`, `docs/quantitative_workspace.md`. Shared view code and existing numerical pipeline. |
| 7K hardening and cross-cutting docs | Modified `README.md` and new `docs/release_readiness.md`. The API body deadline, JWT prefilter, test coverage and runtime libraries were added in files listed above. |

The two browser entry points intentionally share one quantitative implementation. The localhost-only dashboard remains a compatibility entry point. The fixture is used for local testing, while the build copies an explicit production asset list. No raw archive, virtual environment, downloaded dataset or generated build output appears in the Git inventory.

## Results

| Check | Actual result |
| --- | --- |
| Full Python suite | 140 passed, zero skipped. Includes disposable PostgreSQL 17.12, SQLite, signed JWT test keys, numerical references and the locally built C++ executable. |
| Native C++ build and CTest | macOS AppleClang Release build, 1 of 1 passed. |
| JavaScript suite and frontend package | 10 passed. Production static packaging verified the pinned SDK tarball digest. |
| Optimization HTTP spot check | All four objectives converged with two real assets and 10%–90% bounds. All benchmark rows matched the holdout dates and observation count. The target solution matched the requested return within 1e-7. |
| French input snapshots | Both local ZIPs matched the SHA-256 in their existing manifests. |
| Render configuration and Git whitespace | YAML parsed locally and `git diff --check` passed. |
| Production Linux container | Build and execution not run. Docker, Podman and local container VM tooling are unavailable in the audit environment. |
| Auth0 / Render | Local provider-boundary and API fixture checks only. No tenant, cloud deployment or hosted backup was exercised. |

The quantitative tests cover C++ seed reproducibility and engine failures, portfolio construction and rebalancing, optimization and constraints, matched holdouts, risk and VaR/ES, CAPM/FF3/FF5 fits, rolling regressions and attribution. The release checks reused the existing analytical functions. The integration test compares direct runner results and HTTP output. Its blocked simulation case confirms that readiness still responds and a second simulation receives the busy response. Chronological holdout tests alter future data and assert unchanged training estimates and weights. See [research assumptions](quantitative_workspace.md) for the interpretation of historical metrics and simulation results.

The importer tests populated all 20 archive tables and compared per-table row counts and SHA-256 digests, including the original response bytes, revisions, timestamps, relationships and review history. They injected a failure after earlier tables had been written, checked rollback, retried the import, verified a matching replay and rejected a mismatched destination. Tests also verified database-aware readiness, absent SQLite startup behavior, queue ownership and interrupted worker recovery.

## Security and operational findings

FastAPI checks token signature, issuer, audience, expiry and subject and assigns roles from server configuration. Reviewer and administrator actions are covered by signed fixture tests. The review workflow preserves source facts and confirmed relationships. The 7K claim prefilter rejects obviously invalid tokens before fetching keys and still performs full cryptographic verification. Valid-looking tokens with unknown key IDs can still trigger refresh requests. Edge rate limits and live key rotation testing remain deployment work.

Mutations have a 16 KiB body cap and now have a 10-second total body-read deadline. The API suppresses backend exception details. Production uses exact host validation, same-origin requests, restrictive CSP, HSTS and no referrers. Render is expected to terminate HTTPS. Uvicorn ignores forwarded headers, so clients can share a process-local rate bucket behind a proxy. The cap is not distributed. Conduct public-edge abuse and latency testing before broader access.

The fixed C++ binary and validated argument vector use no shell. Simulation and historical jobs have independent concurrency slots, and simulations time out after 45 seconds. Historical work has no separate worker or hard compute deadline. PostgreSQL takes a connection per request and uses advisory locks for writes and overlap protection. The production entry point requires the configured PostgreSQL DSN. The API does not create an archive on a readiness check. The worker remains single-instance and mock-only.

The image now explicitly installs the C++ runtime libraries in its final stage. It builds and tests C++ in the compiler stage and installs NumPy/SciPy pins in the runtime stage. The image, shared libraries and Python dependencies still require an actual Linux execution test. Python API/PostgreSQL dependencies use compatible version ranges and the base image tag floats. Record the successful image digest and dependency manifest before promotion. Pin the exact resolved inputs for reproducible rebuilds.

## Release gates

1. Build and smoke-test the Linux image against disposable PostgreSQL. Exercise the production entry point, static assets, health and database readiness, a protected intelligence request and a seeded C++ simulation. Repeat the seed and compare results. Verify readiness fails when the database is stopped.
2. Configure a real Auth0 tenant with RS256 and a dedicated API audience, exact SPA origins and redirect URLs, rotating refresh tokens and offline access. Verify sign-in, callback, refresh, logout, role enforcement and rotation against the actual tenant. Review the deployed CSP and confirm error and access logs omit credentials and callback queries.
3. With separate approval, provision the [Render Blueprint](../render.yaml) and confirm private database routing, TLS, one worker, failed job visibility, and a scheduled ingestion run independent of the local machine. Run a restore drill before accepting any real archive. Confirm backup availability and retention in the actual selected database plan.
4. Obtain separate approval before importing a real archive or enabling French snapshot distribution. For hosted historical coverage provide the two approved inputs described below. A hosted deployment without those snapshots can run Monte Carlo but cannot meet full historical workspace acceptance.

Post-launch work includes capacity measurements, distributed rate limiting, larger archive indexing, and a longer-horizon checkpoint and failure alerting policy. The configured direct connection and single-worker model are the scope of this pilot.

## Next verification commands

On a Docker-capable Linux host, from this repository:

```bash
docker build --platform linux/amd64 -t quantlab:release-audit .
docker run --rm --entrypoint python quantlab:release-audit -m pip check
docker run --rm --entrypoint /opt/quantlab/bin/quantlab quantlab:release-audit \
  --dashboard-json 100 0.05 0.2 1 40 77 12
docker run --rm --entrypoint python quantlab:release-audit -m pip freeze
```

Use a disposable PostgreSQL accessible from the container and set the environment in a private file outside Git. The settings are `QUANTLAB_POSTGRES_DSN`, `QUANTLAB_PUBLIC_ORIGIN`, `QUANTLAB_AUTH0_CLIENT_ID`, `QUANTLAB_OIDC_ISSUER`, `QUANTLAB_OIDC_AUDIENCE`, `QUANTLAB_OIDC_JWKS_URL`, and `QUANTLAB_API_ROLES`. The production image sets `PGSSLMODE=require`. Use a TLS-enabled database in the rehearsal. The cron service separately needs `QUANTLAB_INGEST_START`. The web process may optionally use `QUANTLAB_MARKET_DATA_DIR`.

```bash
docker run --rm --env-file /secure/quantlab-smoke.env quantlab:release-audit \
  python -m intelligence.pilot init
docker run --rm --name quantlab-smoke --env-file /secure/quantlab-smoke.env \
  -p 127.0.0.1:18766:10000 quantlab:release-audit
```

From another terminal, use the configured HTTPS origin via your TLS proxy. For a loopback-only internal probe, send that hostname in the Host header.

```bash
curl -fsS -H "Host: ${QUANTLAB_SMOKE_HOST}" http://127.0.0.1:18766/api/v1/health
curl -fsS -H "Host: ${QUANTLAB_SMOKE_HOST}" http://127.0.0.1:18766/api/v1/ready
curl -fsS -H "Host: ${QUANTLAB_SMOKE_HOST}" http://127.0.0.1:18766/quantitative.mjs -o /dev/null
printf 'header = "Authorization: Bearer %s"\n' "$QUANTLAB_SMOKE_TOKEN" | \
  curl -fsS -K - -H "Host: ${QUANTLAB_SMOKE_HOST}" \
  http://127.0.0.1:18766/api/v1/archive/overview
printf 'header = "Authorization: Bearer %s"\n' "$QUANTLAB_SMOKE_TOKEN" | \
  curl -fsS -K - -H "Host: ${QUANTLAB_SMOKE_HOST}" -H 'Content-Type: application/json' \
  --data '{"seed":77,"simulations":40,"steps":12}' \
  http://127.0.0.1:18766/api/v1/quant/monte-carlo
```

Use a signed researcher token from the configured issuer for the protected checks and keep it out of shell history and logs. Never use a real archive for a container smoke test. Run the same checks through real HTTPS after provisioning separately approved Render services.

## Approved data and cost controls

For approved historical research, mount a read-only directory as `QUANTLAB_MARKET_DATA_DIR` or use a separately approved image distribution path. The required inputs are `25_Portfolios_5x5_Daily_TXT.zip` and `F-F_Research_Data_5_Factors_2x3_daily_TXT.zip`. Verify against the two corresponding provenance manifests before transfer. Optionally build with `--build-arg QUANTLAB_FETCH_FRENCH_DATA=1` after approving source terms. This fetches a fresh pair and creates new manifests. Use the read-only snapshot path to reproduce the audited sample byte for byte. Confirm the production asset metadata and run FF5 and optimization after supplying data.

For the independent intelligence archive, follow the [approved snapshot import and backup procedure](render_deployment.md). Create a consistent SQLite v3 backup, use an empty initialized destination, pause hosted writers, run the importer and `--verify-only`, then compare representative hashes and review records before resuming. Retain the original and verify a restore into a separate database. No actual backup retention or restoration can be inferred from the Blueprint.

The proposed baseline remains about **$21/month** at the cron minimum, plus storage where billed separately, egress, workspace/identity charges and taxes. The regular pilot uses mock inference and incurs no inference charge. Reconfirm billing and backup retention in the create preview before accepting the plan. [Render plan pricing](https://render.com/pricing) · [Render backup documentation](https://render.com/docs/postgresql-backups)

The [Linux container rehearsal](linux_container_rehearsal.md) now provides a repeatable workflow for the Linux gate. Treat it as pending until an actual GitHub Actions or Docker run succeeds.

The [release candidate review](release_candidate.md) records the complete proposed commit inventory and the exact branch, PR and first Linux run procedure. This document's file counts relate to the earlier 7K audit.
