# QuantLab intelligence workspace

The unified workspace uses browser-native HTML, CSS and JavaScript modules. The standalone quantitative dashboard remains available on port 8765. Static hosting can serve the production build independently of FastAPI. The intelligence interface uses text nodes for archive and model output and allows only HTTP and HTTPS source links.

## Run the authenticated local fixture

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-api.txt
PYTHONPATH=python-research:python-research/tests .venv/bin/python web/dev_fixture.py
```

Open [the local workspace](http://127.0.0.1:8766) and paste the temporary access token printed for the role you want to exercise. Use reviewer to inspect and decide on the seeded mock analysis. The fixture creates a disposable SQLite archive, generates an RSA key in memory, and supplies its own public fixture JWKS to the regular API verifier. Fixture tokens expire after one hour and are scoped to this process. Restarting discards fixture data and keys.

## Connect to an existing archive

Run the [API](api.md) on port 8766 with `QUANTLAB_API_ORIGINS=http://127.0.0.1:8767`. Configure an Auth0 SPA and an RS256 custom API. Enable refresh token rotation and offline access. Allow `http://127.0.0.1:8767/` as callback and logout URL and `http://127.0.0.1:8767` as web origin. Register exact HTTPS equivalents when hosted.

Copy `web/config.json` and fill in the public Auth0 hostname, SPA client ID, API audience and API origin. Build into a fresh directory with `sh web/build.sh /tmp/quantlab-web-dist /path/to/config.json`. Then run `python3 -m http.server 8767 --bind 127.0.0.1 --directory /tmp/quantlab-web-dist` and open [the static client](http://127.0.0.1:8767/).

The SDK handles authorization code with PKCE, callback validation and refresh. Tokens stay in memory. A reload may restore the provider session if browser cookie policy permits. Sign-out clears the workspace and redirects to the provider. Issued JWTs remain valid until expiration. Token entry is exclusive to the disposable fixture.

Serve only the build output over TLS. Limit CSP scripts and workers to self, connections to self and the API and Auth0 origins, and frames to the Auth0 origin for silent restoration. Deny object loading and embedding. Use a no-referrer policy and avoid logging callback query parameters. Verify these settings and full sign-in, renewal and logout against a tenant before hosting.

## Verify and package

```bash
node --test web/tests/*.test.mjs
sh web/build.sh /tmp/quantlab-web-dist
```

The static package needs no bundler. The archive has server-side pagination and a literal text filter over the latest revision. Policy timelines show archived revisions with separate publication, effective and retrieval dates. Linked relationships display their review status when inspected. An empty or incomplete archive yields empty results.

The workspace reads `/account`, `/ready`, `/archive/documents`, document details, revisions and links, policy matters, timelines and relationships. The research and review screens use `/ai/jobs`, analyses, evidence, usage, pending reviews and review history. Administrators can read `/admin/status`. The analysis worker is still operated from the CLI. Charts and counts use recorded attempts, with page scope labeled where applicable.

The prepared [Render pilot](render_deployment.md) serves production assets and API from the same HTTPS origin and supplies public SPA settings through `/config.json`.

## Unified quantitative research

The primary navigation also exposes the [quantitative workspace](quantitative_workspace.md). The same signed-in browser session protects quantitative operations. Use the Researcher or Reviewer role to construct portfolios and run the C++ simulator.
