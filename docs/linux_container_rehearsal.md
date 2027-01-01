# Linux container rehearsal

[The workflow](../.github/workflows/linux-container-rehearsal.yml) runs on Ubuntu 24.04 for pull requests targeting `main`, pushes to `main`, and manual dispatch. Its pinned actions check out the code with read-only permissions, build the root Dockerfile for `linux/amd64` and load the image into the runner's Docker daemon without exporting a build cache or artifact. The Dockerfile itself compiles C++ and runs CTest during the build. The workflow performs one image rehearsal instead of repeating the full development suite. QuantLab is a public repository, verified December 20, 2026; standard hosted runners are free.

## What it checks

- Runs `python -m pip check` inside the image and imports NumPy, SciPy and Psycopg.
- Executes the image's C++ binary twice using the same seed and compares the two outputs. The separate HTTP check validates the simulation shape, finite results, seed and repeatability through FastAPI.
- Starts a disposable PostgreSQL 17 instance, TLS JWKS server and the application on a private Docker network with no published ports. The app uses the exact image command and listens on port 10000. PostgreSQL receives a random temporary password and a short-lived `db.test` certificate signed by the disposable rehearsal CA. The application and worker trust that CA and require `verify-full`, while the Auth0-shaped fixture supplies an HTTPS issuer and same-origin JWKS. This revised TLS rehearsal must pass on Linux before hosted activation.
- Asserts actual Docker and Linux cgroup-v2 limits of 512 MiB RAM, no swap, 0.1 CPU and 64 tasks for the web and fault profiles. Reports peak memory and checks zero OOM kills. Checks readiness before initialization, after `python -m intelligence.pilot init`, during database outage, after reconnection and after an application restart. Seeds synthetic records under the restricted background role, checks replay and overlapping locks, interrupts a committed mock claim, runs `python -m intelligence.pilot worker-once --max-jobs 1` under a deadline, and verifies evidence and preserved reviews after restart. Separate fault profiles force a calculation deadline and address-space failure.
- Serves the production UI and its JavaScript and SDK files, checks the configured host and security headers, and verifies that fixture files and the bearer-token paste form are absent.
- Mounts two generated synthetic French-format ZIPs, created from a deterministic seed. Both real market-data parsers run. The HTTP tests verify asset metadata, all four optimization methods and frontier output, chronological holdout ordering, CAPM/FF3/FF5 and tail risk, and rejection of over-limit inputs. No downloaded financial archive or intelligence database is needed.

## Authentication boundary

The rehearsal generates short-lived RSA keys and a temporary CA. A small HTTPS server publishes public JWKS for the test issuer. The production app validates the TLS hostname using the rehearsal CA, then verifies the actual RS256 signatures, issuer, audience and expiration and maps subjects to server-side roles. A caller with no token, invalid claims or insufficient roles is rejected. Token signing keys live only in the fixture directory and are mounted read-only into the HTTP driver, not the application. There is no production auth switch, token bypass, application change, or dependency on GitHub secrets.

The simulated issuer only serves JWKS. A passing run does not verify Auth0 redirects, refresh, logout, live key rotation or tenant configuration. It also does not verify Render routing, TLS termination, managed database TLS, backup and restore, pricing, scheduling, availability, or production snapshot rights. The [deployment runbook](render_deployment.md) retains those separate gates.

## Run locally with Docker

From the repository root on a Docker-capable Linux host with cgroup v2, GNU timeout, Bash and OpenSSL:

```bash
docker build --platform linux/amd64 --build-arg QUANTLAB_FETCH_FRENCH_DATA=0 \
  -t quantlab:ci .
bash scripts/ci/rehearse-image.sh quantlab:ci /tmp/quantlab-rehearsal-logs
```

An ARM host needs Docker able to run amd64 containers. Prefer a native amd64 Linux runner for release evidence. The script generates per-run container names and cleans up its containers, anonymous volumes, network and temporary fixture directory on exit. It leaves diagnostics in the requested log directory. Executing the script never performs a Docker push or deploys anything.

## Enable and interpret GitHub runs

After the release changes are approved and pushed, enable GitHub Actions for the repository in its settings. Open a PR targeting `main` to trigger the automatic workflow. Once the workflow exists on the default branch, use **Actions → Linux container rehearsal → Run workflow** to dispatch it manually. No repository secrets, Render settings or credentials are needed.

- A build failure appears in the **Build production Linux image** step, including CMake, CTest or dependency logs.
- Packaging, Python import, binary, database, token or API failures appear in **Rehearse image, PostgreSQL, and both APIs**. Inspect the normal workflow log, including status and timing per request and sanitized application/worker failure logs. Locally the cleanup records container logs in the requested log directory before removing containers.
- CI retains no uploaded artifacts or exported build caches. Database and JWKS logs remain ephemeral on the runner. The workflow never archives temporary test keys, generated datasets, database volumes or Docker inspection output containing environment values.

The native macOS rehearsal can validate fixture generation and the same HTTP assertions against local dependencies. It does not establish that the Linux Docker image builds or that the GitHub workflow has run.

The merged pre-7Q revision passed Linux CI. The constrained 7R rehearsal passed on [PR #2](https://github.com/andrewsryker-svg/QuantLab/actions/runs/50704821315) (2m55s) and on [merged main](https://github.com/andrewsryker-svg/QuantLab/actions/runs/50832237206) (2m59s) at `4e324dc`. Actual limits were 512 MiB, 0.1 CPU, zero swap, 64 tasks, and zero OOM kills; main synthetic web-container peak was 95,932,416 bytes (91.5 MiB). Native tests repeated successfully with PostgreSQL 17.12, 153 Python tests, 10 frontend tests and 1 CTest; an explicit temporary fixture CA was required for the local macOS HTTPS test. See [the zero-cost runbook](zero_cost_operations.md#verification-scope) for measured native results and pending Linux gates.
