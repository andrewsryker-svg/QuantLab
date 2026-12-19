# QuantLab release candidate review

Review baseline `df4a0eed55a3797f0dd077eaa89826ad25feb8a2`. Work is on `main`, with the same local and `origin/main` tracking commit. This is a release preparation record. The [7K readiness report](release_readiness.md) records the earlier audit, and the [Linux rehearsal guide](linux_container_rehearsal.md) describes the workflow.

## Inventory and findings

The exact candidate inventory is the four explicit file lists below. They cover 7 modified tracked files and 43 untracked files, with no deleted or staged files. A content-pattern and file-type check found no matching API tokens, private keys, JWTs, SQLite or PostgreSQL archives, raw ZIPs, generated outputs or conflict markers in the candidate files. This was a scoped check of changed and untracked files and does not certify Git history or ignored local files. The repository still intentionally tracks market-data provenance manifests separately from downloaded data.

The candidate hardens Git and Docker exclusions for common credentials and local archive files. It fixes standalone dashboard error handling for unreadable or missing data, with a focused regression test. The rehearsal standardizes permissions on the mounted public fixture directories while keeping temporary credential files private. Startup documentation now assigns the standalone dashboard to port 8765 and documents that the local authenticated API and fixture share port 8766. The Render runbook describes the unified hosted workspace and distinguishes it from the standalone local compatibility dashboard.

The reviewed Docker build copies the static source assets, production Python modules and numerical dependencies, then transfers the C++ binary from the compiler stage. The local authentication fixture and signing keys are absent from production packaging. The official French ZIPs remain opt-in for hosting, and the CI fixture generates synthetic inputs separately. The production image and Render startup still need a Linux run; a source-level allowlist and dependency inspection cannot prove their runtime behavior.

Verification passed for 141 Python tests with disposable PostgreSQL, the native C++ Release rebuild and CTest, 10 frontend tests, the production static build and Git whitespace checks. The native smoke harness passed with a local HTTPS JWKS endpoint, PostgreSQL initialization and outage checks, seeded C++ simulation, optimization, FF5, a mock job and its approval. The macOS rehearsal explicitly supplied the temporary CA to its HTTPS context. This run did not execute Docker or GitHub Actions.

## Proposed commits

Run these commands only after the release candidate has been approved for staging, committing and pushing. Start in the reviewed repository with its existing unstaged work. Remember that `git diff --check` covers the tracked diff until the intended new files are staged.

```bash
cd /Users/rykerandrews/Projects/QuantLab
git fetch origin &&
git status --short --branch --untracked-files=all
test "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" &&
test "$(git rev-parse HEAD)" = df4a0eed55a3797f0dd077eaa89826ad25feb8a2 &&
test -z "$(git diff --cached --name-only)" &&
git switch -c release/quantlab-7m
```

Stop if any precondition fails. Review `git diff --cached --stat` and `git diff --cached` before **each** commit. Never stage the entire tree with `git add -A`.

### 1. Add optional PostgreSQL archive storage and import

This independent storage change preserves SQLite as the default. It gives the API and later deployment code their storage boundary.

```bash
git add -- .gitignore requirements-postgres.txt \
  python-research/intelligence/__main__.py python-research/intelligence/storage.py \
  python-research/intelligence/postgres.py python-research/intelligence/import_archive.py \
  python-research/tests/test_postgres_archive.py
git diff --cached --check && git commit -m "Add optional PostgreSQL archive storage and import"
```

### 2. Unify authenticated intelligence and quantitative research

Keep the API, Auth0 client, shared charts and quantitative routes together. The API factory registers the quantitative router at startup, and the frontend build copies the shared quantitative assets. Splitting those files between commits would give reviewers an intermediate tree that cannot build or start as configured.

