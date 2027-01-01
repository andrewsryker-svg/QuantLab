"""Offline, fail-closed configuration validation for the hosted web entrypoint."""
import json
import re
from urllib.parse import urlsplit

REQUIRED = frozenset({
    "QUANTLAB_POSTGRES_DSN", "QUANTLAB_PUBLIC_ORIGIN", "QUANTLAB_AUTH0_CLIENT_ID",
    "QUANTLAB_OIDC_ISSUER", "QUANTLAB_OIDC_JWKS_URL", "QUANTLAB_OIDC_AUDIENCE",
    "QUANTLAB_API_ROLES", "QUANTLAB_HOSTED_LIMITS", "QUANTLAB_REQUIRE_VERIFIED_DB_TLS",
    "PGSSLMODE", "PGSSLROOTCERT",
})


def invalid(name):
    # Never include values or parser exceptions, which can contain passwords.
    raise ValueError(f"Missing or invalid production configuration: {name}") from None


def verified_dsn(dsn, env):
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    try:
        options = conninfo_to_dict(dsn)
    except Exception:
        invalid("QUANTLAB_POSTGRES_DSN")
    host = options.get("host", "")
    if (not host or not re.fullmatch(r"[A-Za-z0-9.-]+", host) or "-pooler" in host.lower()
            or not options.get("user") or not options.get("dbname") or "service" in options):
        invalid("QUANTLAB_POSTGRES_DSN (direct host, user and database required)")
    if options.get("sslmode", env.get("PGSSLMODE")) != "verify-full":
        invalid("QUANTLAB_POSTGRES_DSN / PGSSLMODE (verify-full required)")
    root_cert = options.get("sslrootcert", env.get("PGSSLROOTCERT", ""))
    if root_cert != "system" and not root_cert.startswith("/"):
        invalid("PGSSLROOTCERT")
    # Explicit libpq parameters take precedence over environment/service defaults.
    # Disable GSS encryption negotiation so the certificate check is mandatory.
    return make_conninfo(dsn, sslmode="verify-full", sslrootcert=root_cert, gssencmode="disable")


def https_url(env, key, *, path):
    try:
        value = env[key]
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or parsed.port or parsed.path != path
                or not re.fullmatch(r"[A-Za-z0-9.-]+", parsed.hostname)
                or value != f"https://{parsed.hostname}{path}"):
            invalid(key)
        return parsed
    except (ValueError, KeyError):
        invalid(key)


def validate(env):
    from .api_auth import AccessTokens

    for name in sorted(REQUIRED):
        if not env.get(name, "").strip():
            invalid(name)
    for name in ("QUANTLAB_HOSTED_LIMITS", "QUANTLAB_REQUIRE_VERIFIED_DB_TLS"):
        if env[name] != "true":
            invalid(name)
    if env["PGSSLMODE"] != "verify-full":
        invalid("PGSSLMODE")
    verified_dsn(env["QUANTLAB_POSTGRES_DSN"], env)
    origin = https_url(env, "QUANTLAB_PUBLIC_ORIGIN", path="")
    issuer = https_url(env, "QUANTLAB_OIDC_ISSUER", path="/")
    jwks = https_url(env, "QUANTLAB_OIDC_JWKS_URL", path="/.well-known/jwks.json")
    if jwks.netloc != issuer.netloc or issuer.netloc == origin.netloc:
        invalid("QUANTLAB_OIDC_ISSUER / QUANTLAB_OIDC_JWKS_URL")
    client_id = env["QUANTLAB_AUTH0_CLIENT_ID"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", client_id):
        invalid("QUANTLAB_AUTH0_CLIENT_ID")
    audience = env["QUANTLAB_OIDC_AUDIENCE"]
    try:
        parsed = urlsplit(audience)
        if (parsed.scheme not in ("https", "urn") or not (parsed.netloc or parsed.path)
                or (parsed.scheme == "https" and not parsed.hostname)
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or any(c.isspace() for c in audience)
                or audience in (client_id, issuer.geturl())):
            invalid("QUANTLAB_OIDC_AUDIENCE")
    except ValueError:
        invalid("QUANTLAB_OIDC_AUDIENCE")
    try:
        subjects = json.loads(env["QUANTLAB_API_ROLES"])
        tokens = AccessTokens(issuer.geturl(), audience, jwks.geturl(), subjects)
    except (ValueError, TypeError):
        invalid("QUANTLAB_API_ROLES")
    if env.get("QUANTLAB_ARCHIVE_BACKEND", "postgres") != "postgres" or env.get("QUANTLAB_API_ORIGINS"):
        invalid("QUANTLAB_ARCHIVE_BACKEND / QUANTLAB_API_ORIGINS")
    return origin, issuer, client_id, audience, tokens
