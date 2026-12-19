# Linux container rehearsal

[The workflow](../.github/workflows/linux-container-rehearsal.yml) runs on Ubuntu 24.04 for pull requests targeting `main`, pushes to `main`, and manual dispatch. Its pinned actions check out the code with read-only permissions and build the root Dockerfile for `linux/amd64` using the GitHub Actions BuildKit cache. It loads the image into the runner's Docker daemon. The Dockerfile itself compiles C++ and runs CTest during the build. The workflow performs one image rehearsal instead of repeating the full development suite.

## What it checks

- Runs `python -m pip check` inside the image and imports NumPy, SciPy and Psycopg.
- Executes the image's C++ binary twice using the same seed and compares the two outputs. The separate HTTP check validates the simulation shape, finite results, seed and repeatability through FastAPI.
- Starts a disposable PostgreSQL 17 instance, TLS JWKS server and the application on a private Docker network with no published ports. The app uses the exact image command and listens on port 10000. PostgreSQL receives a random temporary password. The rehearsal disables PostgreSQL TLS on this isolated network. The production image still defaults to `PGSSLMODE=require`.
- Checks readiness before initialization, after `python -m intelligence.pilot init`, and after the database stops. HTTP health must still respond during the simulated outage. Uses a synthetic regulatory record seeded through the existing ingestion adapter. Runs one instance of `python -m intelligence.pilot worker` and verifies its mock output, evidence, reviewer permission and preservation of the source record after review.
- Serves the production UI and its JavaScript and SDK files, checks the configured host and security headers, and verifies that fixture files and the bearer-token paste form are absent.
- Mounts two generated synthetic French-format ZIPs, created from a deterministic seed. Both real market-data parsers run. The HTTP tests verify asset metadata, optimization and frontier output, chronological holdout ordering, FF5 and tail risk. No downloaded financial archive or intelligence database is needed.

## Authentication boundary

The rehearsal generates short-lived RSA keys and a temporary CA. A small HTTPS server publishes public JWKS for the test issuer. The production app validates the TLS hostname using the rehearsal CA, then verifies the actual RS256 signatures, issuer, audience and expiration and maps subjects to server-side roles. A caller with no token, invalid claims or insufficient roles is rejected. Token signing keys live only in the fixture directory and are mounted read-only into the HTTP driver, not the application. There is no production auth switch, token bypass, application change, or dependency on GitHub secrets.

The simulated issuer only serves JWKS. A passing run does not verify Auth0 redirects, refresh, logout, live key rotation or tenant configuration. It also does not verify Render routing, TLS termination, managed database TLS, backup and restore, pricing, scheduling, availability, or production snapshot rights. The [deployment runbook](render_deployment.md) retains those separate gates.

## Run locally with Docker

From the repository root on a Docker-capable host, use Bash and OpenSSL:

```bash
docker build --platform linux/amd64 --build-arg QUANTLAB_FETCH_FRENCH_DATA=0 \
  -t quantlab:ci .
bash scripts/ci/rehearse-image.sh quantlab:ci /tmp/quantlab-rehearsal-logs
```

An ARM host needs Docker able to run amd64 containers. Prefer a native amd64 Linux runner for release evidence. The script generates per-run container names and cleans up its containers, anonymous volumes, network and temporary fixture directory on exit. It leaves diagnostics in the requested log directory. Executing the script never performs a Docker push or deploys anything.

## Enable and interpret GitHub runs

After the release changes are approved and pushed, enable GitHub Actions for the repository in its settings. Open a PR targeting `main` to trigger the automatic workflow. Once the workflow exists on the default branch, use **Actions → Linux container rehearsal → Run workflow** to dispatch it manually. No repository secrets, Render settings or credentials are needed.

- A build failure appears in the **Build production Linux image** step, including CMake, CTest or dependency logs.
- Packaging, Python import, binary, database, token or API failures appear in **Rehearse image, PostgreSQL, and both APIs**. Inspect `rehearsal.log` and the corresponding app, worker, database or JWKS log from the failure artifact. An empty artifact on an image build failure means the Docker smoke phase never began.
- The runner stores failure artifacts for seven days. The cleanup records container logs before removing containers. It never archives the temporary test keys, generated datasets, database volume or Docker inspection output containing environment values.

The native macOS rehearsal can validate fixture generation and the same HTTP assertions against local dependencies. It does not establish that the Linux Docker image builds or that the GitHub workflow has run.

The 7L native run passed those HTTP assertions using temporary PostgreSQL 17, the production FastAPI factory, a local C++ build and a real HTTPS JWKS fetch. The macOS Python distribution needed the generated CA supplied explicitly to its HTTPS context. Certificate and hostname verification remained enabled. The full local suite also passed 140 Python tests, 10 frontend tests and 1 CTest. Linux image build and execution remain pending a Docker-capable run.