```bash
git add -- requirements-api.txt \
  python-research/intelligence/api.py python-research/intelligence/api_auth.py \
  python-research/intelligence/quant_api.py python-research/dashboard.html \
  python-research/dashboard_server.py python-research/quantitative-local.mjs \
  python-research/quantitative.css python-research/quantitative.mjs \
  python-research/tests/test_dashboard_server.py python-research/tests/test_intelligence_api.py \
  python-research/tests/test_quant_api.py \
  web/app.mjs web/auth.mjs web/build.sh web/client.mjs web/config.json \
  web/dev_fixture.py web/fixture.mjs web/index.html web/quant-workspace.mjs \
  web/start.mjs web/style.css web/tests/auth.test.mjs web/tests/client.test.mjs
git diff --cached --check && git commit -m "Unify authenticated intelligence and quantitative research"
```

### 3. Package the Render pilot

The Dockerfile depends on the web bundle, C++ sources and Python entrypoints from the preceding commits. Keep its build context, Render specification, worker and deployment tests in one commit.

```bash
git add -- .dockerignore Dockerfile render.yaml python-research/intelligence/pilot.py \
  python-research/tests/test_render_pilot.py
git diff --cached --check && git commit -m "Package the QuantLab Render pilot"
```

### 4. Add Linux rehearsal CI and release documentation

The CI job depends on the completed image and app entrypoint. Keep the documentation together so the runbooks and README links arrive in the same commit.

```bash
git add -- .github/workflows/linux-container-rehearsal.yml \
  scripts/ci/image_smoke.py scripts/ci/rehearse-image.sh README.md \
  docs/api.md docs/deployment_roadmap.md docs/frontend.md docs/hosted_architecture.md \
  docs/linux_container_rehearsal.md docs/quantitative_workspace.md docs/release_candidate.md \
  docs/release_readiness.md docs/render_deployment.md
git diff --cached --check && git commit -m "Add Linux container rehearsal and release runbooks"
```

## First GitHub review

After review of the four commits, verify there are no remaining candidate files or unrelated changes. Enable GitHub Actions in repository settings if it is disabled. The PR event runs the workflow as soon as GitHub detects the new workflow in the PR, subject to repository and organization Actions policy. Approve the PR run through GitHub if repository policy requires it. Manual dispatch normally requires the workflow to exist on the default branch, so use the **PR event** for the first rehearsal.

```bash
git status --short --branch --untracked-files=all
test -z "$(git status --porcelain)"
git log --oneline origin/main..HEAD
git diff --check origin/main...HEAD
git push -u origin release/quantlab-7m
gh pr create --base main --head release/quantlab-7m \
  --title "QuantLab release candidate: unified workspace and Linux rehearsal" \
  --body "Review PostgreSQL, authenticated research, the Render pilot package, and Linux image rehearsal. This PR does not deploy."
gh run list --workflow linux-container-rehearsal.yml --branch release/quantlab-7m --event pull_request
```

Once GitHub lists the run, substitute its ID for `RUN_ID` and the PR number for `PR_NUMBER`.

```bash
gh run watch RUN_ID --exit-status
gh pr checks PR_NUMBER --watch
gh run view RUN_ID --log-failed
gh run download RUN_ID --name quantlab-rehearsal-logs --dir /tmp/quantlab-rehearsal-logs
```

The final two commands are for a failed run. If the build failed before containers started, use the GitHub job log because no runtime artifact may exist. For an application failure, inspect the app, worker, database and JWKS logs in the artifact. Review fixes on the release branch and repeat the checks. After a successful image run, passing required checks and code review approval, merge through the PR according to repository policy. No production provisioning or rollout is part of that merge.

## Remaining gates

The first Linux image build, C++ runtime and image-based PostgreSQL/JWKS rehearsal are pending. A green PR verifies the image with disposable dependencies, not a live Auth0 tenant or Render environment. Separate hosted verification still covers Auth0 redirect and renewal behavior, Render private networking and HTTPS, cron execution, worker recovery and backup restoration. Keep production French Library snapshots and any real archive import behind their separate approval.
