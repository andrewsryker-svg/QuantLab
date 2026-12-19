"""Temporary loopback demo with signed access tokens and synthetic archive records."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.staticfiles import StaticFiles

from intelligence.api import create_app
from intelligence.api_auth import AccessTokens
from intelligence.storage import Archive
from test_intelligence_analysis import ingest


def main():
    issuer = "https://fixture.quantlab.invalid"
    audience = "quantlab-local-fixture"
    roles = {role: role for role in ("viewer", "researcher", "reviewer", "administrator")}
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    verifier = AccessTokens(issuer, audience, issuer + "/jwks", roles)
    verifier.keys.fetch_data = lambda: {"keys": [{**jwk, "kid": "fixture", "use": "sig"}]}
    with TemporaryDirectory() as temp:
        database = Path(temp) / "fixture.sqlite3"
        with Archive(database) as archive:
            ingest(archive, title="Fixture coastal wind rule")
            matter = archive.save_matter("Fixture offshore wind")
            archive.associate_matter(matter, 1, "Synthetic fixture")
            archive.enqueue_analysis(1)
            archive.process_analysis()
        app = create_app(tokens=verifier, archive_factory=lambda: Archive(database, initialize=False))
        source = Path(__file__).parent
        assets = Path(temp) / "web"
        assets.mkdir()
        for name in ("app.mjs", "client.mjs", "fixture.mjs", "style.css", "quant-workspace.mjs"):
            copyfile(source / name, assets / name)
        for name in ("dashboard.html", "quantitative.css", "quantitative.mjs"):
            copyfile(source.parent / "python-research" / name, assets / name)
        html = (source / "index.html").read_text()
        html = html.replace('<script defer src="./auth0.js"></script>', '')
        html = html.replace('./start.mjs', './fixture.mjs')
        html = html.replace('<button id="sign-in" disabled>Sign in</button>',
                            '<form id="fixture-connect"><label>Fixture token '
                            '<input name="token" type="password" required autocomplete="off"></label>'
                            '<button>Connect fixture</button></form>')
        (assets / "index.html").write_text(html)
        app.mount("/", StaticFiles(directory=assets, html=True))
        for role in roles:
            claims = {"iss": issuer, "aud": audience, "sub": role,
                      "exp": datetime.now(timezone.utc) + timedelta(hours=1)}
            print(role, jwt.encode(claims, key, algorithm="RS256", headers={"kid": "fixture"}), flush=True)
        uvicorn.run(app, host="127.0.0.1", port=8766, access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
